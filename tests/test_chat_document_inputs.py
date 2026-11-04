"""Real canonical project/attachment scope; no external provider calls."""
import base64
import hashlib
import unittest
from unittest.mock import patch

import test_project_chat as fixture
from jarvis_core import Denied
from skyra_file_skills import FileReadError
from skyra_file_skills.formats.word.author import create_word
from skyra_coding_service.attachments import AttachmentStore
from skyra_coding_service.document_inputs import capture_document_inputs, validate_document_inputs


class ChatDocumentInputTests(unittest.TestCase):
    setUp = fixture.ChatTests.setUp
    tearDown = fixture.ChatTests.tearDown

    def document(self, title='Synthetic document'):
        return create_word({'schema_version': 1, 'title': title, 'blocks': []})

    def capture(self, **kwargs):
        return capture_document_inputs(self.core, 'owner', self.session, **kwargs)

    def upload(self):
        data = self.document()
        store = AttachmentStore(self.core)
        row = store.begin('owner', self.session, 'brief.docx', len(data), hashlib.sha256(data).hexdigest(), '1' * 32)
        for offset in range(0, len(data), 32768):
            row = store.chunk('owner', self.session, row['attachment_id'], offset, base64.b64encode(data[offset:offset+32768]).decode())
        self.assertEqual('ready', row['state'])
        return row['attachment_id'], data

    def test_workspace_snapshot_has_exact_bytes_and_opaque_scoped_id(self):
        data = self.document(); (self.folder / 'brief.docx').write_bytes(data)
        snapshot = self.capture(workspace_paths=['brief.docx'])
        self.assertEqual(data, snapshot.inputs[0].data)
        self.assertEqual('brief.docx', snapshot.inputs[0].name)
        self.assertEqual(32, len(snapshot.inputs[0].input_id))
        self.assertEqual(snapshot, self.capture(workspace_paths=['brief.docx']))
        other = self.core.create_conversation('owner', self.project)
        second = capture_document_inputs(self.core, 'owner', other, workspace_paths=['brief.docx'])
        self.assertNotEqual(snapshot.inputs[0].input_id, second.inputs[0].input_id)

    def test_ready_attachment_snapshot_and_cross_conversation_denial(self):
        attachment, data = self.upload()
        self.assertEqual(data, self.capture(attachment_ids=[attachment]).inputs[0].data)
        other = self.core.create_conversation('owner', self.project)
        with self.assertRaises(Denied):
            capture_document_inputs(self.core, 'owner', other, attachment_ids=[attachment])

    def test_changed_workspace_and_attachment_bytes_are_rejected(self):
        (self.folder / 'brief.docx').write_bytes(self.document())
        snapshot = self.capture(workspace_paths=['brief.docx'])
        (self.folder / 'brief.docx').write_bytes(self.document('Changed'))
        with self.assertRaises(Denied):validate_document_inputs(self.core, 'owner', snapshot)
        attachment, _ = self.upload(); snapshot = self.capture(attachment_ids=[attachment])
        store = AttachmentStore(self.core)
        (store._folder('owner', self.session) / (attachment + '.txt')).write_bytes(b'tampered')
        with self.assertRaises(FileReadError):validate_document_inputs(self.core, 'owner', snapshot)

    def test_foreign_owner_and_removed_workspace_are_denied(self):
        snapshot = self.capture()
        with self.assertRaises(Denied):validate_document_inputs(self.core, 'other', snapshot)
        self.core.db.execute('DELETE FROM coding_workspaces WHERE project=?', (self.project,))
        with self.assertRaises(Denied):validate_document_inputs(self.core, 'owner', snapshot)

    def test_protected_paths_and_non_docx_are_denied(self):
        for path in ['../brief.docx', str(self.folder / 'brief.docx'), '.env', 'app.ts', 'secrets/brief.docx']:
            with self.subTest(path=path), self.assertRaises((ValueError, FileReadError)):
                self.capture(workspace_paths=[path])

    def test_duplicate_invalid_and_oversized_selections_are_rejected(self):
        for kwargs in [{'workspace_paths': ['a.docx'] * 21}, {'workspace_paths': ['a.docx'] * 2},
                       {'attachment_ids': ['invalid']}, {'workspace_paths': 'a.docx'}, {'workspace_paths': [None]}]:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):self.capture(**kwargs)

    def test_capture_does_not_create_history_jobs_or_model_calls(self):
        before = self.core.db.execute('SELECT count(*) FROM messages').fetchone()[0]
        self.capture()
        self.assertEqual(before, self.core.db.execute('SELECT count(*) FROM messages').fetchone()[0])
        self.assertEqual([], self.provider.calls)

    def test_folder_binding_removed_during_read_is_rejected(self):
        import skyra_coding_service.document_inputs as module
        (self.folder / 'brief.docx').write_bytes(self.document())
        snapshot = self.capture(workspace_paths=['brief.docx'])
        original = module._read
        def remove_after_read(*args):
            result = original(*args)
            self.core.db.execute('DELETE FROM coding_workspaces WHERE project=?', (self.project,))
            return result
        with patch.object(module, '_read', side_effect=remove_after_read), self.assertRaises(Denied):
            validate_document_inputs(self.core, 'owner', snapshot)
