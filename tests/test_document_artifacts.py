"""Scoped artifact lifecycle and real Word SDK integration; no network/model calls."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import hashlib
import io
import json
import os
import shutil
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'packages/file-skills/src'))
from skyra_file_skills.document_agent import ArtifactHandle, DocumentArtifactStore, DocumentAgent, DocumentAgentError, DocumentResult, Artifact
from skyra_file_skills.document_agent.artifacts import MEDIA, digest
from skyra_file_skills.formats.word.author import create_word
from skyra_file_skills.formats.word.inspect import inspect_word, markdown
from skyra_file_skills.document_agent.storage_paths import storage_path

ACTOR = 'a' * 32
PROJECT = 'b' * 32
REVISION = 'c' * 64


class ArtifactTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = create_word({'schema_version': 1, 'title': 'Synthetic private document', 'blocks': [
            {'kind': 'paragraph', 'runs': [{'text': 'Safe document content.'}]},
            {'kind': 'paragraph', 'runs': [{'text': 'password=NEVER_EXPORT_DOCUMENT_CANARY'}]}]})
        document = inspect_word(cls.source)
        text = markdown(document).encode()
        cls.result = DocumentResult('read', digest(cls.source), document, (Artifact('md', 'text/markdown; charset=utf-8', text, digest(text)),), 'd' * 64)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.grants = {(ACTOR, PROJECT): REVISION}
        self.store = DocumentArtifactStore(self.root, lambda actor, project: self.grants.get((actor, project)))

    def tearDown(self):
        self.temp.cleanup()

    def put(self):
        return self.store.put(ACTOR, PROJECT, self.result, original=self.source)

    def folder(self, handle):
        return self.root / PROJECT / ACTOR / handle.bundle_id

    def test_original_reference_separation_and_restart_with_same_handle(self):
        handle = self.put()
        store = DocumentArtifactStore(self.root, self.store.authorize)
        self.assertEqual(self.source, store.read(ACTOR, PROJECT, handle, 'original.docx'))
        reference = store.read(ACTOR, PROJECT, handle, 'content.md')
        self.assertNotIn(b'NEVER_EXPORT_DOCUMENT_CANARY', reference)
        self.assertIn(b'redacted', reference)
        manifest = store.describe(ACTOR, PROJECT, handle)
        self.assertEqual('original', manifest['files']['original.docx']['content_class'])
        self.assertEqual('reference', manifest['files']['content.md']['content_class'])
        self.assertNotIn('NEVER_EXPORT_DOCUMENT_CANARY', json.dumps(manifest))
        self.assertFalse(manifest['result']['render_verified'])
        self.assertEqual(digest(self.source), manifest['result']['source_sha256'])

    def test_foreign_actor_project_and_revoked_or_changed_revision_are_denied(self):
        handle = self.put()
        for actor, project in [('e' * 32, PROJECT), (ACTOR, 'f' * 32)]:
            self.grants[(actor, project)] = REVISION
            with self.assertRaises(DocumentAgentError): self.store.read(actor, project, handle, 'original.docx')
        self.grants[(ACTOR, PROJECT)] = 'e' * 64
        with self.assertRaises(DocumentAgentError): self.store.describe(ACTOR, PROJECT, handle)
        del self.grants[(ACTOR, PROJECT)]
        with self.assertRaises(DocumentAgentError): self.store.read(ACTOR, PROJECT, handle, 'original.docx')
        self.grants[(ACTOR, PROJECT)] = 'f' * 64
        with self.assertRaises(DocumentAgentError): self.store.read(ACTOR, PROJECT, handle, 'original.docx')

    def test_authorization_callback_failure_is_safe_and_writes_nothing(self):
        def broken(actor, project):
            raise RuntimeError('PRIVATE HOST DIAGNOSTIC')
        store = DocumentArtifactStore(self.root, broken)
        with self.assertRaises(DocumentAgentError) as error: store.put(ACTOR, PROJECT, self.result, original=self.source)
        self.assertNotIn('PRIVATE', str(error.exception))
        self.assertEqual([], list(self.root.iterdir()))

    def test_invalid_scope_handle_and_path_never_escape_root(self):
        handle = self.put()
        for name in ('../manifest.json', 'C:/outside', 'original.docx:stream', 'preview-011.png', 'manifest.json', ''):
            with self.assertRaises(DocumentAgentError): self.store.read(ACTOR, PROJECT, handle, name)
        for bad in (ArtifactHandle('../outside', '0' * 64), ArtifactHandle(handle.bundle_id, '0' * 64), None):
            with self.assertRaises(DocumentAgentError): self.store.describe(ACTOR, PROJECT, bad)
        with self.assertRaises(DocumentAgentError): self.store.put('../outside', PROJECT, self.result, original=self.source)

    def test_tampered_content_and_manifest_fail_without_disclosing_content(self):
        handle = self.put()
        path = self.folder(handle) / 'content.md'
        path.write_bytes(b'CORRUPT_PRIVATE_CANARY')
        with self.assertRaises(DocumentAgentError) as error: self.store.read(ACTOR, PROJECT, handle, 'content.md')
        self.assertNotIn('CANARY', str(error.exception))
        (self.folder(handle) / 'manifest.json').write_bytes(b'{}')
        with self.assertRaises(DocumentAgentError): self.store.describe(ACTOR, PROJECT, handle)

    def test_hard_linked_output_is_denied(self):
        handle = self.put()
        path = self.folder(handle) / 'content.md'
        os.link(path, self.root / 'same-content.md')
        with self.assertRaises(DocumentAgentError): self.store.read(ACTOR, PROJECT, handle, 'content.md')

    def test_linked_ancestor_is_denied(self):
        handle = self.put()
        folder = self.folder(handle)
        moved = folder.with_name('e' * 32)
        folder.rename(moved)
        try:
            os.symlink(moved, folder, target_is_directory=True)
        except OSError:
            # Windows may lack developer-mode symlink privilege. The common
            # reparse-point predicate remains covered in file-reader tests.
            self.skipTest('OS symlink privilege unavailable')
        with self.assertRaises(DocumentAgentError): self.store.describe(ACTOR, PROJECT, handle)
        folder.unlink()

    def test_source_output_hash_conflicts_fail_before_any_bundle_write(self):
        for result, original in ((self.result, b'changed'), (self.result, None),
                                 (replace(self.result, artifacts=(replace(self.result.artifacts[0], sha256='0' * 64),)), self.source)):
            with self.assertRaises(DocumentAgentError): self.store.put(ACTOR, PROJECT, result, original=original)
        self.assertEqual([], list(self.root.iterdir()))

    def test_duplicate_and_oversized_artifacts_fail_before_write(self):
        for artifacts in ((self.result.artifacts[0],) * 2,
                          (Artifact('md', MEDIA['md'], b'x' * 20_000_001, digest(b'x' * 20_000_001)),)):
            with self.assertRaises(DocumentAgentError): self.store.put(ACTOR, PROJECT, replace(self.result, artifacts=artifacts), original=self.source)
        self.assertEqual([], list(self.root.iterdir()))

    def test_concurrent_publication_is_immutable_and_never_overwrites(self):
        with ThreadPoolExecutor(max_workers=4) as executor:
            handles = list(executor.map(lambda _: self.put(), range(8)))
        self.assertEqual(8, len({handle.bundle_id for handle in handles}))
        for handle in handles:
            self.assertEqual(self.source, self.store.read(ACTOR, PROJECT, handle, 'original.docx'))
        fixed = type('FixedID', (), {'hex': handles[0].bundle_id})()
        with patch('skyra_file_skills.document_agent.artifacts.uuid.uuid4', return_value=fixed), self.assertRaises(DocumentAgentError): self.put()
        self.assertEqual(self.source, self.store.read(ACTOR, PROJECT, handles[0], 'original.docx'))

    def test_revocation_during_publication_leaves_no_committed_manifest(self):
        original_write = self.store._write
        def revoke(folder, name, data):
            original_write(folder, name, data)
            self.grants.clear()
        with patch.object(self.store, '_write', side_effect=revoke), self.assertRaises(DocumentAgentError): self.put()
        self.assertEqual([], list(self.root.rglob('manifest.json')))

    def test_failed_partial_publication_never_returns_a_handle_or_manifest(self):
        with patch.object(self.store, '_write', side_effect=OSError('Synthetic write failure')), self.assertRaises(DocumentAgentError): self.put()
        self.assertEqual([], list(self.root.rglob('manifest.json')))

    def test_reuse_requires_exact_source_options_policy_and_current_permission(self):
        handle = self.put()
        expected = {'source_sha256': digest(self.source), 'request_sha256': 'd' * 64, 'policy': 'word-reference-v1'}
        self.store.validate_reuse(ACTOR, PROJECT, handle, **expected)
        for changes in ({'source_sha256': '0' * 64}, {'request_sha256': '0' * 64}, {'policy': 'native-word-render-v1'}):
            with self.assertRaises(DocumentAgentError): self.store.validate_reuse(ACTOR, PROJECT, handle, **{**expected, **changes})
        (self.folder(handle) / 'content.md').write_bytes(b'Changed cached content')
        with self.assertRaises(DocumentAgentError): self.store.validate_reuse(ACTOR, PROJECT, handle, **expected)

    def test_revocation_during_read_does_not_return_original_bytes(self):
        handle = self.put()
        read = self.store._read
        def revoke(folder, name, limit):
            data = read(folder, name, limit)
            if name == 'original.docx': self.grants.clear()
            return data
        with patch.object(self.store, '_read', side_effect=revoke), self.assertRaises(DocumentAgentError): self.store.read(ACTOR, PROJECT, handle, 'original.docx')

    def test_changed_storage_schema_is_not_reused_even_with_a_matching_file_hash(self):
        handle = self.put()
        path = self.folder(handle) / 'manifest.json'
        value = json.loads(path.read_bytes());value['engine_version'] = 'unsupported-future-version'
        raw = json.dumps(value).encode();path.write_bytes(raw)
        with self.assertRaises(DocumentAgentError): self.store.describe(ACTOR, PROJECT, ArtifactHandle(handle.bundle_id, digest(raw)))

    def test_real_create_edit_convert_roundtrip_through_stored_handles(self):
        from docx import Document
        agent = DocumentAgent(sys.executable)
        created = agent.create({'schema_version': 1, 'title': 'Reusable pipeline', 'blocks': [
            {'kind': 'paragraph', 'runs': [{'text': 'Original paragraph'}]}]})
        created_handle = self.store.put(ACTOR, PROJECT, created)
        data = self.store.read(ACTOR, PROJECT, created_handle, 'output.docx')
        change = {'expected_sha256': digest(data), 'changes': [{'locator': 'body/block/2',
            'expected_text_sha256': digest(b'Original paragraph'), 'runs': [{'text': 'Reviewed replacement'}]}]}
        edited = agent.edit(data, 'source.docx', change)
        edited_handle = self.store.put(ACTOR, PROJECT, edited, original=data)
        edited_bytes = self.store.read(ACTOR, PROJECT, edited_handle, 'output.docx')
        self.assertEqual('Reviewed replacement', Document(io.BytesIO(edited_bytes)).paragraphs[1].text)
        reference = agent.convert(edited_bytes, 'edited.docx', 'md')
        reference_handle = self.store.put(ACTOR, PROJECT, reference, original=edited_bytes)
        self.assertIn(b'Reviewed replacement', self.store.read(ACTOR, PROJECT, reference_handle, 'content.md'))
        self.assertEqual(data, self.store.read(ACTOR, PROJECT, created_handle, 'output.docx'))

    def test_deep_storage_paths_do_not_truncate_ids_or_fail_at_windows_max_path(self):
        long_root = self.root / ('x' * 90) / ('y' * 80)
        target = storage_path(long_root)
        self.assertTrue(target.is_relative_to(storage_path(self.root)))
        target.mkdir(parents=True)
        try:
            store = DocumentArtifactStore(long_root, self.store.authorize)
            handle = store.put(ACTOR, PROJECT, self.result, original=self.source)
            self.assertGreater(len(str(long_root / PROJECT / ACTOR / handle.bundle_id / 'original.docx')), 260)
            self.assertEqual(self.source, store.read(ACTOR, PROJECT, handle, 'original.docx'))
            self.assertEqual(handle.manifest_sha256, digest((store.root / PROJECT / ACTOR / handle.bundle_id / 'manifest.json').read_bytes()))
        finally:
            # Verified private test subtree only; extended-path cleanup is also
            # required on Windows when the ordinary shutil path exceeds MAX_PATH.
            self.assertTrue(target.resolve().is_relative_to(storage_path(self.root).resolve()))
            shutil.rmtree(target)


if __name__ == '__main__': unittest.main()
