"""Real canonical policy generations; local workers, no provider calls."""
import unittest
import time
import json

import test_project_chat as fixture
import test_document_jobs as jobs_fixture
from jarvis_core import Denied
from skyra_file_skills.document_agent import DocumentAgentError, DocumentAgent, DocumentJobRequest
from skyra_coding_service.document_host import DocumentHost, install_document_host


class DocumentHostTests(unittest.TestCase):
    def setUp(self):
        fixture.ChatTests.setUp(self)
        jobs_fixture.DocumentJobTests.setUpClass()
        self.agent = jobs_fixture.ControlledAgent(jobs_fixture.DocumentJobTests.result)
        self.host = DocumentHost(self.root / 'core.sqlite3', self.root, None, agent=self.agent)

    def tearDown(self):
        self.agent.release.set(); self.host.jobs.close(wait=True)
        fixture.ChatTests.tearDown(self)

    def test_read_only_and_ask_never_grant_authoring(self):
        for mode in ('read_only', 'ask'):
            self.core.set_policy('owner', self.project, mode, [])
            self.assertTrue(self.host.authorize('owner', self.project, self.session, 'read'))
            self.assertFalse(self.host.authorize('owner', self.project, self.session, 'create'))
            with self.assertRaises(Denied):
                self.host.documents.submit(self.core, 'owner', self.session, '1' * 32, jobs_fixture.request())
        self.assertEqual([], self.agent.calls)

    def test_full_grant_revoke_and_regrant_do_not_resurrect_old_outputs(self):
        self.core.set_policy('owner', self.project, 'full', [])
        revision = self.host.revision(self.session, self.project)
        job = self.host.documents.submit(self.core, 'owner', self.session, '1' * 32, jobs_fixture.request())['job_id']
        self.assertTrue(self.agent.entered.wait(2))
        self.core.set_policy('owner', self.project, 'read_only', [])
        self.core.set_policy('owner', self.project, 'full', [])
        self.assertNotEqual(revision, self.host.revision(self.session, self.project))
        with self.assertRaises(DocumentAgentError):
            self.host.documents.status(self.core, 'owner', self.session, job)
        self.agent.release.set()

    def test_foreign_owner_project_and_removed_folder_are_denied(self):
        with self.assertRaises(Denied):self.host.authorize('other', self.project, self.session, 'read')
        with self.assertRaises(Denied):self.host.authorize('owner', 'f' * 32, self.session, 'read')
        self.assertIsNone(self.host.revision(self.session, 'f' * 32))
        self.core.db.execute('DELETE FROM coding_workspaces WHERE project=?', (self.project,))
        with self.assertRaises(Denied):self.host.revision(self.session, self.project)

    def test_context_exit_closes_owned_worker_without_a_model_request(self):
        from fastapi.testclient import TestClient
        from jarvis_core.api import create_app, Credential
        import hashlib
        token = 'synthetic-host-token'.ljust(40, '_')
        owner = Credential(hashlib.sha256(token.encode()).hexdigest(), 'owner', 'controller', frozenset())
        app = create_app(self.root / 'core.sqlite3', [owner], conversation_runtime=self.runtime)
        extra = self.root / 'second-host'; extra.mkdir()
        host = install_document_host(app, self.root / 'core.sqlite3', extra, None)
        with TestClient(app):self.assertFalse(host.jobs.closed)
        self.assertTrue(host.jobs.closed)

    def test_restarting_host_preserves_policy_revision(self):
        revision = self.host.revision(self.session, self.project)
        self.host.jobs.close(wait=True)
        self.host = DocumentHost(self.root / 'core.sqlite3', self.root, None, agent=self.agent)
        self.assertEqual(revision, self.host.revision(self.session, self.project))

    def test_background_progress_is_canonical_and_restart_does_not_duplicate_it(self):
        from unittest.mock import patch
        self.core.set_policy('owner', self.project, 'full', [])
        self.agent.release.set()
        job = self.host.documents.submit(self.core, 'owner', self.session, '1' * 32, jobs_fixture.request())['job_id']
        deadline = time.monotonic() + 5
        while self.host.jobs.diagnostics()['outstanding']:
            if time.monotonic() > deadline:self.fail('Worker did not drain')
            time.sleep(.01)
        rows = self.core.messages('owner', self.session)
        statuses = [json.loads(row['content'])['state'] for row in rows if json.loads(row['content'])['kind'] == 'coding.document_status']
        self.assertEqual(['queued', 'running', 'completed'], statuses)
        self.assertEqual(0, self.host.jobs.log_failures)
        self.host.jobs.close(wait=True)
        with patch.object(DocumentHost,'_record_event',side_effect=AssertionError('Unchanged history should not be republished')) as emit:
            self.host = DocumentHost(self.root / 'core.sqlite3', self.root, None, agent=self.agent)
        self.assertEqual(0,emit.call_count)
        self.assertEqual(rows, self.core.messages('owner', self.session))
        self.assertEqual('completed', self.host.documents.status(self.core, 'owner', self.session, job)['state'])

    def test_restart_reconciles_a_missing_terminal_history_record_once(self):
        from unittest.mock import patch
        self.core.set_policy('owner',self.project,'full',[]);self.agent.release.set()
        job=self.host.documents.submit(self.core,'owner',self.session,'3'*32,DocumentJobRequest('create',spec={'schema_version':1,'title':'Synthetic reconciliation','blocks':[]}))['job_id']
        deadline=time.monotonic()+5
        while self.host.jobs.diagnostics()['outstanding']:
            if time.monotonic()>deadline:self.fail('Worker deadline')
            time.sleep(.01)
        self.host.jobs.close(wait=True)
        self.core.db.execute('DELETE FROM messages WHERE conversation=? AND request_id=?',(self.session,'document-status:'+job+':completed:finished'))
        original=DocumentHost._record_event
        with patch.object(DocumentHost,'_record_event',autospec=True,side_effect=original) as emit:
            self.host=DocumentHost(self.root/'core.sqlite3',self.root,None,agent=self.agent)
        self.assertEqual(1,emit.call_count);self.assertEqual(0,self.host.jobs.log_failures)
        rows=[json.loads(m['content']) for m in self.core.messages('owner',self.session)]
        self.assertEqual(1,sum(row.get('state')=='completed' for row in rows))

    def test_actual_document_worker_publishes_private_output_through_owned_download(self):
        import base64, io
        from docx import Document
        python = fixture.ROOT / '.runtime/document-reader-env/Scripts/python.exe'
        self.assertTrue(python.is_file(), 'Configured isolated document runtime required')
        self.host.jobs.agent = DocumentAgent(str(python))
        self.core.set_policy('owner', self.project, 'full', [])
        job = self.host.documents.submit(self.core, 'owner', self.session, '2' * 32,
            jobs_fixture.request('Synthetic host acceptance'))['job_id']
        deadline = time.monotonic() + 25
        while self.host.jobs.diagnostics()['outstanding']:
            if time.monotonic() > deadline:self.fail('Isolated document worker exceeded test deadline')
            time.sleep(.02)
        self.assertEqual('completed', self.host.documents.status(self.core, 'owner', self.session, job)['state'])
        parts, offset = [], 0
        while True:
            chunk = self.host.documents.content_chunk(self.core, 'owner', self.session, job, 'output.docx', offset)
            parts.append(base64.b64decode(chunk['data'])); offset = chunk['next_offset']
            if chunk['complete']:break
        document = Document(io.BytesIO(b''.join(parts)))
        self.assertIn('Synthetic host acceptance', '\n'.join(p.text for p in document.paragraphs))
        self.assertFalse((self.folder / 'output.docx').exists())
