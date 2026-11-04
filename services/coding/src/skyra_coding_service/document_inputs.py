"""Trusted conversation-to-document snapshots; no model-supplied filesystem roots.

This adapter does not grant authoring, launch jobs or disclose bytes to providers.
The caller must revalidate snapshots before admitting work and publishing results.
"""
from dataclasses import dataclass
import hashlib
from pathlib import PurePosixPath

from jarvis_core import Denied
from jarvis_core.store import encode
from skyra_file_skills import LocalFiles, FileReadError
from skyra_file_skills.document_agent import DocumentInput
from .attachments import AttachmentStore, ID
from .workspaces import _directory


@dataclass(frozen=True)
class ChatDocumentSnapshot:
    project: str
    conversation: str
    inputs: tuple[DocumentInput, ...]
    workspace_identity: str
    sources: tuple[tuple[str, str, str], ...]


def _workspace(core, actor, conversation):
    project = core.conversation_project(actor, conversation)
    row = core.db.execute('SELECT directory,identity FROM coding_workspaces WHERE project=?', (project,)).fetchone()
    if row is None:
        raise Denied('Document project folder unavailable')
    root, identity = _directory(row['directory'])
    if encode(identity) != row['identity']:
        raise Denied('Document project folder changed')
    return project, root, row['identity']


def _read(core, actor, conversation, root, kind, source):
    if kind == 'attachment':
        store = AttachmentStore(core)
        row = store.get(actor, conversation, source)
        if row['state'] != 'ready':
            raise FileReadError('Document attachment unavailable')
        name, data = row['original_name'], store.read_bytes(actor, conversation, source)
    elif kind == 'workspace':
        name = PurePosixPath(source).name
        data = LocalFiles(root, include_documents=True).read_bytes(source)
    else:
        raise ValueError('Unsupported document source')
    if PurePosixPath(name).suffix.lower() != '.docx' or not 1 <= len(data) <= 1_048_576:
        raise ValueError('Document agent currently requires a bounded DOCX input')
    return name, data


def capture_document_inputs(core, actor, conversation, *, attachment_ids=(), workspace_paths=()):
    """Select exact sources after canonical ownership checks; never scan whole roots."""
    for values in (attachment_ids, workspace_paths):
        if not isinstance(values, (tuple, list)) or any(not isinstance(item, str) for item in values):
            raise ValueError('Invalid document source selection')
    if len(attachment_ids) + len(workspace_paths) > 20:
        raise ValueError('Document input limit exceeded')
    if any(not ID.fullmatch(value) for value in attachment_ids):
        raise ValueError('Invalid document attachment')
    sources = [('attachment', item) for item in attachment_ids] + [('workspace', item) for item in workspace_paths]
    if len(set(sources)) != len(sources):
        raise ValueError('Duplicate document source')
    project, root, identity = _workspace(core, actor, conversation)
    inputs, references = [], []
    for kind, source in sources:
        name, data = _read(core, actor, conversation, root, kind, source)
        # Opaque IDs are scoped to this conversation; paths remain host-side metadata.
        input_id = hashlib.sha256(encode([conversation, kind, source]).encode()).hexdigest()[:32]
        inputs.append(DocumentInput(input_id, name, data))
        references.append((kind, source, hashlib.sha256(data).hexdigest()))
    snapshot = ChatDocumentSnapshot(project, conversation, tuple(inputs), identity, tuple(references))
    validate_document_inputs(core, actor, snapshot)
    return snapshot


def validate_document_inputs(core, actor, snapshot):
    """Recheck live ownership, folder binding and exact bytes; fail closed on changes."""
    if not isinstance(snapshot, ChatDocumentSnapshot):
        raise ValueError('Invalid document snapshot')
    project, root, identity = _workspace(core, actor, snapshot.conversation)
    if (project, identity) != (snapshot.project, snapshot.workspace_identity):
        raise Denied('Document project scope changed')
    for kind, source, expected in snapshot.sources:
        _, data = _read(core, actor, snapshot.conversation, root, kind, source)
        if hashlib.sha256(data).hexdigest() != expected:
            raise Denied('Document input changed')
    # Slow file reads must not turn a concurrently removed/rebound project into
    # an admitted snapshot. No database write transaction is held while reading.
    final_project, _, final_identity = _workspace(core, actor, snapshot.conversation)
    if (final_project, final_identity) != (project, identity):
        raise Denied('Document project scope changed')
