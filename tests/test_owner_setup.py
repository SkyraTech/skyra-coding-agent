import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import test_delegation as fixtures


class OwnerSetupTests(unittest.TestCase):
    setUp = fixtures.DelegationTests.setUp
    tearDown = fixtures.DelegationTests.tearDown
    credential = fixtures.DelegationTests.credential
    app = fixtures.DelegationTests.app
    call = fixtures.DelegationTests.call

    def request(self, operation, body=None, token='owner-token', project=None, method='POST'):
        return self.call(method, f'/v1/projects/{project or self.project}/coding-setup' +
                         ('/' + operation if operation else ''), body, token)

    def body(self):
        return dict(template=self.template, total_calls=2, expires=int(time.time()) + 3600)

    def review(self, body=None):
        result = self.request('preview', body or self.body())
        self.assertEqual(200, result.status_code, result.text)
        return result.json()

    def test_thirty_two_file_review_and_confirmation_preserve_protection_without_starting_work(self):
        from skyra_coding import Workspace
        files = ['app.py', 'tests/test_app.py']
        for index in range(30):
            name = f'context_{index}.py'
            (self.source / name).write_text('value = 1\n', encoding='utf-8')
            files.append(name)
        wide = Workspace.snapshot(self.source, self.root / 'wide-snapshot', files)
        self.worker.workspaces[(self.project, 'workspace:fixture')] = wide
        body = self.body()
        body['template'] = {**self.template, 'files': files}
        review = self.review(body)
        self.assertEqual(32, len(review['plan']['selected_hashes']))
        self.assertIn('tests/test_app.py', review['plan']['test_profile']['protected_paths'])
        response = self.request('confirm', dict(**body, expected_sha256=review['sha256'], request_id='wide-context'))
        self.assertEqual(201, response.status_code, response.text)
        self.assertEqual(files, response.json()['template']['files'])
        self.assertEqual(0, self.provider.calls)
        self.assertEqual(0, self.core.db.execute('SELECT count(*) FROM build_jobs').fetchone()[0])
        oversized = {**body, 'template': {**body['template'], 'files': files + ['overflow.py']}}
        self.assertEqual(422, self.request('preview', oversized).status_code)

    def test_options_are_project_scoped_and_do_not_expose_credentials(self):
        response = self.request('', method='GET')
        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual('workspace:fixture', response.json()['scopes'][0]['resource'])
        self.assertNotIn('owner-token', response.text)
        self.assertNotIn('return 41', response.text)
        self.assertEqual([], self.request('', project=self.other_project, method='GET').json()['scopes'])

    def test_confirm_and_recovery_create_only_one_owner_connection_without_work(self):
        body = self.body(); review = self.review(body)
        self.assertFalse(review['plan']['starts_work'])
        body.update(expected_sha256=review['sha256'], request_id='owner-intent')
        response = self.request('confirm', body)
        self.assertEqual(201, response.status_code, response.text)
        self.assertTrue(response.json()['credential_matches'])
        self.assertEqual(response.json()['id'], self.request('confirm', body).json()['id'])
        self.assertEqual(0, self.core.db.execute('SELECT count(*) FROM build_jobs').fetchone()[0])
        self.assertEqual(0, self.core.db.execute('SELECT reserved_calls FROM coding_connections').fetchone()[0])
        self.assertEqual(0, self.provider.calls)
        self.assertEqual(response.json()['id'], self.request('request', {'request_id': 'owner-intent'}).json()['connection']['id'])

    def test_stale_source_review_does_not_create_a_grant(self):
        body = self.body(); review = self.review(body)
        (self.workspace.root / 'app.py').write_text('def answer():\n    return 9\n', encoding='utf-8')
        response = self.request('confirm', dict(**body, expected_sha256=review['sha256'], request_id='stale'))
        self.assertEqual(409, response.status_code, response.text)
        self.assertEqual(0, self.core.db.execute('SELECT count(*) FROM coding_connections').fetchone()[0])

    def test_roles_cannot_create_owner_connections(self):
        body = self.body(); review = self.review(body)
        for operation, payload in [('preview', body), ('confirm', dict(**body, expected_sha256=review['sha256'], request_id='role')), ('request', {'request_id': 'role'})]:
            self.assertEqual(403, self.request(operation, payload, token='jarvis-token').status_code)

    def test_read_only_and_missing_protected_tests_are_not_bypassed(self):
        body = self.body(); body['template'] = {**self.template, 'files': ['app.py']}
        self.assertEqual(422, self.request('preview', body).status_code)
        self.core.set_policy('owner', self.project, 'read_only', [])
        self.assertEqual(403, self.request('preview', self.body()).status_code)

    def test_policy_change_requires_new_review(self):
        body = self.body(); review = self.review(body)
        self.core.set_policy('owner', self.project, 'ask', ['workspace:fixture'])
        self.assertEqual(409, self.request('confirm', dict(**body, expected_sha256=review['sha256'], request_id='stale')).status_code)

    def test_unknown_request_and_oversized_budget(self):
        self.assertIsNone(self.request('request', {'request_id': 'absent'}).json()['connection'])
        body = self.body(); body['total_calls'] = 65
        self.assertEqual(422, self.request('preview', body).status_code)

    def test_missing_profile_or_provider_is_reported_as_host_setup_required(self):
        self.worker.sandbox.profiles.clear()
        response = self.request('', method='GET').json()
        self.assertEqual([], response['scopes'])
        self.assertTrue(response['host_configuration_required'])
        self.runtime.providers.clear()
        self.assertEqual([], self.request('', method='GET').json()['providers'])

    def test_withdrawal_blocks_late_confirmation_and_does_not_create_a_grant(self):
        body = self.body(); review = self.review(body)
        response = self.request('withdraw', {'request_id': 'withdrawn'})
        self.assertTrue(response.json()['withdrawn'])
        self.assertEqual(response.json(), self.request('withdraw', {'request_id': 'withdrawn'}).json())
        self.assertEqual(409, self.request('confirm', dict(**body, expected_sha256=review['sha256'], request_id='withdrawn')).status_code)
        self.assertEqual(0, self.core.db.execute('SELECT count(*) FROM coding_connections').fetchone()[0])

    def test_withdrawal_recovers_existing_connection_without_revoking_it(self):
        body = self.body(); review = self.review(body)
        connection = self.request('confirm', dict(**body, expected_sha256=review['sha256'], request_id='admitted')).json()
        response = self.request('withdraw', {'request_id': 'admitted'}).json()
        self.assertFalse(response['withdrawn'])
        self.assertEqual(connection['id'], response['connection']['id'])
        self.assertEqual('active', response['connection']['state'])

    def test_review_cannot_be_reused_by_another_controller_of_same_owner(self):
        self.credentials.append(self.credential('new-owner-token', 'controller'))
        self.client.close(); self.client = fixtures.local_client(self.app())
        body = self.body(); review = self.review(body)
        response = self.request('confirm', dict(**body, expected_sha256=review['sha256'], request_id='identity'), token='new-owner-token')
        self.assertEqual(409, response.status_code)
        self.assertEqual(0, self.core.db.execute('SELECT count(*) FROM coding_connections').fetchone()[0])

    def test_confirm_withdraw_race_never_creates_after_withdrawal(self):
        body = self.body(); review = self.review(body)
        body.update(expected_sha256=review['sha256'], request_id='race')
        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = pool.submit(self.request, 'confirm', body)
            withdrawal = self.request('withdraw', {'request_id': 'race'}).json()
            confirmation = pending.result()
        if withdrawal['withdrawn']:
            self.assertEqual(409, confirmation.status_code)
            self.assertEqual(0, self.core.db.execute('SELECT count(*) FROM coding_connections').fetchone()[0])
        else:
            self.assertEqual(201, confirmation.status_code)
            self.assertEqual(confirmation.json()['id'], withdrawal['connection']['id'])

    def test_binding_change_during_creation_rolls_back_the_new_connection(self):
        from skyra_coding_service.owner_setup import OwnerSetup
        from skyra_coding_service.delegation import DelegationService
        from jarvis_core.api import BuildJobInput, CodingTemplate
        from jarvis_core import Conflict, Denied
        template = BuildJobInput(**CodingTemplate(**self.template).model_dump(), goal='Owner coding task', request_id='owner-template', edit_protocol='host-bound-v2').model_dump()
        service = DelegationService(self.jobs, denied=Denied, conflict=Conflict)
        setup = OwnerSetup(service)
        expires = int(time.time()) + 3600
        review = setup.preview(self.core, self.credentials[0], self.project, template, 2, expires)
        original = service._prepare
        count = 0
        def changed(*args, **kwargs):
            nonlocal count
            count += 1
            if count == 2: self.provider.model = 'changed-during-confirmation'
            return original(*args, **kwargs)
        with patch.object(service, '_prepare', side_effect=changed):
            with self.assertRaises(Conflict):
                setup.confirm(self.core, self.credentials[0], self.project, template, 2, expires, review['sha256'], 'binding-race')
        self.assertEqual(0, self.core.db.execute('SELECT count(*) FROM coding_connections').fetchone()[0])


if __name__ == '__main__': unittest.main()
