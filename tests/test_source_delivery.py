import json
import os
import unittest
import test_delegation as fixture
from skyra_coding.delivery import Delivery


@unittest.skipUnless(os.name == 'nt', 'Native protected-test fixture requires Windows')
class SourceDeliveryTests(unittest.TestCase):
    setUp = fixture.DelegationTests.setUp
    tearDown = fixture.DelegationTests.tearDown
    credential = fixture.DelegationTests.credential
    app = fixture.DelegationTests.app
    call = fixture.DelegationTests.call
    approve = fixture.DelegationTests.approve
    submit = fixture.DelegationTests.submit
    drive = fixture.DelegationTests.drive

    def completed(self, mode='full'):
        connection = self.approve(template={**self.template, 'auto_accept': True})
        task = self.submit(connection).json()
        self.drive(task['task_id'], 'completed')
        self.worker.delivery = Delivery(self.worker, [{'project_id': self.project, 'resource_id': 'source:fixture',
            'workspace_resource': 'workspace:fixture', 'directory': str(self.source)}])
        if mode != 'full': self.core.set_policy('owner', self.project, mode, ['workspace:fixture'])
        self.identity = task['task_id']
        return task

    def route(self, action='', body=None, token='owner-token', method='POST'):
        path = f'/v1/coding-tasks/{self.identity}/source-delivery' + ('/' + action if action else '')
        return self.call(method, path, body, token)

    def review(self):
        response = self.route('preview', {'target': 'source:fixture'})
        self.assertEqual(200, response.status_code, response.text)
        return response.json()

    def confirm(self, review, request='source-intent'):
        return self.route('confirm', {'target': 'source:fixture', 'expected_sha256': review['sha256'], 'request_id': request})

    def tick(self):
        response = self.call('POST', '/v1/runner/tick', {'project': self.project}, 'worker-token')
        self.assertEqual(200, response.status_code, response.text)
        return response.json()

    def test_review_is_read_only_confirm_is_durable_and_worker_delivers_once(self):
        self.completed()
        review = self.review()
        self.assertTrue(review['plan']['grants_source_write'])
        self.assertNotIn('source:fixture', json.loads(self.core._owned('owner', self.project)['resources']))
        self.assertIn('return 41', (self.source/'app.py').read_text())
        response = self.confirm(review)
        self.assertEqual(201, response.status_code, response.text)
        receipt = response.json()
        self.assertEqual(receipt, self.confirm(review).json())
        self.assertIn('return 41', (self.source/'app.py').read_text())
        protected = (self.source/'tests/test_app.py').read_bytes()
        result = self.tick()
        self.assertEqual('succeeded', result['delivery']['state'])
        self.assertIn('return 42', (self.source/'app.py').read_text())
        self.assertEqual(protected, (self.source/'tests/test_app.py').read_bytes())
        self.assertNotIn('delivery', self.tick())
        self.assertEqual(1, self.provider.calls)
        self.assertEqual('succeeded', self.confirm(review).json()['state'])

    def test_source_conflict_after_review_neither_grants_nor_queues(self):
        self.completed(); review = self.review()
        (self.source/'app.py').write_text('owner edit')
        self.assertEqual(409, self.confirm(review).status_code)
        self.assertNotIn('source:fixture', json.loads(self.core._owned('owner', self.project)['resources']))
        self.assertEqual('owner edit', (self.source/'app.py').read_text())

    def test_policy_change_requires_new_review(self):
        self.completed(); review = self.review()
        self.core.set_policy('owner', self.project, 'ask', ['workspace:fixture'])
        self.assertEqual(409, self.confirm(review).status_code)

    def test_delegate_cannot_review_or_grant_source_writes(self):
        self.completed()
        self.assertEqual(403, self.route(method='GET', token='jarvis-token').status_code)
        self.assertEqual(403, self.route('preview', {'target': 'source:fixture'}, token='jarvis-token').status_code)
        self.assertEqual(403, self.route('preview', {'target': 'source:other'}).status_code)
        run=self.call('GET',f'/v1/coding-tasks/{self.identity}').json()['run_id']
        self.assertEqual(403,self.call('POST',f'/v1/coding-runs/{run}/delivery-preview',
                                      {'target':'source:fixture'},'owner-token').status_code)
        self.assertEqual(422,self.call('POST',f'/v1/coding-runs/{run}/delivery-preview',
                                      {'target':'source:fixture','require_source_grant':False},'owner-token').status_code)

    def test_ask_mode_requires_exact_action_approval(self):
        self.completed('ask'); response = self.confirm(self.review())
        self.assertEqual(201, response.status_code, response.text)
        receipt = response.json()
        self.assertEqual('waiting_approval', self.tick()['delivery']['state'])
        self.assertIn('return 41', (self.source/'app.py').read_text())
        approval = self.core.db.execute('SELECT id FROM approvals WHERE task=?', (receipt['id'],)).fetchone()[0]
        decision = self.call('POST', f'/v1/approvals/{approval}/decision', {'approve': True}, 'owner-token')
        self.assertEqual(200, decision.status_code, decision.text)
        self.assertEqual('succeeded', self.tick()['delivery']['state'])

    def test_source_change_after_admission_blocks_without_overwriting(self):
        self.completed(); self.confirm(self.review())
        (self.source/'app.py').write_text('owner edit')
        self.assertEqual('failed', self.tick()['delivery']['state'])
        self.assertEqual('owner edit', (self.source/'app.py').read_text())
        self.assertNotIn('delivery', self.tick())

    def test_withdraw_before_admission_blocks_late_confirmation(self):
        self.completed(); review=self.review()
        response=self.route('withdraw', {'request_id':'source-intent'})
        self.assertEqual({'delivery':None}, response.json())
        self.assertEqual(409,self.confirm(review).status_code)
        self.assertNotIn('source:fixture',json.loads(self.core._owned('owner',self.project)['resources']))

    def test_withdraw_after_admission_recovers_without_cancel_or_second_task(self):
        self.completed(); review=self.review(); receipt=self.confirm(review).json()
        response=self.route('withdraw', {'request_id':'source-intent'})
        self.assertEqual(receipt,response.json()['delivery'])
        self.assertEqual(receipt,self.route('request',{'request_id':'source-intent'}).json()['delivery'])
        self.assertEqual('succeeded',self.tick()['delivery']['state'])

    def test_duplicate_new_intent_is_rejected_while_delivery_is_pending(self):
        self.completed(); self.confirm(self.review())
        review=self.review()
        self.assertEqual(409,self.confirm(review,'another-intent').status_code)

    def test_changed_test_input_cannot_be_delivered_or_granted(self):
        self.completed()
        self.workspace.root.joinpath('tests/test_app.py').write_text('changed protected test')
        self.assertEqual(409,self.route('preview',{'target':'source:fixture'}).status_code)
        self.assertNotIn('source:fixture',json.loads(self.core._owned('owner',self.project)['resources']))

    def test_uncertain_started_delivery_is_not_replayed(self):
        self.completed(); receipt=self.confirm(self.review()).json()
        claim=self.core.start('owner',receipt['id'])
        self.core.begin_execution('owner',receipt['id'],claim['lease_token'])
        self.core.db.execute('UPDATE tasks SET lease_until=0 WHERE id=?',(receipt['id'],))
        result=self.tick()
        self.assertNotIn('delivery',result)
        self.assertEqual('interrupted',self.core.task('owner',receipt['id'])['state'])
        self.assertIn('return 41',(self.source/'app.py').read_text())

    def test_active_project_build_prevents_source_promotion_from_racing_it(self):
        task=self.completed(); self.confirm(self.review())
        self.core.db.execute("UPDATE build_jobs SET state='running',lease_until=?,lease_token='active-build' WHERE id=?",
                             (__import__('time').time()+600,task['task_id']))
        self.assertNotIn('delivery',self.tick())
        self.assertIn('return 41',(self.source/'app.py').read_text())

    def test_active_reviewed_delivery_prevents_a_second_worker_starting_a_build(self):
        self.completed(); receipt=self.confirm(self.review()).json()
        self.core.start('owner',receipt['id'])
        job=self.jobs.create(self.core,'owner',self.project,goal='Keep the next edit isolated',
                             conversation=self.session,request_id='next-build',auto_accept=False,**self.template)
        result=self.jobs.tick(self.core,'owner',self.project)
        self.assertIsNone(result['build_job'])
        self.assertEqual('queued',self.jobs.get(self.core,'owner',job['id'])['state'])
        self.assertEqual(1,self.provider.calls)
        self.assertIn('return 41',(self.source/'app.py').read_text())
