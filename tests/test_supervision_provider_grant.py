import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import sys
import io
from contextlib import redirect_stderr
from unittest.mock import Mock, patch

PRODUCT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PRODUCT.parent / 'skyra-jarvis/workers/coding'))
spec = importlib.util.spec_from_file_location('workbench_host', PRODUCT / 'tools/local_workbench.py')
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)


class SupervisionProviderGrantTests(unittest.TestCase):
    def test_stale_scope_does_not_register_execution_or_disable_other_valid_scopes(self):
        workers=[];providers={};engine=Mock();engine.runtime_for_scope.side_effect=ValueError('Reviewed installed dependency changed')
        output=io.StringIO();provider=Mock()
        with patch.object(host,'scope_provider',return_value=provider),redirect_stderr(output):
            self.assertFalse(host.register_additional_scope(Path('.'),Path('.'),{},dict(provider='old-scope'),'p',Path('.'),Mock(),workers,providers,engine))
        self.assertEqual([],workers);self.assertEqual({},providers);provider.complete.assert_not_called()
        self.assertEqual('reviewed_dependency_changed',json.loads(output.getvalue())['reason'])
        worker=Mock();engine.runtime_for_scope.side_effect=None;engine.runtime_for_scope.return_value=(worker,None)
        with patch.object(host,'scope_provider',return_value=provider):
            self.assertTrue(host.register_additional_scope(Path('.'),Path('.'),{},dict(provider='valid-scope'),'p',Path('.'),Mock(),workers,providers,engine))
        self.assertEqual([worker.worker],workers);self.assertEqual({'valid-scope':provider},providers)

    def test_scope_failure_logs_neither_exception_content_nor_credential(self):
        output=io.StringIO()
        with patch.object(host,'scope_provider',side_effect=ValueError('PRIVATE_KEY_AND_PATH')),redirect_stderr(output):
            self.assertFalse(host.register_additional_scope(Path('.'),Path('.'),{},dict(provider='scope'),'p',Path('.'),Mock(),[],{},Mock()))
        self.assertNotIn('PRIVATE_KEY',output.getvalue())

    def test_explicit_groq_grant_limits_output_and_rejects_mismatch_before_key_resolution(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);source=root/'source'
            import build_e2e
            grant=dict(provider='groq',project='project',source=str(source.resolve()),
                model=build_e2e.provider_settings({'online_provider':'groq'})['model'],
                maximum_calls=12,max_output_tokens=2048,max_context_bytes=12000)
            path=root/'groq.json';path.write_text(json.dumps(grant))
            item=dict(online_provider='groq',grant='groq.json',max_context_bytes=12000,source_views={})
            with patch('jarvis_runtime.providers.OnlineProvider') as provider:
                host.scope_provider(root,root/'scope',{'online_provider':'gemini'},item,'project',source,lambda _: 'private-key')
                self.assertEqual('groq',provider.call_args.args[0])
                self.assertEqual(2048,provider.call_args.kwargs['max_output_tokens'])
                provider.return_value.complete.assert_not_called()
            grant['source']=str(root/'another-source');path.write_text(json.dumps(grant));key=Mock()
            with self.assertRaisesRegex(ValueError,'does not match'):
                host.scope_provider(root,root/'scope',{'online_provider':'gemini'},item,'project',source,key)
            key.assert_not_called()

    def test_gemini_requires_matching_grant_before_key_resolution_or_provider_creation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            selected = {'online_provider': 'groq'}
            key = Mock(return_value='private-key')
            with self.assertRaisesRegex(ValueError, 'explicit Gemini grant'):
                host.scope_provider(root, root / 'scope', selected,
                    {'online_provider': 'gemini'}, 'project', root / 'source', key)
            key.assert_not_called()

    def test_explicit_grant_selects_gemini_without_a_call_or_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source'
            import build_e2e
            grant = dict(provider='gemini', project='project', source=str(source.resolve()),
                model=build_e2e.provider_settings({'online_provider': 'gemini'})['model'],
                maximum_calls=12, max_output_tokens=8192, max_context_bytes=24000)
            (root / 'grant.json').write_text(json.dumps(grant))
            item = dict(online_provider='gemini', grant='grant.json', max_context_bytes=24000, source_views={})
            with patch('jarvis_runtime.providers.OnlineProvider') as provider:
                result = host.scope_provider(root, root / 'scope', {'online_provider': 'groq'},
                    item, 'project', source, lambda _: 'private-key')
                provider.assert_called_once()
                self.assertEqual('gemini', provider.call_args.args[0])
                self.assertEqual(8192, provider.call_args.kwargs['max_output_tokens'])
                self.assertEqual('medium', provider.call_args.kwargs['thinking_level'])
                provider.return_value.complete.assert_not_called()
                self.assertIsNotNone(result)
                host.scope_provider(root, root / 'scope', {'online_provider':'groq'},
                    {**item, 'thinking_level':'low'}, 'project', source, lambda _: 'private-key')
                self.assertEqual('low', provider.call_args.kwargs['thinking_level'])
                from jarvis_runtime.responses import ContextBudgetExceeded
                with self.assertRaises(ContextBudgetExceeded):
                    result.complete('system', json.dumps({'goal':'x'*25000,'files':[]}), {})
                provider.return_value.complete.assert_not_called()
            key = Mock()
            without_views = {key_name:value for key_name,value in item.items() if key_name != 'source_views'}
            with self.assertRaisesRegex(ValueError, 'bounded source view'):
                host.scope_provider(root, root / 'scope', {'online_provider':'groq'}, without_views, 'project', source, key)
            key.assert_not_called()
            grant['project'] = 'another-project'
            (root / 'grant.json').write_text(json.dumps(grant))
            key = Mock()
            with self.assertRaisesRegex(ValueError, 'does not match'):
                host.scope_provider(root, root / 'scope', {'online_provider': 'groq'}, item, 'project', source, key)
            key.assert_not_called()
