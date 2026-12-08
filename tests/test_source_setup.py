from contextlib import closing
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
import test_workspaces as fixtures

sys.path.insert(0, str(fixtures.ROOT.parent / 'skyra-jarvis/workers/coding/src'))
from jarvis_core import Core, Conflict


class SourceSetupTests(unittest.TestCase):
    call = fixtures.WorkspaceTests.call
    setUpFolder = fixtures.WorkspaceTests.setUp
    tearDown = fixtures.WorkspaceTests.tearDown

    def setUp(self):
        self.setUpFolder()
        (self.folder / 'app.py').write_text('def answer():\n    return 41\n', encoding='utf-8')
        (self.folder / 'test_app.py').write_text('assert True\n', encoding='utf-8')
        review = self.call('/v1/coding-workspaces/preview', dict(directory=str(self.folder), name='Source project')).json()
        self.project = self.call('/v1/coding-workspaces/register', dict(directory=review['plan']['directory'],
            name=review['plan']['name'], expected_sha256=review['sha256'], request_id='folder')).json()['project_id']

    def request(self, action, body=None, token='owner'):
        return self.call(f'/v1/projects/{self.project}/source-setup/{action}', body, token)

    def body(self):
        return dict(files=['app.py', 'test_app.py'], protected_paths=['test_app.py'], request_id='source-intent')

    def review(self):
        response = self.request('preview', self.body())
        self.assertEqual(200, response.status_code, response.text)
        return response.json()

    def prepare(self, review=None):
        return self.request('prepare', dict(**self.body(), expected_sha256=(review or self.review())['sha256']))

    def test_prepare_creates_only_snapshot_preserving_source_policy_and_history(self):
        review = self.review()
        self.assertNotIn('return 41', json.dumps(review))
        response = self.prepare(review)
        self.assertEqual(201, response.status_code, response.text)
        result = response.json()['preparation']
        self.assertEqual('prepared', result['state'])
        self.assertTrue(result['snapshot_intact']); self.assertTrue(result['source_current'])
        self.assertFalse(result['execution_enabled'])
        self.assertEqual(result, self.prepare(review).json()['preparation'])
        snapshot = self.root / 'coding-source-preparations' / result['plan']['name'] / 'snapshot' / 'files'
        self.assertEqual((self.folder/'app.py').read_bytes(), (snapshot/'app.py').read_bytes())
        with closing(Core(self.database)) as core:
            self.assertEqual('read_only', core._owned('owner', self.project)['mode'])
            for table in ['tasks', 'build_jobs', 'coding_connections']:
                self.assertEqual(0, core.db.execute('SELECT count(*) FROM ' + table).fetchone()[0])

    def test_stale_review_rejects_before_snapshot_or_intent_creation(self):
        review = self.review()
        (self.folder/'app.py').write_text('changed', encoding='utf-8')
        self.assertEqual(409, self.prepare(review).status_code)
        with closing(Core(self.database)) as core:
            self.assertEqual(0, core.db.execute('SELECT count(*) FROM coding_source_preparations').fetchone()[0])

    def test_source_edits_after_preparation_are_reported_without_destroying_snapshot(self):
        self.prepare()
        (self.folder/'app.py').write_text('changed', encoding='utf-8')
        value = self.request('request', {'request_id':'source-intent'}).json()['preparation']
        self.assertTrue(value['snapshot_intact']); self.assertFalse(value['source_current'])
        self.assertTrue(value['reconciliation_required'])

    def test_withdrawal_prevents_late_prepare_without_creating_snapshot(self):
        review = self.review()
        value = dict(request_id='source-intent', expected_sha256=review['sha256'])
        response = self.request('withdraw', value)
        self.assertEqual('withdrawn', response.json()['preparation']['state'])
        self.assertEqual(response.json(), self.request('withdraw', value).json())
        self.assertEqual(409, self.prepare(review).status_code)
        self.assertFalse((self.root/'coding-source-preparations'/review['plan']['name']).exists())

    def test_completed_filesystem_work_recovers_after_interrupted_database_finalization(self):
        review = self.review()
        with patch('skyra_coding_service.source_setup.SourceSetup.status', side_effect=Conflict('interrupted finalization')):
            self.assertEqual(409, self.prepare(review).status_code)
        value = self.request('request', {'request_id':'source-intent'}).json()['preparation']
        self.assertEqual('prepared', value['state'])

    def test_failed_filesystem_preparation_retains_durable_intent(self):
        review = self.review()
        with patch('skyra_coding.admission.ProjectAdmission.materialize', side_effect=ValueError('injected partial failure')):
            self.assertEqual(422, self.prepare(review).status_code)
        value = self.request('request', {'request_id':'source-intent'}).json()['preparation']
        self.assertEqual('preparing', value['state']); self.assertTrue(value['reconciliation_required'])
        self.assertEqual('prepared', self.prepare(review).json()['preparation']['state'])

    def test_schema_17_upgrade_preserves_folder_catalogue(self):
        with closing(Core(self.database)) as core:
            core.db.execute('DROP TABLE IF EXISTS chat_attachments')
            core.db.execute('DROP TABLE IF EXISTS coding_source_activations')
            core.db.execute('DROP TABLE coding_source_preparations')
            core.db.execute('DROP TABLE IF EXISTS coding_chat_requests')
            core.db.execute('DROP TABLE IF EXISTS coding_chat_metadata')
            core.db.execute('DROP INDEX IF EXISTS messages_conversation_page')
            core.db.execute('PRAGMA user_version=17')
        with closing(Core(self.database)) as core:
            self.assertEqual(21, core.db.execute('PRAGMA user_version').fetchone()[0])
            self.assertIsNotNone(core.db.execute('SELECT project FROM coding_workspaces WHERE project=?', (self.project,)).fetchone())

    def test_concurrent_requests_create_one_snapshot_and_one_prepared_event(self):
        review = self.review()
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: self.prepare(review), range(2)))
        self.assertTrue(all(r.status_code == 201 for r in responses), [r.text for r in responses])
        with closing(Core(self.database)) as core:
            self.assertEqual(1, core.db.execute('SELECT count(*) FROM coding_source_preparations').fetchone()[0])
            self.assertEqual(1, core.db.execute("SELECT count(*) FROM events WHERE kind='coding_source.prepared'").fetchone()[0])

    def test_partial_output_is_retained_without_blind_retry_or_deletion(self):
        review = self.review()
        with patch('skyra_coding.admission.ProjectAdmission.materialize', side_effect=ValueError('injected failure')):
            self.assertEqual(422, self.prepare(review).status_code)
        target = self.root/'coding-source-preparations'/review['plan']['name']
        target.mkdir(); marker = target/'partial.txt'; marker.write_text('retain this', encoding='utf-8')
        value = self.prepare(review).json()['preparation']
        self.assertEqual('preparing', value['state']); self.assertTrue(value['reconciliation_required'])
        self.assertEqual('retain this', marker.read_text())

    def test_tampered_preparation_metadata_fails_closed(self):
        self.prepare()
        with closing(Core(self.database)) as core:
            core.db.execute("UPDATE coding_source_preparations SET config='{}'")
        self.assertEqual(409, self.request('request', {'request_id':'source-intent'}).status_code)

    def test_protected_test_selection_credentials_and_paths_are_validated(self):
        for files, protected in [(['../app.py'], ['../app.py']), (['.env'], ['.env']), (['auth.json'], ['auth.json']), (['app.py'], ['missing.py'])]:
            response = self.request('preview', dict(files=files, protected_paths=protected, request_id='blocked'))
            self.assertEqual(422, response.status_code, response.text)
        self.assertEqual(403, self.request('preview', self.body(), token='other').status_code)
        self.assertEqual(403, self.request('preview', self.body(), token='agent').status_code)


if __name__ == '__main__': unittest.main()
