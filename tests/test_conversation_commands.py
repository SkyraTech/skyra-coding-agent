"""Real service/engine integration for explicit conversation commands; no paid calls."""
import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import test_delegation as fixture
from jarvis_core import Core


@unittest.skipUnless(os.name == 'nt', 'Real native fixture requires Windows')
class ConversationCommandTests(unittest.TestCase):
    setUp = fixture.DelegationTests.setUp
    tearDown = fixture.DelegationTests.tearDown
    credential = fixture.DelegationTests.credential
    app = fixture.DelegationTests.app
    call = fixture.DelegationTests.call
    approve = fixture.DelegationTests.approve
    drive = fixture.DelegationTests.drive

    def command(self, connection, goal='Make answer return 42', request_id='command-1', **changes):
        body = dict(connection_id=connection['id'], goal=goal, request_id=request_id)
        token = changes.pop('token', 'jarvis-token')
        conversation = changes.pop('conversation', self.session)
        body.update(changes)
        return self.call('POST', f'/v1/conversations/{conversation}/coding-commands', body, token)

    def observe(self, task, operation='observe', session=None, token='jarvis-token'):
        return self.call('POST', f'/v1/conversations/{session or self.session}/coding-tasks/{task}/{operation}', token=token)

    def history(self):
        return self.core.messages('owner', self.session)

    def withdraw(self, connection, request_id='command-1', **changes):
        return self.call('POST', f'/v1/conversations/{changes.pop("session", self.session)}/coding-command-withdraw',
            dict(connection_id=connection['id'], request_id=request_id), changes.pop('token', 'jarvis-token'))

    def test_withdraw_unadmitted_intent_blocks_delayed_submit_without_spending_budget(self):
        connection = self.approve()
        first = self.withdraw(connection)
        self.assertEqual(200, first.status_code, first.text)
        self.assertTrue(first.json()['withdrawn'])
        self.assertEqual(first.json(), self.withdraw(connection).json())
        self.assertEqual(409, self.command(connection).status_code)
        self.assertEqual(1, len(self.history()))
        self.assertEqual(0, self.core.db.execute('SELECT reserved_calls FROM coding_connections').fetchone()[0])
        self.assertEqual(0, self.core.db.execute('SELECT count(*) FROM build_jobs').fetchone()[0])

    def test_withdraw_admitted_intent_recovers_existing_job_without_cancelling_or_refunding(self):
        connection = self.approve()
        submitted = self.command(connection).json()
        result = self.withdraw(connection).json()
        self.assertFalse(result['withdrawn'])
        self.assertEqual(submitted, result['command'])
        self.assertEqual('queued', self.jobs.get(self.core, 'owner', submitted['task']['task_id'])['state'])
        self.assertEqual(2, len(self.history()))

    def test_withdraw_respects_exact_credential_and_conversation_scope(self):
        connection = self.approve()
        self.assertEqual(403, self.withdraw(connection, token='owner-token').status_code)
        self.assertEqual(403, self.withdraw(connection, token='other-token').status_code)
        self.assertEqual(403, self.withdraw(connection, session=self.other_session).status_code)
        self.assertEqual([], self.history())

    def test_submit_withdraw_race_cannot_admit_after_an_absent_intent_was_sealed(self):
        connection = self.approve()
        with ThreadPoolExecutor(max_workers=2) as pool:
            future = pool.submit(self.command, connection)
            result = self.withdraw(connection)
            submitted = future.result()
        self.assertEqual(200, result.status_code, result.text)
        if result.json()['withdrawn']:
            self.assertEqual(409, submitted.status_code)
            self.assertEqual(0, self.core.db.execute('SELECT count(*) FROM build_jobs').fetchone()[0])
        else:
            self.assertEqual(201, submitted.status_code)
            self.assertEqual(result.json()['command']['task']['task_id'], submitted.json()['task']['task_id'])
            self.assertEqual(1, self.core.db.execute('SELECT count(*) FROM build_jobs').fetchone()[0])

    def test_delegate_command_creates_atomic_task_and_truthful_tool_history(self):
        result = self.command(self.approve())
        self.assertEqual(201, result.status_code, result.text)
        receipt = result.json()
        self.assertEqual(self.session, receipt['conversation_id'])
        self.assertEqual('jarvis', receipt['task']['origin'])
        messages = self.history()
        self.assertEqual(['tool', 'tool'], [m['role'] for m in messages])
        self.assertEqual('Make answer return 42', json.loads(messages[0]['content'])['goal'])
        submitted = json.loads(messages[1]['content'])
        self.assertEqual(receipt['task']['task_id'], submitted['task_id'])
        self.assertIn('not completion', submitted['interpretation'])
        self.assertEqual(0, self.provider.calls)

    def test_owner_direct_command_preserves_user_role_and_no_delegate_impersonation(self):
        connection = self.approve(token='owner-token')
        result = self.command(connection, token='owner-token')
        self.assertEqual(201, result.status_code, result.text)
        self.assertEqual('desktop', result.json()['task']['origin'])
        self.assertEqual('user', self.history()[0]['role'])
        self.assertEqual(403, self.command(connection).status_code)

    def test_replay_after_restart_has_one_job_reservation_and_two_messages(self):
        connection = self.approve()
        first = self.command(connection).json()
        self.client.close(); self.client = fixture.local_client(self.app())
        self.assertEqual(first, self.command(connection).json())
        found = self.call('POST', f'/v1/conversations/{self.session}/coding-command-request',
                          dict(connection_id=connection['id'], request_id='command-1')).json()
        self.assertEqual(first, found['command'])
        self.assertEqual(2, len(self.history()))
        self.assertEqual(1, self.core.db.execute('SELECT reserved_calls FROM coding_connections').fetchone()[0])
        self.assertEqual(409, self.command(connection, goal='Different goal').status_code)

    def test_racing_dispatches_have_one_task_and_one_conversation_receipt(self):
        connection = self.approve()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.command(connection), range(2)))
        self.assertEqual([201, 201], [r.status_code for r in results])
        self.assertEqual(results[0].json(), results[1].json())
        self.assertEqual(2, len(self.history()))
        self.assertEqual(1, self.core.db.execute('SELECT count(*) FROM build_jobs').fetchone()[0])

    def test_ordinary_conversation_text_never_dispatches_coding(self):
        result = self.call('POST', f'/v1/conversations/{self.session}/messages',
            dict(role='user', content='Please build a website and run tests now', request_id='ordinary-chat'), 'owner-token')
        self.assertEqual(201, result.status_code)
        self.assertEqual(0, self.core.db.execute('SELECT count(*) FROM build_jobs').fetchone()[0])
        self.assertEqual(0, self.provider.calls)

    def test_failed_history_write_rolls_back_task_slots_and_events(self):
        connection = self.approve()
        events = self.core.db.execute('SELECT count(*) FROM events').fetchone()[0]
        with patch.object(Core, 'append_message', side_effect=RuntimeError('fixture storage failure')):
            with self.assertRaises(RuntimeError): self.command(connection)
        self.assertEqual(0, self.core.db.execute('SELECT count(*) FROM build_jobs').fetchone()[0])
        self.assertEqual(0, self.core.db.execute('SELECT reserved_calls FROM coding_connections').fetchone()[0])
        self.assertEqual(events, self.core.db.execute('SELECT count(*) FROM events').fetchone()[0])
        self.assertEqual([], self.history())

    def test_rebinding_same_conversation_intent_rolls_back_new_admission(self):
        first = self.command(self.approve()).json()
        self.observe(first['task']['task_id'], 'cancel')
        other = self.approve(request_id='second-connection')
        result = self.command(other)
        self.assertEqual(409, result.status_code, result.text)
        self.assertEqual(0, self.core.db.execute('SELECT reserved_calls FROM coding_connections WHERE id=?', (other['id'],)).fetchone()[0])
        self.assertEqual(1, self.core.db.execute('SELECT count(*) FROM build_jobs').fetchone()[0])

    def test_observations_deduplicate_and_cancel_records_actual_engine_result(self):
        task = self.command(self.approve()).json()['task']['task_id']
        first = self.observe(task).json()
        self.assertEqual(first, self.observe(task).json())
        self.assertEqual(3, len(self.history()))
        cancelled = self.observe(task, 'cancel').json()
        job = self.jobs.get(self.core, 'owner', task)
        self.assertEqual(job['state'], cancelled['task']['state'])
        self.assertEqual(job['control'], cancelled['task']['control'])
        self.assertEqual(4, len(self.history()))
        self.assertEqual(cancelled, self.observe(task, 'cancel').json())
        self.assertEqual(0, self.provider.calls)

    def test_wrong_session_and_credential_cannot_observe_or_cancel_or_write_history(self):
        task = self.command(self.approve()).json()['task']['task_id']
        for operation in ('observe', 'cancel'):
            self.assertEqual(403, self.observe(task, operation, self.other_session).status_code)
            self.assertEqual(403, self.observe(task, operation, token='other-token').status_code)
        self.assertEqual(2, len(self.history()))
        self.assertEqual('queued', self.jobs.get(self.core, 'owner', task)['state'])

    def test_inflight_cancellation_remains_pending_and_repeat_is_one_observation(self):
        task = self.command(self.approve()).json()['task']['task_id']
        self.core.db.execute("UPDATE build_jobs SET state='running' WHERE id=?", (task,))
        result = self.observe(task, 'cancel').json()
        self.assertEqual('running', result['task']['state'])
        self.assertEqual('cancel', result['task']['control'])
        self.assertEqual(result, self.observe(task, 'cancel').json())
        self.assertEqual(3, len(self.history()))

    def test_failed_cancellation_receipt_rolls_back_control(self):
        task = self.command(self.approve()).json()['task']['task_id']
        with patch.object(Core, 'append_message', side_effect=RuntimeError('fixture storage failure')):
            with self.assertRaises(RuntimeError): self.observe(task, 'cancel')
        self.assertEqual('queued', self.jobs.get(self.core, 'owner', task)['state'])
        self.assertEqual(2, len(self.history()))

    def test_command_rejects_extra_authority_legacy_roles_and_cross_project(self):
        connection = self.approve()
        self.assertEqual(422, self.command(connection, auto_accept=True).status_code)
        self.assertEqual(403, self.command(connection, token='legacy-agent-token').status_code)
        self.assertEqual(403, self.command(connection, token='worker-token').status_code)
        self.assertEqual(403, self.command(connection, conversation=self.other_session).status_code)
        self.assertEqual([], self.history())

    def test_explicit_command_can_complete_native_work_and_record_verified_state(self):
        self.template['auto_accept'] = True
        task = self.command(self.approve()).json()['task']['task_id']
        self.drive(task, 'completed')
        result = self.observe(task).json()
        self.assertEqual('completed', result['task']['state'])
        self.assertEqual(1, self.provider.calls)
        self.assertIn('return 42', self.workspace.read('app.py')['content'])
        self.assertIn('return 41', (self.source / 'app.py').read_text())
        self.assertEqual('completed', json.loads(self.history()[-1]['content'])['task']['state'])
        self.assertEqual('completed', self.observe(task, 'cancel').json()['task']['state'])
