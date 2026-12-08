"""Real existing-engine integration; temporary workspaces and deterministic provider only."""
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

PRODUCT = Path(__file__).resolve().parents[1]
ENGINE = PRODUCT.parent / 'skyra-jarvis'
for location in (ENGINE / 'services/core/src', ENGINE / 'workers/coding/src',
                 ENGINE / 'workers/coding/tests', ENGINE / 'packages/agent-runtime/src',
                 PRODUCT / 'services/coding/src'):
    sys.path.insert(0, str(location))
import test_workflow
import test_build_jobs
from jarvis_core import Core, Conflict
from jarvis_core.api import create_app, Credential
from jarvis_core.build_jobs import BuildJobs, checksum
from jarvis_core.dispatch import supervisor, DispatchStopped
from jarvis_runtime import RepairRuntime, Skill
from fastapi.testclient import TestClient


def secret(value): return value.ljust(40, '_')


def local_client(app):
    return TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 50000))


@unittest.skipUnless(os.name == 'nt', 'Real native engine fixture requires Windows')
class DelegationTests(unittest.TestCase):
    def setUp(self):
        test_workflow.WorkflowTests.setUp(self)
        self.provider = test_build_jobs.Provider()
        self.runtime = RepairRuntime(self.worker, {'fixture': self.provider})
        self.jobs = BuildJobs(self.runtime)
        self.session = self.core.create_conversation('owner', self.project)
        self.other_project = self.core.create_project('owner', 'Other project')
        self.other_session = self.core.create_conversation('owner', self.other_project)
        self.credentials = [self.credential('owner-token', 'controller'),
                            self.credential('jarvis-token', 'coding_agent'),
                            self.credential('other-token', 'coding_agent'),
                            self.credential('worker-token', 'worker'),
                            self.credential('legacy-agent-token', 'agent')]
        self.client = local_client(self.app())
        self.template = dict(resource='workspace:fixture', profile='unit', provider='fixture',
            files=['app.py', 'tests/test_app.py'], skills=[], max_calls=1, max_cycles=1,
            max_steps=30, duration_seconds=3600, allow_model_calls=True)

    def credential(self, token, role):
        return Credential(hashlib.sha256(secret(token).encode()).hexdigest(), 'owner', role,
                          frozenset([self.project]) if role != 'controller' else frozenset())

    def app(self, enabled=True):
        return create_app(self.database, self.credentials, self.worker, self.runtime, unattended_enabled=enabled)

    def tearDown(self):
        self.client.close()
        test_workflow.WorkflowTests.tearDown(self)

    def call(self, method, path, body=None, token='jarvis-token'):
        return self.client.request(method, path, json=body, headers={'Authorization': 'Bearer ' + secret(token)})

    def approve(self, token='jarvis-token', **changes):
        body = dict(delegate_token_sha256=hashlib.sha256(secret(token).encode()).hexdigest(), template=self.template,
            total_calls=2, expires=int(time.time()) + 7200,
            expected_policy_version=self.core._owned('owner', self.project)['version'], request_id='approve')
        body.update(changes)
        response = self.call('POST', f'/v1/projects/{self.project}/coding-connections', body, 'owner-token')
        self.assertEqual(201, response.status_code, response.text)
        return response.json()

    def submit(self, connection, request='intent-1', token='jarvis-token', **changes):
        body = dict(goal='Make answer return 42', session_id=self.session, request_id=request)
        body.update(changes)
        return self.call('POST', f"/v1/coding-connections/{connection['id']}/tasks", body, token)

    def drive(self, identity, state):
        start = time.time()
        for number in range(25):
            self.core.clock = lambda n=number: start + n * 6
            self.jobs.tick(self.core, 'owner', self.project)
            job = self.jobs.get(self.core, 'owner', identity)
            if job['state'] == state: return job
            if job['state'] in {'failed', 'blocked', 'budget_limited'}: self.fail(str(job))
        self.fail('Expected engine checkpoint was not reached')

    def test_scoped_task_reports_runner_contact_without_starting_or_replaying_work(self):
        connection = self.approve()
        task = self.submit(connection).json()
        self.assertNotIn('diagnostics', task)
        diagnostics = self.call('GET', f"/v1/coding-tasks/{task['task_id']}").json()['diagnostics']
        self.assertEqual('never_seen', diagnostics['runner_state'])
        self.assertIsNone(diagnostics['runner_age_seconds'])
        self.assertEqual(0, self.provider.calls)
        from jarvis_core.runner_contact import begin, finish
        self.core.clock = lambda: time.time() - 400
        attempt = begin(self.core, 'owner', self.project)
        finish(self.core, self.project, attempt, 'responded')
        observed = self.call('GET', f"/v1/coding-tasks/{task['task_id']}").json()
        self.assertEqual('stale', observed['diagnostics']['runner_state'])
        self.assertGreater(observed['diagnostics']['runner_age_seconds'], 390)
        self.assertEqual({'observed_at', 'last_progress_at', 'next_due', 'runner_state', 'runner_age_seconds'},
                         set(observed['diagnostics']))
        self.assertEqual(0, self.provider.calls)

    def test_restart_after_saved_proposal_resumes_without_another_model_call(self):
        connection = self.approve(template={**self.template, 'auto_accept': True})
        task = self.submit(connection).json()
        start = time.time()
        for number in range(20):
            self.core.clock = lambda n=number: start + n * 6
            self.jobs.tick(self.core, 'owner', self.project)
            job = self.jobs.get(self.core, 'owner', task['task_id'])
            if job['phase'] == 'review': break
        self.assertEqual('review', job['phase'])
        self.assertEqual(1, self.provider.calls)
        proposal = job['proposal']
        protected = self.workspace.read('tests/test_app.py')['sha256']
        self.core.close()
        self.core = Core(self.database, clock=lambda: start + 180)
        self.jobs = BuildJobs(self.runtime)
        for number in range(25):
            self.core.clock = lambda n=number: start + 180 + n * 6
            self.jobs.tick(self.core, 'owner', self.project)
            job = self.jobs.get(self.core, 'owner', task['task_id'])
            if job['state'] == 'completed': break
        self.assertEqual('completed', job['state'], job)
        self.assertEqual(proposal, job['proposal'])
        self.assertEqual(1, self.provider.calls)
        self.assertEqual(protected, self.workspace.read('tests/test_app.py')['sha256'])
        self.assertIn('return 41', (self.source / 'app.py').read_text())

    def test_background_task_executes_real_fail_review_repair_pass_without_desktop(self):
        connection = self.approve()
        response = self.submit(connection)
        self.assertEqual(201, response.status_code, response.text)
        task = response.json()
        self.assertEqual(('jarvis', 'queued', 0), (task['origin'], task['state'], self.provider.calls))
        job = self.drive(task['task_id'], 'waiting_review')
        self.assertEqual(1, self.provider.calls)
        proposal = self.runtime.get(self.core, 'owner', job['proposal'])
        review = {'context_sha256': proposal['context_sha256'], 'response_sha256': checksum(proposal['response'])}
        denied = self.call('POST', f"/v1/build-jobs/{job['id']}/accept-proposal", review)
        self.assertEqual(403, denied.status_code)
        accepted = self.call('POST', f"/v1/build-jobs/{job['id']}/accept-proposal", review, 'owner-token')
        self.assertEqual(200, accepted.status_code, accepted.text)
        completed = self.drive(job['id'], 'completed')
        status = self.call('GET', f"/v1/coding-tasks/{job['id']}").json()
        self.assertEqual('completed', status['state'])
        self.assertEqual(self.session, status['session_id'])
        self.assertIsNotNone(completed['run'])
        self.assertIn('return 42', self.workspace.read('app.py')['content'])
        self.assertIn('return 41', (self.source / 'app.py').read_text())
        history = self.call('GET', f'/v1/conversations/{self.session}/coding-history', token='owner-token').json()
        self.assertEqual(job['id'], history['jobs'][0]['id'])

    def test_jarvis_auto_route_completes_one_verified_job_after_quota_failure(self):
        from types import SimpleNamespace
        from skyra_coding_service.provider_routing import ProjectAutoProvider, ProviderCandidate

        primary_contexts = []

        def quota(system, context, schema):
            primary_contexts.append(context)
            error = RuntimeError('Synthetic quota failure')
            error.status_code = 429
            raise error

        def candidate(provider, account, complete):
            binding = SimpleNamespace(
                provider=provider, model='synthetic', binding_id=account,
                binding_sha256=account, timeout=30, max_output_tokens=4096,
                check_scope=lambda actor, project: None, complete=complete,
            )
            return ProviderCandidate(binding, account)

        route = ProjectAutoProvider('owner', self.project, [
            candidate('primary', 'first', quota),
            candidate('backup', 'second', self.provider.complete),
        ])
        alias = 'catalogue_auto_' + route.binding_sha256
        self.runtime.providers[alias] = route
        connection = self.approve(template={**self.template, 'provider': 'auto'})
        self.assertEqual(connection['template']['provider'], alias)
        command_path = f'/v1/conversations/{self.session}/coding-commands'
        command = {'connection_id': connection['id'], 'goal': 'Make answer return 42',
                   'request_id': 'auto-goal'}
        response = self.call('POST', command_path, command)
        self.assertEqual(response.status_code, 201, response.text)
        task = response.json()['task']
        self.assertEqual(task['origin'], 'jarvis')
        job = self.drive(task['task_id'], 'waiting_review')
        proposal = self.runtime.get(self.core, 'owner', job['proposal'])
        review = {'context_sha256': proposal['context_sha256'], 'response_sha256': checksum(proposal['response'])}
        accepted = self.call('POST', f"/v1/build-jobs/{job['id']}/accept-proposal", review, 'owner-token')
        self.assertEqual(accepted.status_code, 200, accepted.text)
        completed = self.drive(job['id'], 'completed')
        self.assertIsNotNone(completed['run'])
        self.assertEqual(len(primary_contexts), 1)
        self.assertEqual(self.provider.calls, 1)
        self.assertEqual(self.call('POST', command_path, command).json()['task']['task_id'], task['task_id'])
        self.assertIn('return 42', self.workspace.read('app.py')['content'])
        self.assertIn('return 41', (self.source / 'app.py').read_text())

    def test_auto_candidate_uses_next_window_from_same_connection(self):
        from jarvis_runtime.responses import ProviderResponseValidationError

        complete = self.provider.complete
        attempts = []
        def generate(system, context, schema):
            attempts.append(json.loads(context))
            if len(attempts) == 1:
                raise ProviderResponseValidationError('Candidate TypeScript syntax check failed')
            return complete(system, context, schema)

        self.provider.complete = generate
        alias = 'catalogue_auto_fixture'
        self.runtime.providers[alias] = self.provider
        connection = self.approve(template={**self.template, 'provider': alias})
        task = self.submit(connection).json()
        job = self.drive(task['task_id'], 'waiting_review')
        self.assertEqual(task['task_id'], job['id'])
        self.assertEqual(2, job['calls'])
        self.assertEqual(job['cycles'][0]['baseline_task'], job['cycles'][1]['baseline_task'])
        self.assertEqual('candidate_typescript_syntax',
                         attempts[-1]['diagnostics']['generation_retry']['validation_failure'])
        row = self.core.db.execute('SELECT reserved_calls FROM coding_connections WHERE id=?',
                                   (connection['id'],)).fetchone()
        self.assertEqual(2, row['reserved_calls'])
        self.assertEqual([], self.workspace.diff()['changes'])

    def test_auto_failed_retest_continues_in_next_window(self):
        self.provider.answers = (43, 42)
        alias = 'catalogue_auto_fixture'
        self.runtime.providers[alias] = self.provider
        connection = self.approve(template={**self.template, 'provider': alias, 'auto_accept': True})
        response = self.submit(connection)
        self.assertEqual(201, response.status_code, response.text)
        identity = response.json()['task_id']
        job = self.drive(identity, 'completed')
        self.assertEqual(2, job['calls'])
        self.assertEqual('failed_retest', job['cycles'][0]['state'])
        self.assertEqual('completed', job['cycles'][1]['state'])
        self.assertIn('return 42', self.workspace.read('app.py')['content'])
        self.assertIn('return 41', (self.source / 'app.py').read_text())

    def test_auto_output_checkpoint_is_visible_in_delegated_task(self):
        from jarvis_runtime.responses import IncompleteResponse

        def generate(*args):
            raise IncompleteResponse(output_limited=True)

        self.provider.complete = generate
        alias = 'catalogue_auto_fixture'
        self.runtime.providers[alias] = self.provider
        connection = self.approve(template={**self.template, 'provider': alias}, total_calls=1)
        task = self.submit(connection).json()
        self.drive(task['task_id'], 'budget_limited')
        status = self.call('GET', '/v1/coding-tasks/' + task['task_id']).json()
        self.assertEqual('candidate_output_checkpoint', status['checkpoint_reason'])
        self.assertEqual('budget_limited', status['state'])
        self.assertEqual([], self.workspace.diff()['changes'])

    def test_auto_truncated_candidate_continues_in_next_window(self):
        from jarvis_runtime.responses import IncompleteResponse

        complete = self.provider.complete
        attempts = []

        def generate(system, context, schema):
            attempts.append(json.loads(context))
            if len(attempts) == 1:
                raise IncompleteResponse(output_limited=True)
            return complete(system, context, schema)

        self.provider.complete = generate
        alias = 'catalogue_auto_fixture'
        self.runtime.providers[alias] = self.provider
        connection = self.approve(template={**self.template, 'provider': alias})
        response = self.submit(connection)
        self.assertEqual(201, response.status_code, response.text)
        task_id = response.json()['task_id']
        job = self.drive(task_id, 'waiting_review')
        self.assertEqual(task_id, job['id'])
        self.assertEqual(2, len(attempts))
        self.assertEqual(job['cycles'][0]['baseline_task'], job['cycles'][1]['baseline_task'])
        retry = attempts[-1]['diagnostics']['generation_retry']
        self.assertEqual('provider_output_limit', retry['failure'])
        self.assertIn('small disjoint edits', retry['correction_guidance'])
        row = self.core.db.execute('SELECT reserved_calls FROM coding_connections WHERE id=?',
                                   (connection['id'],)).fetchone()
        self.assertEqual(2, row['reserved_calls'])
        self.assertEqual([], self.workspace.diff()['changes'])

    def test_revoke_after_completed_work_succeeds_and_preserves_history_and_reservations(self):
        self.template['auto_accept'] = True
        connection = self.approve()
        task = self.submit(connection).json()
        completed = self.drive(task['task_id'], 'completed')
        for _ in range(2):
            response = self.call('POST', f"/v1/coding-connections/{connection['id']}/revoke", token='owner-token')
            self.assertEqual(200, response.status_code, response.text)
            self.assertEqual('revoked', response.json()['state'])
            self.assertEqual(1, response.json()['reserved_calls'])
        self.assertEqual('completed', self.jobs.get(self.core, 'owner', task['task_id'])['state'])
        self.assertEqual(completed['run'], self.jobs.get(self.core, 'owner', task['task_id'])['run'])
        self.assertEqual(1, self.provider.calls)

    def test_direct_client_uses_same_port_and_cannot_spoof_origin(self):
        connection = self.approve(token='owner-token')
        task = self.submit(connection, token='owner-token')
        self.assertEqual(201, task.status_code, task.text)
        self.assertEqual('desktop', task.json()['origin'])
        self.assertTrue(connection['credential_matches'])
        self.assertEqual(422, self.submit(connection, token='owner-token', origin='jarvis').status_code)

    def test_feature_mode_is_owner_selected_and_cannot_be_overridden_by_delegate(self):
        self.template['mode'] = 'feature'
        connection = self.approve()
        result = self.submit(connection)
        self.assertEqual(201, result.status_code, result.text)
        job = self.jobs.get(self.core, 'owner', result.json()['task_id'])
        self.assertEqual('feature', job['config']['mode'])
        self.assertEqual(422, self.submit(connection, mode='repair').status_code)

    def test_owner_enabled_full_policy_completes_without_any_desktop_review(self):
        self.template['auto_accept'] = True
        connection = self.approve()
        task = self.submit(connection).json()
        result = self.drive(task['task_id'], 'completed')
        self.assertEqual('completed', result['state'])
        self.assertEqual(1, self.provider.calls)
        self.assertIn('return 42', self.workspace.read('app.py')['content'])
        self.assertIn('return 41', (self.source / 'app.py').read_text())

    def test_ask_policy_preserves_approvals_and_rejects_automatic_acceptance(self):
        self.core.set_policy('owner', self.project, 'ask', ['workspace:fixture'])
        body = dict(delegate_token_sha256=self.credentials[1].token_sha256,
            template={**self.template, 'auto_accept': True}, total_calls=2, expires=int(time.time())+3600,
            expected_policy_version=self.core._owned('owner', self.project)['version'], request_id='ask-grant')
        self.assertEqual(403, self.call('POST', f'/v1/projects/{self.project}/coding-connections', body, 'owner-token').status_code)
        connection = self.approve()
        task = self.submit(connection).json()
        job = self.drive(task['task_id'], 'waiting_approval')
        approval = self.core.db.execute("SELECT id FROM approvals WHERE task=? AND state='pending'", (job['baseline_task'],)).fetchone()['id']
        self.assertEqual(403, self.call('POST', f'/v1/approvals/{approval}/decision', {'approve': True}).status_code)
        self.assertEqual(0, self.provider.calls)

    def test_idempotency_survives_restart_without_spending_another_reservation(self):
        connection = self.approve()
        first = self.submit(connection).json()
        self.client.close(); self.client = local_client(self.app())
        again = self.submit(connection)
        self.assertEqual(first['task_id'], again.json()['task_id'])
        stored = self.call('GET', f'/v1/projects/{self.project}/coding-connections').json()['connections'][0]
        self.assertEqual(1, stored['reserved_calls'])
        self.assertEqual(1, self.core.db.execute('SELECT count(*) FROM coding_delegated_tasks').fetchone()[0])
        self.assertEqual(409, self.submit(connection, goal='Different task').status_code)
        found = self.call('POST', f"/v1/coding-connections/{connection['id']}/task-request", {'request_id': 'intent-1'})
        self.assertEqual(first['task_id'], found.json()['task']['task_id'])

    def test_duplicate_race_is_one_durable_job_and_one_reservation(self):
        connection = self.approve()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.submit(connection), range(2)))
        self.assertEqual([201, 201], [r.status_code for r in results])
        self.assertEqual(results[0].json()['task_id'], results[1].json()['task_id'])
        self.assertEqual(1, self.core.db.execute('SELECT reserved_calls FROM coding_connections').fetchone()[0])

    def test_budget_and_failed_admission_do_not_leave_orphan_reservations(self):
        connection = self.approve(total_calls=1)
        self.assertEqual(403, self.submit(connection, session_id=self.other_session).status_code)
        self.assertEqual(0, self.core.db.execute('SELECT reserved_calls FROM coding_connections').fetchone()[0])
        task = self.submit(connection).json()
        self.assertEqual(409, self.submit(connection, request='different').status_code)
        self.assertEqual(200, self.call('POST', f"/v1/coding-tasks/{task['task_id']}/cancel").status_code)
        self.assertEqual(409, self.submit(connection, request='after-cancel').status_code)
        self.assertEqual(1, self.core.db.execute('SELECT reserved_calls FROM coding_connections').fetchone()[0])

    def test_workspace_conflict_rolls_back_reservation_and_allows_retry_after_cancel(self):
        connection = self.approve()
        first = self.submit(connection).json()
        self.assertEqual(409, self.submit(connection, request='next').status_code)
        self.assertEqual(1, self.core.db.execute('SELECT reserved_calls FROM coding_connections').fetchone()[0])
        self.call('POST', f"/v1/coding-tasks/{first['task_id']}/cancel")
        self.assertEqual(201, self.submit(connection, request='next').status_code)
        self.assertEqual(2, self.core.db.execute('SELECT reserved_calls FROM coding_connections').fetchone()[0])

    def test_agent_cannot_approve_connections_read_other_tokens_or_override_tools(self):
        connection = self.approve()
        self.assertEqual(403, self.submit(connection, token='other-token').status_code)
        self.assertEqual([], self.call('GET', f'/v1/projects/{self.project}/coding-connections', token='other-token').json()['connections'])
        for fields in ({'provider': 'other'}, {'auto_accept': True}, {'max_calls': 8}, {'files': ['private']}):
            self.assertEqual(422, self.submit(connection, **fields).status_code)
        body = dict(delegate_token_sha256=self.credentials[1].token_sha256, template=self.template, total_calls=2, expires=int(time.time())+3600, expected_policy_version=2, request_id='denied')
        self.assertEqual(403, self.call('POST', f'/v1/projects/{self.project}/coding-connections', body).status_code)
        self.assertEqual(403, self.call('GET', '/v1/coding-service', token='worker-token').status_code)
        self.assertEqual(0, self.provider.calls)

    def test_dedicated_coding_role_cannot_bypass_connection_through_general_task_apis(self):
        task = {'action': 'execute', 'resource': 'workspace:fixture', 'payload': {'operation':'test','profile':'unit'}, 'request_id':'bypass'}
        self.assertEqual(403, self.call('POST', f'/v1/projects/{self.project}/tasks', task).status_code)
        self.assertEqual(403, self.call('GET', '/v1/projects').status_code)
        self.assertEqual(403, self.call('GET', f'/v1/projects/{self.project}/build-jobs').status_code)
        model_request = {'provider':'fixture','mode':'chat','content':'Bypass budget','request_id':'bypass-model'}
        self.assertEqual(403, self.call('POST', f'/v1/conversations/{self.session}/model-turns', model_request).status_code)
        self.assertEqual(403, self.call('GET', '/v1/coding-service', token='legacy-agent-token').status_code)
        body = dict(delegate_token_sha256=self.credentials[4].token_sha256, template=self.template, total_calls=2,
            expires=int(time.time())+3600, expected_policy_version=2, request_id='broad-role-denied')
        self.assertEqual(403, self.call('POST', f'/v1/projects/{self.project}/coding-connections', body, 'owner-token').status_code)
        self.assertEqual(0, self.core.db.execute('SELECT count(*) FROM tasks').fetchone()[0])

    def test_revoke_cancels_queued_work_and_remains_inspectable(self):
        connection = self.approve()
        task = self.submit(connection).json()
        result = self.call('POST', f"/v1/coding-connections/{connection['id']}/revoke", token='owner-token')
        self.assertEqual('revoked', result.json()['state'])
        self.assertEqual('cancelled', self.call('GET', f"/v1/coding-tasks/{task['task_id']}").json()['state'])
        self.assertEqual(403, self.submit(connection, request='new').status_code)
        self.assertEqual(task['task_id'], self.submit(connection).json()['task_id'])
        self.jobs.tick(self.core, 'owner', self.project)
        self.assertEqual(0, self.provider.calls)

    def test_policy_and_provider_drift_block_new_submissions(self):
        connection = self.approve()
        self.provider.model = 'changed-model'
        self.assertEqual(409, self.submit(connection).status_code)
        self.assertEqual(0, self.core.db.execute('SELECT reserved_calls FROM coding_connections').fetchone()[0])
        self.provider.model = 'fixture-repair'
        task = self.submit(connection).json()
        self.core.set_policy('owner', self.project, 'ask', ['workspace:fixture'])
        result = self.jobs.tick(self.core, 'owner', self.project)['build_job']
        self.assertEqual('blocked', result['state'])
        self.assertEqual('coding_connection_policy_changed', result['summary']['reason'])
        self.assertEqual(403, self.submit(connection, request='new').status_code)
        self.assertEqual(0, self.provider.calls)

    def test_expiry_limits_job_deadline_and_blocks_dispatch(self):
        expiry = int(time.time()) + 120
        connection = self.approve(expires=expiry)
        task = self.submit(connection).json()
        self.assertLessEqual(task['deadline'], expiry)
        self.core.clock = lambda: expiry + 1
        result = self.jobs.tick(self.core, 'owner', self.project)['build_job']
        self.assertEqual('budget_limited', result['state'])
        self.assertEqual(0, self.provider.calls)

    def test_inflight_supervisor_observes_revocation(self):
        connection = self.approve()
        task = self.submit(connection).json()
        now = self.core.clock()
        self.core.db.execute("UPDATE build_jobs SET state='running',lease_token='test-lease',lease_until=? WHERE id=?", (now + 100, task['task_id']))
        poll = supervisor(self.core, 'owner', 'build_jobs', task['task_id'], 'test-lease')
        poll()
        self.call('POST', f"/v1/coding-connections/{connection['id']}/revoke", token='owner-token')
        with self.assertRaises(DispatchStopped): poll()

    def test_read_only_policy_and_disabled_host_fail_closed(self):
        self.client.close(); self.client = local_client(self.app(enabled=False))
        self.assertFalse(self.call('GET', '/v1/coding-service').json()['submission_enabled'])
        self.assertEqual(503, self.call('POST', '/v1/coding-connections/missing/tasks', {'goal':'goal','session_id':self.session,'request_id':'request'}).status_code)
        self.client.close(); self.client = local_client(self.app())
        self.core.set_policy('owner', self.project, 'read_only', ['workspace:fixture'])
        body = dict(delegate_token_sha256=self.credentials[1].token_sha256, template=self.template, total_calls=2,
            expires=int(time.time())+3600, expected_policy_version=self.core._owned('owner', self.project)['version'], request_id='denied')
        self.assertEqual(403, self.call('POST', f'/v1/projects/{self.project}/coding-connections', body, 'owner-token').status_code)

    def test_nested_transactions_keep_existing_host_state_and_roll_back_atomic_admission(self):
        with self.core.transaction():
            try:
                with self.core.transaction():
                    self.core.db.execute("INSERT INTO conversations VALUES('rolled-back',?)", (self.project,))
                    raise ValueError('rollback inner')
            except ValueError: pass
            self.core.db.execute("INSERT INTO conversations VALUES('kept',?)", (self.project,))
        self.assertIsNone(self.core.db.execute("SELECT 1 FROM conversations WHERE id='rolled-back'").fetchone())
        self.assertIsNotNone(self.core.db.execute("SELECT 1 FROM conversations WHERE id='kept'").fetchone())
        with self.assertRaises(ValueError):
            with self.core.transaction():
                self.core.create_conversation('owner', self.project)
                raise ValueError('rollback outer')
        self.assertEqual(2, self.core.db.execute('SELECT count(*) FROM conversations WHERE project=?', (self.project,)).fetchone()[0])

    def test_selected_skills_are_pinned_and_changed_guidance_requires_new_approval(self):
        skill = Skill('review', '1', 'Preserve protected tests.')
        self.runtime.skills = {'review': skill}
        self.template.update(skills=['review'], expected_skills={'review': skill.record()['sha256']})
        connection = self.approve()
        self.runtime.skills['review'] = Skill('review', '2', 'Updated reviewed guidance.')
        self.assertEqual(409, self.submit(connection).status_code)
        self.assertEqual(0, self.core.db.execute('SELECT reserved_calls FROM coding_connections').fetchone()[0])
        self.assertEqual(0, self.provider.calls)

    def test_protected_test_configuration_and_delegate_role_are_reviewed_before_grant(self):
        body = dict(delegate_token_sha256=self.credentials[1].token_sha256,
            template={**self.template, 'files': ['app.py']}, total_calls=2,
            expires=int(time.time())+3600, expected_policy_version=2, request_id='invalid')
        path = f'/v1/projects/{self.project}/coding-connections'
        self.assertEqual(422, self.call('POST', path, body, 'owner-token').status_code)
        body.update(template=self.template, delegate_token_sha256=self.credentials[3].token_sha256)
        self.assertEqual(403, self.call('POST', path, body, 'owner-token').status_code)
        self.assertEqual(0, self.core.db.execute('SELECT count(*) FROM coding_connections').fetchone()[0])

    def test_admission_failure_after_job_creation_rolls_back_job_links_events_and_budget(self):
        from unittest.mock import patch
        from skyra_coding_service.delegation import DelegationService
        connection = self.approve()
        event_count = self.core.db.execute('SELECT count(*) FROM events').fetchone()[0]
        original = self.core._event
        def fail_after_link(project, kind, subject):
            if kind == 'coding_task.submitted': raise ValueError('Controlled transaction failure')
            return original(project, kind, subject)
        service = DelegationService(self.jobs)
        with patch.object(self.core, '_event', side_effect=fail_after_link):
            with self.assertRaises(ValueError):
                service.submit(self.core, self.credentials[1], connection['id'], 'Goal', self.session, 'atomic')
        self.assertEqual(0, self.core.db.execute('SELECT count(*) FROM build_jobs').fetchone()[0])
        self.assertEqual(0, self.core.db.execute('SELECT count(*) FROM coding_job_links').fetchone()[0])
        self.assertEqual(0, self.core.db.execute('SELECT reserved_calls FROM coding_connections').fetchone()[0])
        self.assertEqual(event_count, self.core.db.execute('SELECT count(*) FROM events').fetchone()[0])

    def test_schema_15_migration_preserves_conversations_and_existing_messages(self):
        message = self.core.append_message('owner', self.session, 'user', 'Keep session history', 'old-message')
        self.core.db.execute('DROP TABLE coding_delegated_tasks')
        self.core.db.execute('DROP TABLE coding_connections')
        self.core.db.execute('DROP TABLE IF EXISTS coding_source_activations')
        self.core.db.execute('DROP TABLE IF EXISTS coding_source_preparations')
        self.core.db.execute('DROP TABLE coding_workspace_requests')
        self.core.db.execute('DROP TABLE coding_workspaces')
        self.core.db.execute('DROP TABLE IF EXISTS coding_chat_requests')
        self.core.db.execute('DROP TABLE IF EXISTS coding_chat_metadata')
        self.core.db.execute('DROP INDEX IF EXISTS messages_conversation_page')
        self.core.db.execute('DROP TABLE IF EXISTS chat_attachments')
        self.core.db.execute('PRAGMA user_version=15')
        self.core.close(); self.core = Core(self.database)
        self.assertEqual(21, self.core.db.execute('PRAGMA user_version').fetchone()[0])
        self.assertEqual(message, self.core.messages('owner', self.session)[0]['id'])
        self.assertEqual(0, self.core.db.execute('SELECT count(*) FROM coding_connections').fetchone()[0])

    def test_optional_service_package_absence_is_reported_without_enabling_submission(self):
        import builtins
        from unittest.mock import patch
        original = builtins.__import__
        def without_service(name, *args, **kwargs):
            if name == 'skyra_coding_service.delegation':
                raise ModuleNotFoundError('Controlled missing package', name='skyra_coding_service')
            return original(name, *args, **kwargs)
        with patch('builtins.__import__', side_effect=without_service): app = self.app()
        with local_client(app) as client:
            headers = {'Authorization': 'Bearer ' + secret('jarvis-token')}
            result = client.get('/v1/coding-service', headers=headers)
            self.assertFalse(result.json()['available'])
            body = {'goal':'goal','session_id':self.session,'request_id':'request'}
            self.assertEqual(503, client.post('/v1/coding-connections/missing/tasks', json=body, headers=headers).status_code)
            self.assertFalse(result.json()['conversation_commands'])
            self.assertEqual(503, client.post(f'/v1/conversations/{self.session}/coding-commands',
                json=dict(connection_id='missing', goal='goal', request_id='request'), headers=headers).status_code)
            for operation in ('observe', 'cancel'):
                self.assertEqual(503, client.post(f'/v1/conversations/{self.session}/coding-tasks/missing/{operation}', headers=headers).status_code)
