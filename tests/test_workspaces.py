"""Folder onboarding never reads source or creates execution authority."""
from contextlib import closing
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'services/coding/src'), str(ROOT.parent / 'skyra-jarvis/services/core/src')]
from jarvis_core import Core
from jarvis_core.api import Credential, create_app
from fastapi.testclient import TestClient


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.folder = self.root / 'My project'
        self.folder.mkdir()
        (self.folder / 'secret.env').write_text('never read this', encoding='utf-8')
        self.database = self.root / 'core.sqlite'
        self.credentials = [Credential(hashlib.sha256(token.ljust(40, '_').encode()).hexdigest(), owner, role,
                            frozenset() if role == 'controller' else frozenset(['p']))
                            for token, owner, role in [('owner', 'owner', 'controller'),
                            ('other', 'other', 'controller'), ('agent', 'owner', 'coding_agent')]]
        self.client = TestClient(create_app(self.database, self.credentials),
                                 base_url='http://127.0.0.1', client=('127.0.0.1', 50000))

    def tearDown(self):
        self.client.close()
        self.temp.cleanup()

    def call(self, path, body=None, token='owner', method='POST'):
        return self.client.request(method, path, json=body, headers={'Authorization': 'Bearer ' + token.ljust(40, '_')})

    def review(self, **changes):
        return self.call('/v1/coding-workspaces/preview', dict(directory=str(self.folder), name='My project', **changes))

    def admit(self, review=None, request='intent', token='owner'):
        review = review or self.review().json()
        return self.call('/v1/coding-workspaces/register', dict(directory=review['plan']['directory'],
            name=review['plan']['name'], expected_sha256=review['sha256'], request_id=request), token)

    def test_registration_is_metadata_only_durable_and_idempotent(self):
        review = self.review().json()
        self.assertNotIn('never read this', str(review))
        response = self.admit(review)
        self.assertEqual(201, response.status_code, response.text)
        project = response.json()['project_id']
        self.assertEqual(project, self.admit(review).json()['project_id'])
        self.assertEqual(project, self.admit(self.review().json(), request='retry-another-id').json()['project_id'])
        with closing(Core(self.database)) as core:
            self.assertEqual(21, core.db.execute('PRAGMA user_version').fetchone()[0])
            self.assertEqual('read_only', core._owned('owner', project)['mode'])
            self.assertEqual('[]', core._owned('owner', project)['resources'])
            self.assertEqual(1, len(core.projects('owner')))
            for table in ['coding_connections', 'build_jobs', 'tasks']:
                self.assertEqual(0, core.db.execute('SELECT count(*) FROM ' + table).fetchone()[0])
        meta = self.call(f'/v1/projects/{project}/coding-workspace', method='GET').json()['workspace']
        self.assertTrue(meta['available'])
        self.assertFalse(meta['source_access_granted'])
        self.assertEqual(['secret.env'], [p.name for p in self.folder.iterdir()])

    def test_open_chat_is_atomic_idempotent_and_preserves_existing_permissions(self):
        def open_folder(review, request):
            return self.call('/v1/coding-workspaces/register', dict(directory=review['plan']['directory'],
                name=review['plan']['name'], expected_sha256=review['sha256'], request_id=request, open_chat=True))
        review = self.review().json()
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(lambda _: open_folder(review, 'open-one'), range(2)))
        self.assertTrue(all(r.status_code == 201 for r in replies), [r.text for r in replies])
        first = replies[0].json()
        self.assertEqual(first['conversation_id'], replies[1].json()['conversation_id'])
        project = first['project_id']
        for mode in ['ask', 'full']:
            with closing(Core(self.database)) as core:
                core.set_policy('owner', project, mode, [])
            current = self.review().json()
            self.assertEqual(mode, current['plan']['mode'])
            reopened = open_folder(current, 'open-' + mode)
            self.assertEqual(201, reopened.status_code, reopened.text)
            self.assertEqual(project, reopened.json()['project_id'])
            self.assertNotEqual(first['conversation_id'], reopened.json()['conversation_id'])
            self.assertEqual(reopened.json()['conversation_id'], open_folder(current, 'open-' + mode).json()['conversation_id'])
            with closing(Core(self.database)) as core:
                self.assertEqual(mode, core._owned('owner', project)['mode'])
                self.assertEqual(0, core.db.execute('SELECT count(*) FROM build_jobs').fetchone()[0])
                self.assertEqual(0, core.db.execute('SELECT count(*) FROM coding_connections').fetchone()[0])

    def test_stale_preview_and_reused_intent_fail_without_new_projects(self):
        review = self.review().json()
        tampered = dict(review, sha256='0' * 64)
        self.assertEqual(409, self.admit(tampered).status_code)
        self.assertEqual(201, self.admit(review).status_code)
        self.assertEqual(201, self.admit(self.review().json(), request='duplicate-folder-intent').status_code)
        second = self.root / 'Second'
        second.mkdir()
        other = self.call('/v1/coding-workspaces/preview', dict(directory=str(second), name='Second')).json()
        self.assertEqual(409, self.admit(other).status_code)
        self.assertEqual(409, self.admit(other, request='duplicate-folder-intent').status_code)

    def test_controller_and_owner_boundaries(self):
        review = self.review().json()
        self.assertEqual(403, self.admit(review, token='agent').status_code)
        project = self.admit(review).json()['project_id']
        self.assertEqual(403, self.admit(review, token='other').status_code)
        self.assertEqual(403, self.call(f'/v1/projects/{project}/coding-workspace', token='other', method='GET').status_code)

    def test_missing_relative_drive_home_and_links_rejected(self):
        for directory in ['relative', str(self.root / 'missing'), str(Path.home()), str(Path(self.root.anchor)), str(self.folder / '..')]:
            response = self.call('/v1/coding-workspaces/preview', dict(directory=directory, name='Test'))
            self.assertIn(response.status_code, [409, 422], response.text)

    def test_concurrent_registration_creates_single_project(self):
        review = self.review().json()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda n: self.admit(review, request='same-intent'), range(2)))
        self.assertTrue(all(r.status_code == 201 for r in results), [r.text for r in results])
        self.assertEqual(results[0].json()['project_id'], results[1].json()['project_id'])

    def test_new_registration_review_cannot_silently_switch_to_open_existing(self):
        review = self.review().json()
        self.assertIsNone(review['plan']['existing_project'])
        self.assertEqual(201, self.admit(review).status_code)
        self.assertEqual(409, self.admit(review, request='different-intent').status_code)
        current = self.review().json()
        self.assertIsNotNone(current['plan']['existing_project'])
        self.assertNotEqual(review['sha256'], current['sha256'])
        self.assertEqual(201, self.admit(current, request='different-intent').status_code)

    @unittest.skipUnless(os.name == 'nt', 'Windows junction boundary')
    def test_windows_junction_is_not_silently_followed(self):
        link = self.root / 'linked-project'
        result = subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(self.folder)],
                                capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(0, result.returncode, result.stderr.decode(errors='replace'))
        response = self.call('/v1/coding-workspaces/preview', dict(directory=str(link), name='Linked'))
        self.assertEqual(422, response.status_code, response.text)

    def test_registration_rolls_back_project_bookmark_and_request_together(self):
        from skyra_coding_service.workspaces import register
        review = self.review().json()
        with closing(Core(self.database)) as core:
            original = core._event
            def fail(project, kind, subject):
                original(project, kind, subject)
                if kind == 'workspace.registered': raise RuntimeError('injected event failure')
            with patch.object(core, '_event', side_effect=fail):
                with self.assertRaises(RuntimeError):
                    register(core, self.credentials[0], str(self.folder), 'My project', review['sha256'], 'atomic')
            for table in ['projects', 'events', 'coding_workspaces', 'coding_workspace_requests']:
                self.assertEqual(0, core.db.execute('SELECT count(*) FROM ' + table).fetchone()[0])

    def test_directory_replacement_is_reported_unavailable(self):
        review = self.review().json()
        project = self.admit(review).json()['project_id']
        self.folder.rename(self.root / 'old')
        self.folder.mkdir()
        metadata = self.call(f'/v1/projects/{project}/coding-workspace', method='GET').json()['workspace']
        self.assertFalse(metadata['available'])
        self.assertEqual(project, self.admit(review).json()['project_id'])
        self.assertEqual(409, self.review().status_code)

    def test_schema_16_upgrade_preserves_existing_history(self):
        with closing(Core(self.database)) as core:
            project = core.create_project('owner', 'Existing')
            session = core.create_conversation('owner', project)
            core.db.execute('DROP TABLE coding_workspaces')
            core.db.execute('DROP TABLE IF EXISTS coding_source_activations')
            core.db.execute('DROP TABLE IF EXISTS coding_source_preparations')
            core.db.execute('DROP TABLE coding_workspace_requests')
            core.db.execute('DROP TABLE IF EXISTS coding_chat_requests')
            core.db.execute('DROP TABLE IF EXISTS coding_chat_metadata')
            core.db.execute('DROP INDEX IF EXISTS messages_conversation_page')
            core.db.execute('PRAGMA user_version=16')
        with closing(Core(self.database)) as core:
            self.assertEqual('Existing', core._owned('owner', project)['name'])
            self.assertIsNotNone(core.db.execute('SELECT id FROM conversations WHERE id=?', (session,)).fetchone())
            self.assertEqual(21, core.db.execute('PRAGMA user_version').fetchone()[0])

    @unittest.skipUnless(os.name == 'nt', 'Existing native host registration fixture')
    def test_legacy_source_registration_reopens_original_project_and_policy(self):
        engine = ROOT.parent / 'skyra-jarvis'
        sys.path[:0] = [str(engine / p) for p in ['workers/coding/tests', 'workers/coding/src', 'packages/agent-runtime/src']]
        import test_existing_registry
        from skyra_coding_service import workspaces
        fixture = test_existing_registry.ExistingRegistryTests()
        fixture.setUp()
        try:
            registered = fixture.register(fixture.prepare())['registration']
            fixture.core.set_policy('owner', fixture.project, 'full', [registered['workspace']])
            before = dict(fixture.core._owned('owner', fixture.project))
            review = workspaces.preview(fixture.core, self.credentials[0], str(fixture.source), 'Existing folder')
            self.assertEqual(fixture.project, review['existing_project'])
            result = workspaces.register(fixture.core, self.credentials[0], review['plan']['directory'],
                                         review['plan']['name'], review['sha256'], 'legacy-open')
            self.assertFalse(result['created'])
            self.assertEqual(fixture.project, result['project_id'])
            self.assertEqual(before, dict(fixture.core._owned('owner', fixture.project)))
            self.assertEqual(1, len(fixture.core.projects('owner')))
            self.assertTrue(workspaces.get(fixture.core, self.credentials[0], fixture.project)['workspace']['available'])
            self.assertEqual('def answer():\n    return 1\n', (fixture.source / 'app.py').read_text())
        finally:
            fixture.doCleanups()


if __name__ == '__main__':
    unittest.main()
