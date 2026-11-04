"""Immutable, owner/project-scoped document bundles. Host retains authentication.

The authorization callback must return the current 64-hex permission revision or
deny by returning None. Revisions must never be reused after revocation/change.
Never expose that callback or the storage root to a model.
This local store is not encryption at rest or a hostile-local-user sandbox.
"""
from dataclasses import dataclass
import hashlib
import json
import os
import re
import stat
import uuid

from ..readers import LocalFiles, FileReadError, identity, linked
from .client import Artifact, DocumentAgentError, DocumentResult
from .rendering import RenderResult
from .storage_paths import storage_path

ID = re.compile(r'[a-f0-9]{32}')
HASH = re.compile(r'[a-f0-9]{64}')
MAX_BUNDLE = 24_000_000
MAX_MANIFEST = 32_768
MEDIA = {'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
         'md': 'text/markdown', 'json': 'application/json', 'pdf': 'application/pdf', 'png': 'image/png'}


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')


def digest(data):
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True)
class ArtifactHandle:
    bundle_id: str
    manifest_sha256: str


class DocumentArtifactStore:
    """No arbitrary file lookup, overwrites, implicit exports or cross-owner cache."""

    def __init__(self, root, authorize):
        path = storage_path(root)
        if not path.is_absolute() or not callable(authorize):
            raise DocumentAgentError('Invalid artifact store configuration')
        try:
            reader = LocalFiles(path)
        except FileReadError:
            raise DocumentAgentError('Artifact root unavailable') from None
        self.root = reader.root
        self.root_id = reader.root_id
        self.authorize = authorize

    def _revision(self, actor, project):
        if any(not isinstance(value, str) or not ID.fullmatch(value) for value in (actor, project)):
            raise DocumentAgentError('Invalid artifact scope')
        try:
            revision = self.authorize(actor, project)
        except Exception:
            raise DocumentAgentError('Artifact access unavailable') from None
        if not isinstance(revision, str) or not HASH.fullmatch(revision):
            raise DocumentAgentError('Artifact access unavailable')
        return revision

    def _folder(self, actor, project, *, create=False):
        try:
            reader = LocalFiles(self.root)
            if reader.root_id != self.root_id:
                raise DocumentAgentError('Artifact root identity changed')
            target = self.root
            for part in (project, actor):
                target = target / part
                if create:
                    target.mkdir(mode=0o700, exist_ok=True)
                LocalFiles(target)
            return target
        except (OSError, FileReadError):
            raise DocumentAgentError('Artifact folder unavailable') from None

    def _read(self, folder, name, limit):
        # All names originate in a verified manifest or are the fixed manifest name.
        try:
            LocalFiles(folder)
            path = folder / name
            before = path.lstat()
            if linked(before) or not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or not 1 <= before.st_size <= limit:
                raise DocumentAgentError('Artifact file unavailable')
            with path.open('rb') as stream:
                opened = os.fstat(stream.fileno())
                if identity(before) != identity(opened):
                    raise DocumentAgentError('Artifact identity changed')
                data = stream.read(limit + 1)
                after = os.fstat(stream.fileno())
            LocalFiles(folder)
            if len(data) > limit or identity(opened) != identity(after) or identity(after) != identity(path.lstat()):
                raise DocumentAgentError('Artifact changed while reading')
            return data
        except (OSError, FileReadError):
            raise DocumentAgentError('Artifact file unavailable') from None

    @staticmethod
    def _file_name(name):
        return isinstance(name, str) and (name in {'original.docx', 'document.json', 'content.md', 'content.json', 'output.docx', 'output.pdf'}
                or re.fullmatch(r'preview-00[1-9]\.png|preview-010\.png', name))

    def put(self, actor, project, result, *, original=None):
        revision = self._revision(actor, project)
        if not isinstance(result, (DocumentResult, RenderResult)):
            raise DocumentAgentError('Unsupported artifact result')
        if (original is not None and (not isinstance(original, bytes) or not 1 <= len(original) <= 1_048_576)):
            raise DocumentAgentError('Invalid artifact original')
        if result.source_sha256 != (digest(original) if original is not None else None):
            raise DocumentAgentError('Artifact source identity changed')
        files = {}
        if original is not None:
            files['original.docx'] = (original, MEDIA['docx'], 'original')
        if isinstance(result, DocumentResult):
            files['document.json'] = (encoded(result.document), MEDIA['json'], 'reference')
        png = 0
        for item in result.artifacts:
            if not isinstance(item, Artifact) or not isinstance(item.format, str) or item.format not in MEDIA or not isinstance(item.media_type, str) or item.media_type.split(';')[0] != MEDIA[item.format] or not isinstance(item.data, bytes) or digest(item.data) != item.sha256:
                raise DocumentAgentError('Artifact output identity changed')
            if item.format == 'png':
                png += 1
                name = f'preview-{png:03}.png'
            else:
                name = {'docx': 'output.docx', 'pdf': 'output.pdf', 'md': 'content.md', 'json': 'content.json'}[item.format]
            if not self._file_name(name) or name in files:
                raise DocumentAgentError('Duplicate or unsupported artifact')
            files[name] = (item.data, MEDIA[item.format], 'reference' if item.format in {'md', 'json'} else 'original-content-output')
        if not files or len(files) > 14 or any(not 1 <= len(data) <= 20_000_000 for data, _, _ in files.values()) or sum(len(data) for data, _, _ in files.values()) > MAX_BUNDLE:
            raise DocumentAgentError('Artifact bundle limit exceeded')
        result_manifest = result.manifest()
        manifest = {'schema_version': 1, 'engine_version': '0.1.0', 'storage_policy': 'document-bundle-v1',
                    'actor': actor, 'project': project, 'permission_revision': revision, 'result': result_manifest,
                    'files': {name: {'sha256': digest(data), 'size_bytes': len(data), 'media_type': media, 'content_class': category}
                              for name, (data, media, category) in files.items()}}
        raw = encoded(manifest)
        if len(raw) > MAX_MANIFEST:
            raise DocumentAgentError('Artifact manifest limit exceeded')
        parent = self._folder(actor, project, create=True)
        handle = ArtifactHandle(uuid.uuid4().hex, digest(raw))
        folder = parent / handle.bundle_id
        try:
            folder.mkdir(mode=0o700)
            for name, (data, _, _) in files.items():
                self._write(folder, name, data)
            if self._revision(actor, project) != revision:
                raise DocumentAgentError('Artifact permission changed')
            # Last file is the commit marker. Failures retain an inaccessible,
            # incomplete bundle for a later explicitly reviewed cleanup policy.
            self._write(folder, 'manifest.json', raw)
            self.describe(actor, project, handle)
        except (OSError, FileReadError):
            raise DocumentAgentError('Artifact publication unavailable') from None
        return handle

    @staticmethod
    def _write(folder, name, data):
        LocalFiles(folder)
        with (folder / name).open('xb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())

    def _load(self, actor, project, handle):
        revision = self._revision(actor, project)
        if not isinstance(handle, ArtifactHandle) or not isinstance(handle.bundle_id, str) or not ID.fullmatch(handle.bundle_id) or not isinstance(handle.manifest_sha256, str) or not HASH.fullmatch(handle.manifest_sha256):
            raise DocumentAgentError('Invalid artifact handle')
        folder = self._folder(actor, project) / handle.bundle_id
        raw = self._read(folder, 'manifest.json', MAX_MANIFEST)
        try:
            manifest = json.loads(raw)
            if digest(raw) != handle.manifest_sha256 or set(manifest) != {'schema_version', 'engine_version', 'storage_policy', 'actor', 'project', 'permission_revision', 'result', 'files'}:
                raise ValueError()
            if type(manifest['schema_version']) is not int or manifest['schema_version'] != 1 or manifest['engine_version'] != '0.1.0' or manifest['storage_policy'] != 'document-bundle-v1':
                raise ValueError()
            if (manifest['actor'], manifest['project'], manifest['permission_revision']) != (actor, project, revision):
                raise ValueError()
            result = manifest['result']
            if not isinstance(result, dict) or type(result.get('schema_version')) is not int or result['schema_version'] != 1 or result.get('engine_version') != '0.1.0' or 'source_sha256' not in result or result.get('render_verified') is not False:
                raise ValueError()
            if not isinstance(result.get('request_sha256'), str) or not HASH.fullmatch(result['request_sha256']):
                raise ValueError()
            source = result.get('source_sha256')
            if source is not None and (not isinstance(source, str) or not HASH.fullmatch(source)):
                raise ValueError()
            files = manifest['files']
            if not isinstance(files, dict) or not 1 <= len(files) <= 14:
                raise ValueError()
            for name, item in files.items():
                if not self._file_name(name) or not isinstance(item, dict) or set(item) != {'sha256', 'size_bytes', 'media_type', 'content_class'}:
                    raise ValueError()
                if not isinstance(item['sha256'], str) or not HASH.fullmatch(item['sha256']) or type(item['size_bytes']) is not int or not 1 <= item['size_bytes'] <= 20_000_000:
                    raise ValueError()
                if item['media_type'] not in MEDIA.values() or item['content_class'] not in {'original', 'reference', 'original-content-output'}:
                    raise ValueError()
            if sum(item['size_bytes'] for item in files.values()) > MAX_BUNDLE:
                raise ValueError()
        except (ValueError, TypeError, KeyError, RecursionError):
            raise DocumentAgentError('Artifact manifest unavailable or stale') from None
        return folder, manifest, revision

    def describe(self, actor, project, handle):
        _, manifest, revision = self._load(actor, project, handle)
        if self._revision(actor, project) != revision:
            raise DocumentAgentError('Artifact permission changed')
        return manifest

    def read(self, actor, project, handle, name):
        folder, manifest, revision = self._load(actor, project, handle)
        if not self._file_name(name) or name not in manifest['files']:
            raise DocumentAgentError('Artifact unavailable')
        entry = manifest['files'][name]
        data = self._read(folder, name, entry['size_bytes'])
        if len(data) != entry['size_bytes'] or digest(data) != entry['sha256']:
            raise DocumentAgentError('Artifact content identity changed')
        if self._revision(actor, project) != revision:
            raise DocumentAgentError('Artifact permission changed')
        return data

    def validate_reuse(self, actor, project, handle, *, source_sha256, request_sha256, policy):
        """Validate an existing handle, not a global hash lookup or model cache.

        The host computes expected identities from the current source/options.
        Authorization is never bypassed by possession of a content hash.
        """
        if (source_sha256 is not None and (not isinstance(source_sha256, str) or not HASH.fullmatch(source_sha256))) or not isinstance(request_sha256, str) or not HASH.fullmatch(request_sha256) or policy not in {'word-reference-v1', 'native-word-render-v1'}:
            raise DocumentAgentError('Invalid artifact reuse identity')
        manifest = self.describe(actor, project, handle)
        result = manifest['result']
        current_policy = result.get('reference_policy') if policy == 'word-reference-v1' else result.get('renderer_policy')
        if result['source_sha256'] != source_sha256 or result['request_sha256'] != request_sha256 or current_policy != policy:
            raise DocumentAgentError('Artifact reuse identity changed')
        # Validate every byte entry before declaring a bundle reusable. Metadata
        # alone is deliberately insufficient evidence for cached output reuse.
        for name in manifest['files']:
            self.read(actor, project, handle, name)
        self.describe(actor, project, handle)
        return manifest
