"""Canonical chat/job binding with real private journal and synthetic engine."""
import hashlib
import base64
import json
import time
import unittest
from unittest.mock import patch

import test_project_chat as fixture
import test_document_jobs as jobs_fixture
from test_document_jobs import ControlledAgent, request
from jarvis_core import Conflict, Denied
from skyra_file_skills.document_agent import DocumentArtifactStore, DocumentJobs
from skyra_file_skills.document_agent import DocumentAgentError
from skyra_coding_service.document_chats import ConversationDocuments
from skyra_coding_service.document_chats import DocumentAdmissionUnavailable


class DocumentChatTests(unittest.TestCase):
    def setUp(self):
        fixture.ChatTests.setUp(self)
        jobs_fixture.DocumentJobTests.setUpClass()
        self.agent = ControlledAgent(jobs_fixture.DocumentJobTests.result)
        artifacts = self.root / 'document-artifacts'; artifacts.mkdir()
        journal = self.root / 'document-jobs'; journal.mkdir()
        self.allowed = True
        self.store = DocumentArtifactStore(artifacts, lambda a, p: 'c' * 64 if self.allowed else None)
        self.jobs = DocumentJobs(journal, self.agent, self.store)
        self.adapter = ConversationDocuments(self.jobs,
            lambda a, c: hashlib.sha256((a + ':' + c).encode()).hexdigest()[:32],
            lambda a, p, c, op: self.allowed)

    def tearDown(self):
        self.agent.release.set(); self.jobs.close(wait=True)
        fixture.ChatTests.tearDown(self)

    def submit(self, title='Synthetic job'):
        return self.adapter.submit(self.core, 'owner', self.session, '1' * 32, request(title))

    def test_admission_is_idempotent_and_history_contains_no_document_content(self):
        first = self.submit('PRIVATE DOCUMENT BODY'); second = self.submit('PRIVATE DOCUMENT BODY')
        self.assertEqual(first['job_id'], second['job_id'])
        rows = self.core.messages('owner', self.session)
        self.assertEqual(1, len(rows)); self.assertNotIn('PRIVATE DOCUMENT BODY', rows[0]['content'])
        self.assertEqual('coding.document_requested', json.loads(rows[0]['content'])['kind'])
        with self.assertRaises(Conflict):self.submit('Different document')
        self.assertTrue(self.agent.entered.wait(2)); self.assertEqual(1, len(self.agent.calls))

    def test_recorded_admission_without_journal_is_not_restarted_on_retry_or_restart(self):
        with patch.object(self.jobs,'submit',side_effect=DocumentAgentError('PRIVATE_ADMISSION_DETAIL')) as submit:
            with self.assertRaises(DocumentAgentError):self.submit()
            with self.assertRaises(DocumentAdmissionUnavailable):self.submit()
            self.assertEqual(1,submit.call_count)
        self.assertEqual([],self.agent.calls);self.assertEqual(1,len(self.core.messages('owner',self.session)))
        self.assertNotIn('PRIVATE',json.dumps(self.core.messages('owner',self.session)))
        self.jobs.close(wait=True)
        self.jobs=DocumentJobs(self.root/'document-jobs',self.agent,self.store)
        self.adapter=ConversationDocuments(self.jobs,
            lambda a,c:hashlib.sha256((a+':'+c).encode()).hexdigest()[:32],
            lambda a,p,c,op:self.allowed)
        with patch.object(self.jobs,'submit',wraps=self.jobs.submit) as submit:
            with self.assertRaises(DocumentAdmissionUnavailable):self.submit()
            submit.assert_not_called()
        self.assertEqual([],self.jobs.journal.records())

    def test_rolled_back_transaction_cannot_launch_unreferenced_document_work(self):
        with self.assertRaises(Conflict):
            with self.core.transaction():
                self.submit()
        self.assertEqual([],self.core.messages('owner',self.session))
        self.assertEqual([],self.agent.calls)
        self.assertEqual(0,self.jobs.diagnostics()['outstanding'])

    def test_other_chat_and_owner_cannot_query_or_stop_job(self):
        job = self.submit()['job_id']; other = self.core.create_conversation('owner', self.project)
        for method in (self.adapter.status, self.adapter.stop, self.adapter.artifacts):
            with self.assertRaises(Denied):method(self.core, 'owner', other, job)
            with self.assertRaises(Denied):method(self.core, 'other', self.session, job)

    def test_revocation_denies_access_and_new_admission(self):
        job = self.submit()['job_id']; self.allowed = False
        with self.assertRaises(Denied):self.adapter.status(self.core, 'owner', self.session, job)
        with self.assertRaises(Denied):self.adapter.stop(self.core, 'owner', self.session, job)
        with self.assertRaises(Denied):self.submit()

    def test_stop_is_owned_and_late_results_are_withheld(self):
        job = self.submit()['job_id']; self.assertTrue(self.agent.entered.wait(2))
        self.assertEqual('cancelled', self.adapter.stop(self.core, 'owner', self.session, job)['state'])
        self.agent.release.set()
        with self.assertRaises(Denied):self.adapter.artifacts(self.core, 'owner', self.session, job)

    def test_completed_artifacts_are_metadata_only_and_canonical_scope_required(self):
        self.agent.release.set(); job = self.submit()['job_id']
        deadline = time.monotonic() + 5
        while self.adapter.status(self.core, 'owner', self.session, job)['state'] in {'queued', 'running'}:
            if time.monotonic() > deadline:self.fail('Document job did not complete')
            time.sleep(.01)
        result = self.adapter.artifacts(self.core, 'owner', self.session, job)
        self.assertIn('output.docx', [entry['name'] for entry in result['files']])
        self.assertNotIn('bundle_id', json.dumps(result)); self.assertFalse(result['render_verified'])
        chunk = self.adapter.content_chunk(self.core, 'owner', self.session, job, 'output.docx', limit=128)
        self.assertEqual(128, len(base64.b64decode(chunk['data']))); self.assertFalse(chunk['complete'])
        with self.assertRaises(ValueError):self.adapter.content_chunk(self.core, 'owner', self.session, job, 'output.docx', limit=True)
        with self.assertRaises(DocumentAgentError):self.adapter.content_chunk(self.core, 'owner', self.session, job, '../private.env')
        first = self.adapter.record_status(self.core, 'owner', self.session, job)
        self.assertEqual(first, self.adapter.record_status(self.core, 'owner', self.session, job))
        statuses = [m for m in self.core.messages('owner', self.session) if json.loads(m['content'])['kind'] == 'coding.document_status']
        self.assertEqual(1, len(statuses))

    def test_principal_change_during_admission_never_dispatches(self):
        calls = []
        def changing(actor, conversation):
            calls.append(conversation)
            return ('a' if len(calls) == 1 else 'b') * 32
        self.adapter.principal = changing
        with self.assertRaises(Denied):self.submit()
        self.assertEqual([], self.agent.calls)

    def test_two_chats_keep_separate_jobs_and_stop_only_selected_chat(self):
        first = self.submit()['job_id']
        second_chat = self.core.create_conversation('owner', self.project)
        second = self.adapter.submit(self.core, 'owner', second_chat, '1' * 32, request())['job_id']
        self.assertNotEqual(first, second)
        self.adapter.stop(self.core, 'owner', self.session, first)
        self.assertIn(self.adapter.status(self.core, 'owner', second_chat, second)['state'], {'queued', 'running'})

    def test_revocation_during_binary_read_withholds_bytes(self):
        from unittest.mock import patch
        self.agent.release.set(); job = self.submit()['job_id']
        deadline = time.monotonic() + 5
        while self.adapter.status(self.core, 'owner', self.session, job)['state'] != 'completed':
            if time.monotonic() > deadline:self.fail('Document job did not complete')
            time.sleep(.01)
        original = self.store.read
        def revoke(*args):
            data = original(*args); self.allowed = False; return data
        with patch.object(self.store, 'read', side_effect=revoke), self.assertRaises(Denied):
            self.adapter.content_chunk(self.core, 'owner', self.session, job, 'output.docx')

    def test_authenticated_output_routes_preserve_scope_and_get_is_read_only(self):
        from fastapi.testclient import TestClient
        from jarvis_core.api import create_app, Credential
        from skyra_coding_service.document_api import install_document_routes
        job = self.submit()['job_id']
        token = 'synthetic-document-token'.ljust(40, '_')
        credential = Credential(hashlib.sha256(token.encode()).hexdigest(), 'owner', 'controller', frozenset())
        app = create_app(self.root / 'core.sqlite3', [credential], conversation_runtime=self.runtime)
        install_document_routes(app, self.root / 'core.sqlite3', self.adapter)
        headers = {'Authorization': 'Bearer ' + token}
        path = '/v1/conversations/' + self.session + '/documents/' + job
        before = len(self.core.messages('owner', self.session))
        with TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 50000)) as client:
            self.assertEqual(401, client.get(path).status_code)
            response = client.get(path, headers=headers)
            self.assertEqual(200, response.status_code, response.text)
            self.assertNotIn('permission_revision', response.json())
            self.assertEqual(before, len(self.core.messages('owner', self.session)))
            other = self.core.create_conversation('owner', self.project)
            self.assertEqual(403, client.get(path.replace(self.session, other), headers=headers).status_code)
            self.assertEqual(400, client.get(path.replace(job, 'invalid'), headers=headers).status_code)
            self.assertEqual(422, client.get(path + '/content?name=../private.env', headers=headers).status_code)
            self.assertEqual(422, client.get(path + '/content?name=output.docx&limit=32769', headers=headers).status_code)
            stopped = client.post(path + '/stop', headers=headers)
            self.assertEqual('cancelled', stopped.json()['state'])
            self.assertEqual(403, client.get(path + '/artifacts', headers=headers).status_code)
            self.allowed = False
            self.assertEqual(403, client.get(path, headers=headers).status_code)

    def test_download_cache_reuses_verified_bytes_but_never_authorization(self):
        from unittest.mock import patch
        self.agent.release.set();job=self.submit()['job_id']
        deadline=time.monotonic()+5
        while self.adapter.status(self.core,'owner',self.session,job)['state']!='completed':
            if time.monotonic()>deadline:self.fail('Document worker deadline')
            time.sleep(.01)
        with patch.object(self.store,'read',wraps=self.store.read) as reader:
            first=self.adapter.content_chunk(self.core,'owner',self.session,job,'output.docx',0,128)
            second=self.adapter.content_chunk(self.core,'owner',self.session,job,'output.docx',128,128)
            self.assertEqual(1,reader.call_count);self.assertEqual(first['sha256'],second['sha256'])
            self.allowed=False
            with self.assertRaises(Denied):self.adapter.content_chunk(self.core,'owner',self.session,job,'output.docx',256,128)
        self.adapter.clear_downloads();self.assertEqual(0,len(self.adapter._downloads))
