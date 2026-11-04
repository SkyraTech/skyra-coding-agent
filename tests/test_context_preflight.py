import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import sqlite3

PRODUCT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('context_preflight', PRODUCT / 'tools/preflight_e2e_task.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class ContextPreflightTests(unittest.TestCase):
    def test_preview_has_no_effects_and_rejects_large_goal_before_submission(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source'
            source.mkdir()
            (source / 'module.ts').write_text('export const value = 1;\n')
            scope = root / 'scope'
            scope.mkdir()
            workspace = module.Workspace.snapshot(source, scope / 'snapshot', ['module.ts'])
            config = dict(project='project', resource='workspace:test', files=['module.ts'], protected=[],
                source_views={'module.ts': [[1, 1]]}, max_context_bytes=4000, max_diagnostic_bytes=512)
            (scope / 'session.json').write_text(json.dumps(config))
            before = workspace.read('module.ts')['sha256']
            small = module.preview(scope, 'Inspect this module')
            self.assertEqual('ready_estimate', small['state'])
            self.assertEqual(0, small['network_calls'])
            self.assertFalse(small['mutations'])
            large = module.preview(scope, 'PRIVATE ' * 900)
            self.assertEqual('reduce_context', large['state'])
            self.assertNotIn('PRIVATE', json.dumps(large))
            self.assertEqual(before, workspace.read('module.ts')['sha256'])
            self.assertFalse((scope / 'source-views').exists())
            database = root / 'history.sqlite3'
            connection = sqlite3.connect(database)
            connection.execute('CREATE TABLE repair_proposals(project TEXT,resource TEXT,context TEXT,created REAL)')
            connection.execute('INSERT INTO repair_proposals VALUES(?,?,?,?)',
                ('project','workspace:test',json.dumps(dict(files=[],skills=[],diagnostics={'output':'PRIVATE OLD LOG'})),1))
            connection.commit()
            connection.close()
            result = module.preview(scope, 'Fresh task', database)
            self.assertEqual('ready_estimate', result['state'])
            self.assertNotIn('PRIVATE', json.dumps(result))
            connection = sqlite3.connect(database)
            self.assertEqual(1, connection.execute('SELECT count(*) FROM repair_proposals').fetchone()[0])
            connection.close()

    def test_goal_bounds_reject_before_any_context_is_read(self):
        for goal in ('', 'x' * 8001, None):
            with self.assertRaises(ValueError):
                module.preview('nonexistent', goal)

    def test_selected_context_limit_is_checked_even_for_metadata_only_provider_views(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); source = root / 'source'; source.mkdir()
            (source / 'large.ts').write_text('x' * 100000)
            scope = root / 'scope'; scope.mkdir()
            module.Workspace.snapshot(source, scope / 'snapshot', ['large.ts'])
            (scope / 'session.json').write_text(json.dumps(dict(project='p', files=['large.ts'], protected=[], source_views={})))
            result = module.preview(scope, 'Inspect selected file')
            self.assertEqual('reduce_context', result['state'])
            self.assertEqual('selected_context_limit', result['reason'])
            self.assertEqual(0, result['network_calls'])
            self.assertGreater(result['selected_bytes'], result['selected_byte_limit'])
