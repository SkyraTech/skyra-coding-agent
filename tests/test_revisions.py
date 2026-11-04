"""Real canonical repair cycles with deterministic providers; no online calls."""
import unittest
from concurrent.futures import ThreadPoolExecutor
import test_delegation as fixtures


class RevisionTests(unittest.TestCase):
    setUp = fixtures.DelegationTests.setUp
    tearDown = fixtures.DelegationTests.tearDown
    credential = fixtures.DelegationTests.credential
    app = fixtures.DelegationTests.app
    call = fixtures.DelegationTests.call
    approve = fixtures.DelegationTests.approve
    submit = fixtures.DelegationTests.submit
    drive = fixtures.DelegationTests.drive

    def prepared(self, calls=3):
        connection = self.approve(template={**self.template, 'max_calls': calls, 'max_cycles': calls, 'auto_accept': False}, total_calls=calls)
        task = self.submit(connection).json()
        job = self.drive(task['task_id'], 'waiting_review')
        proposal = self.runtime.get(self.core, 'owner', job['proposal'])
        self.path = f"/v1/coding-tasks/{job['id']}/revision"
        self.body = dict(project_id=self.project, session_id=self.session, proposal_id=proposal['id'],
            context_sha256=proposal['context_sha256'], response_sha256=proposal['response_sha256'],
            feedback='Keep this patch minimal and preserve the protected tests.', allow_model_call=True)
        return job, proposal

    def test_revision_preserves_proposal_scope_reserved_budget_and_idempotent_history(self):
        job, proposal = self.prepared()
        options = self.call('GET', self.path, token='owner-token')
        self.assertTrue(options.json()['eligible'])
        self.assertEqual(2, options.json()['remaining_calls'])
        response = self.call('POST', self.path, self.body, 'owner-token')
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual('queued', response.json()['state'])
        self.assertEqual(1, self.provider.calls)
        corrected = self.drive(job['id'], 'waiting_review')
        self.assertEqual(2, self.provider.calls)
        self.assertEqual(2, corrected['cycle'])
        self.assertEqual('rejected_review', corrected['cycles'][0]['state'])
        self.assertEqual(proposal['response'], self.runtime.get(self.core, 'owner', proposal['id'])['response'])
        self.assertEqual(self.body['feedback'], corrected['cycles'][1]['diagnostics']['proposal_review']['feedback'])
        sent=self.provider.contexts[-1]
        self.assertEqual(self.body['feedback'],sent['diagnostics']['proposal_review']['feedback'])
        self.assertEqual(proposal['response'],sent['diagnostics']['proposal_review']['previous_response'])
        self.assertEqual(job['goal'],sent['goal'])
        self.assertEqual(job['config']['files'],[item['path'] for item in sent['files']])
        self.assertEqual(job['config']['files'], corrected['config']['files'])
        self.assertEqual(3, self.core.db.execute('SELECT reserved_calls FROM coding_connections').fetchone()[0])
        self.assertEqual(2, self.core.db.execute('SELECT count(*) FROM messages').fetchone()[0])
        retry = self.call('POST', self.path, self.body, 'owner-token')
        self.assertEqual(200, retry.status_code, retry.text)
        self.assertEqual(2, self.provider.calls)
        self.assertEqual(2, self.core.db.execute('SELECT count(*) FROM messages').fetchone()[0])
        self.assertEqual(409, self.call('POST', self.path, {**self.body, 'feedback': 'Different review'}, 'owner-token').status_code)
        self.core.set_policy('owner', self.project, 'read_only', [])
        self.assertEqual(200, self.call('POST', self.path, self.body, 'owner-token').status_code)
        self.assertEqual(2, self.provider.calls)

    def test_concurrent_identical_feedback_does_not_create_two_cycles_or_chat_receipts(self):
        job, _ = self.prepared()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _: self.call('POST', self.path, self.body, 'owner-token'), range(2)))
        self.assertEqual([200,200], [r.status_code for r in results])
        self.assertEqual(2, self.jobs.get(self.core, 'owner', job['id'])['cycle'])
        self.assertEqual(2, self.core.db.execute('SELECT count(*) FROM messages').fetchone()[0])
        self.assertEqual(1, self.provider.calls)

    def test_exhausted_original_task_does_not_borrow_connection_budget(self):
        self.prepared(calls=1)
        options = self.call('GET', self.path, token='owner-token').json()
        self.assertFalse(options['eligible']); self.assertEqual('budget_exhausted', options['reason'])
        self.assertEqual(409, self.call('POST', self.path, self.body, 'owner-token').status_code)
        self.assertEqual(1, self.provider.calls)
        self.assertEqual(0, self.core.db.execute('SELECT count(*) FROM messages').fetchone()[0])

    def test_disabled_host_execution_cannot_queue_a_new_revision(self):
        self.prepared()
        with fixtures.local_client(self.app(enabled=False)) as client:
            headers={'Authorization':'Bearer '+fixtures.secret('owner-token')}
            options=client.get(self.path,headers=headers)
            self.assertEqual('service_disabled',options.json()['reason'])
            self.assertFalse(options.json()['eligible'])
            self.assertEqual(409,client.post(self.path,json=self.body,headers=headers).status_code)
        self.assertEqual(1,self.provider.calls)
        self.assertEqual(0,self.core.db.execute('SELECT count(*) FROM messages').fetchone()[0])

    def test_wrong_scope_roles_hashes_consent_and_extra_authority_are_rejected(self):
        self.prepared()
        for changes, expected in [({'session_id': self.other_session}, 403), ({'project_id': self.other_project}, 403),
                                  ({'response_sha256': '0'*64}, 409), ({'allow_model_call': False}, 422),
                                  ({'feedback': ' '}, 422), ({'max_calls': 64}, 422)]:
            response = self.call('POST', self.path, {**self.body, **changes}, 'owner-token')
            self.assertEqual(expected, response.status_code, response.text)
        for role in ['jarvis-token', 'worker-token', 'legacy-agent-token']:
            self.assertEqual(403, self.call('GET', self.path, token=role).status_code)
            self.assertEqual(403, self.call('POST', self.path, self.body, role).status_code)
        self.assertEqual(1, self.provider.calls)
        self.assertEqual(0, self.core.db.execute('SELECT count(*) FROM messages').fetchone()[0])

    def test_stale_source_or_connection_cannot_start_a_correction(self):
        job, _ = self.prepared()
        (self.workspace.root/'app.py').write_text('def answer():\n    return 7\n', encoding='utf-8')
        self.assertEqual(409, self.call('POST', self.path, self.body, 'owner-token').status_code)
        self.assertEqual(1, self.jobs.get(self.core, 'owner', job['id'])['cycle'])
        self.core.set_policy('owner', self.project, 'read_only', [])
        self.assertEqual('connection_unavailable', self.call('GET', self.path, token='owner-token').json()['reason'])
        self.assertEqual(409, self.call('POST', self.path, self.body, 'owner-token').status_code)
        self.assertEqual(1, self.provider.calls)
        self.assertEqual(0, self.core.db.execute('SELECT count(*) FROM messages').fetchone()[0])
