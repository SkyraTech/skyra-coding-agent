"""Deterministic contract and characterization tests for Coding Agent online providers.

Tests Gemini, Groq, and NVIDIA online provider adapters with mocked SDKs,
verifying request format, response parsing, usage accounting, error classification,
thinking configuration, endpoint pinning, and standalone import isolation.
"""
from types import SimpleNamespace
import os
import subprocess
import sys
import unittest
from unittest.mock import MagicMock, patch

from skyra_coding_service.online_provider import (
    NvidiaProvider,
    OnlineProvider,
    create_online_provider,
    generation_settings,
)
from skyra_coding_service.responses import IncompleteResponse, failure_code, failure_usage


class OnlineProviderContractTests(unittest.TestCase):
    """Test Gemini and Groq OnlineProvider contracts using deterministic mocks."""

    def test_gemini_valid_completion_and_usage(self):
        with patch('google.genai.Client') as mock_client_cls:
            client = mock_client_cls.return_value.__enter__.return_value
            client.models.generate_content.return_value = SimpleNamespace(
                text='{"status": "ok"}',
                candidates=[SimpleNamespace(finish_reason='STOP')],
                usage_metadata=SimpleNamespace(
                    prompt_token_count=100,
                    candidates_token_count=50,
                    total_token_count=150,
                ),
            )
            provider = OnlineProvider('gemini', 'gemini-2.5-flash', 'test-key', force_official_endpoint=True)
            text, usage = provider.complete('system prompt', 'user context', {'type': 'object'})

            self.assertEqual(text, '{"status": "ok"}')
            self.assertEqual(usage, {'input_tokens': 100, 'output_tokens': 50, 'total_tokens': 150})
            self.assertEqual(mock_client_cls.call_args.kwargs['api_key'], 'test-key')
            self.assertFalse(mock_client_cls.call_args.kwargs['vertexai'])
            http_options = mock_client_cls.call_args.kwargs['http_options']
            self.assertEqual(http_options.base_url, 'https://generativelanguage.googleapis.com')
            self.assertEqual(http_options.retry_options.attempts, 1)

    def test_groq_valid_completion_and_usage(self):
        with patch('groq.Groq') as mock_groq_cls:
            client = mock_groq_cls.return_value.__enter__.return_value
            client.chat.completions.create.return_value = SimpleNamespace(
                choices=[SimpleNamespace(finish_reason='stop', message=SimpleNamespace(content='{"status": "ok"}'))],
                usage=SimpleNamespace(prompt_tokens=40, completion_tokens=20, total_tokens=60),
            )
            provider = OnlineProvider('groq', 'llama-3.3-70b-versatile', 'test-key', force_official_endpoint=True)
            text, usage = provider.complete('system prompt', 'user context', {'type': 'object'})

            self.assertEqual(text, '{"status": "ok"}')
            self.assertEqual(usage, {'input_tokens': 40, 'output_tokens': 20, 'total_tokens': 60})
            self.assertEqual(mock_groq_cls.call_args.kwargs['api_key'], 'test-key')
            self.assertEqual(mock_groq_cls.call_args.kwargs['base_url'], 'https://api.groq.com')
            self.assertEqual(mock_groq_cls.call_args.kwargs['max_retries'], 0)
            call_kwargs = client.chat.completions.create.call_args.kwargs
            self.assertEqual(call_kwargs['temperature'], 0)
            self.assertFalse(call_kwargs['stream'])
            self.assertEqual(call_kwargs['response_format'], {'type': 'json_object'})

    def test_gemini_output_limit_raises_incomplete_response(self):
        with patch('google.genai.Client') as mock_client_cls:
            client = mock_client_cls.return_value.__enter__.return_value
            client.models.generate_content.return_value = SimpleNamespace(
                text='{"partial": true',
                candidates=[SimpleNamespace(finish_reason='MAX_TOKENS')],
                usage_metadata=SimpleNamespace(prompt_token_count=10, candidates_token_count=4096, total_token_count=4106),
            )
            provider = OnlineProvider('gemini', 'gemini-2.5-flash', 'test-key')
            with self.assertRaises(IncompleteResponse) as ctx:
                provider.complete('system', 'context', {})

            self.assertEqual(ctx.exception.failure, 'provider_output_limit')
            self.assertEqual(ctx.exception.usage, {'input_tokens': 10, 'output_tokens': 4096, 'total_tokens': 4106})
            self.assertEqual(failure_code(ctx.exception, 'fallback', provider_failure=True), 'provider_output_limit')
            self.assertEqual(failure_usage(ctx.exception), {'input_tokens': 10, 'output_tokens': 4096, 'total_tokens': 4106})

    def test_groq_output_limit_raises_incomplete_response(self):
        with patch('groq.Groq') as mock_groq_cls:
            client = mock_groq_cls.return_value.__enter__.return_value
            client.chat.completions.create.return_value = SimpleNamespace(
                choices=[SimpleNamespace(finish_reason='length', message=SimpleNamespace(content='{"partial": true'))],
                usage=SimpleNamespace(prompt_tokens=15, completion_tokens=8192, total_tokens=8207),
            )
            provider = OnlineProvider('groq', 'llama-3.3-70b-versatile', 'test-key')
            with self.assertRaises(IncompleteResponse) as ctx:
                provider.complete('system', 'context', {})

            self.assertEqual(ctx.exception.failure, 'provider_output_limit')
            self.assertEqual(failure_code(ctx.exception, 'fallback', provider_failure=True), 'provider_output_limit')

    def test_gemini_provider_refusal_or_non_stop_reason(self):
        for reason in ('SAFETY', 'RECITATION', 'OTHER'):
            with patch('google.genai.Client') as mock_client_cls:
                client = mock_client_cls.return_value.__enter__.return_value
                client.models.generate_content.return_value = SimpleNamespace(
                    text='',
                    candidates=[SimpleNamespace(finish_reason=reason)],
                    usage_metadata=None,
                )
                provider = OnlineProvider('gemini', 'gemini-2.5-flash', 'test-key')
                with self.assertRaises(IncompleteResponse) as ctx:
                    provider.complete('system', 'context', {})
                self.assertEqual(ctx.exception.failure, 'provider_incomplete_response')

    def test_groq_provider_refusal_or_non_stop_reason(self):
        with patch('groq.Groq') as mock_groq_cls:
            client = mock_groq_cls.return_value.__enter__.return_value
            client.chat.completions.create.return_value = SimpleNamespace(
                choices=[SimpleNamespace(finish_reason='content_filter', message=SimpleNamespace(content=''))],
                usage=None,
            )
            provider = OnlineProvider('groq', 'llama-3.3-70b-versatile', 'test-key')
            with self.assertRaises(IncompleteResponse) as ctx:
                provider.complete('system', 'context', {})
            self.assertEqual(ctx.exception.failure, 'provider_incomplete_response')

    def test_groq_custom_headers_rejected_when_force_official_endpoint(self):
        with patch.dict(os.environ, {'GROQ_CUSTOM_HEADERS': '{"X-Custom": "val"}'}):
            provider = OnlineProvider('groq', 'llama-3.3-70b-versatile', 'test-key', force_official_endpoint=True)
            with self.assertRaises(ValueError) as ctx:
                provider.complete('system', 'context', {})
            self.assertIn('Custom environment headers are not permitted', str(ctx.exception))

    def test_gemini_explicit_thinking_configuration(self):
        with patch('google.genai.Client') as mock_client_cls:
            client = mock_client_cls.return_value.__enter__.return_value
            client.models.generate_content.return_value = SimpleNamespace(
                text='{"status": "ok"}',
                candidates=[SimpleNamespace(finish_reason='STOP')],
                usage_metadata=SimpleNamespace(
                    prompt_token_count=10,
                    candidates_token_count=5,
                    total_token_count=35,
                    thoughts_token_count=20,
                ),
            )
            provider = OnlineProvider('gemini', 'gemini-3.5-flash-lite', 'test-key', thinking_level='high')
            text, usage = provider.complete('system', 'context', {})

            self.assertEqual(text, '{"status": "ok"}')
            self.assertEqual(usage.get('reasoning_tokens'), 20)
            cfg = client.models.generate_content.call_args.kwargs['config']
            thinking = getattr(cfg, 'thinking_config', None)
            level = getattr(thinking.thinking_level, 'value', thinking.thinking_level)
            self.assertEqual(str(level).lower(), 'high')
            self.assertFalse(thinking.include_thoughts)

    def test_unsupported_thinking_configuration_rejected(self):
        # Only gemini-3.5-flash-lite on gemini supports explicit thinking levels
        with self.assertRaises(ValueError):
            OnlineProvider('groq', 'llama-3.3-70b-versatile', 'test-key', thinking_level='high')
        with self.assertRaises(ValueError):
            OnlineProvider('gemini', 'gemini-2.5-flash', 'test-key', thinking_level='high')
        with self.assertRaises(ValueError):
            OnlineProvider('gemini', 'gemini-3.5-flash-lite', 'test-key', thinking_level='unsupported_level')

    def test_groq_line_anchored_patch_omits_json_object_format(self):
        schema = {'properties': {'patches': {'items': {'properties': {'start_line': {'type': 'integer'}}}}}}
        with patch('groq.Groq') as mock_groq_cls:
            client = mock_groq_cls.return_value.__enter__.return_value
            client.chat.completions.create.return_value = SimpleNamespace(
                choices=[SimpleNamespace(finish_reason='stop', message=SimpleNamespace(content='{"status": "ok"}'))],
                usage=None,
            )
            provider = OnlineProvider('groq', 'llama-3.3-70b-versatile', 'test-key')
            provider.complete('system', 'context', schema)
            call_kwargs = client.chat.completions.create.call_args.kwargs
            self.assertNotIn('response_format', call_kwargs)

    def test_groq_gpt_oss_models_set_low_reasoning_effort(self):
        schema = {'properties': {'patches': {'items': {'properties': {'start_line': {'type': 'integer'}}}}}}
        with patch('groq.Groq') as mock_groq_cls:
            client = mock_groq_cls.return_value.__enter__.return_value
            client.chat.completions.create.return_value = SimpleNamespace(
                choices=[SimpleNamespace(finish_reason='stop', message=SimpleNamespace(content='{"status": "ok"}'))],
                usage=None,
            )
            for model in ('openai/gpt-oss-20b', 'openai/gpt-oss-120b'):
                provider = OnlineProvider('groq', model, 'test-key')
                provider.complete('system', 'context', schema)
                call_kwargs = client.chat.completions.create.call_args.kwargs
                self.assertEqual(call_kwargs.get('reasoning_effort'), 'low')
                self.assertIs(call_kwargs.get('include_reasoning'), False)

    def test_configuration_validation(self):
        # Invalid provider
        with self.assertRaises(ValueError):
            OnlineProvider('anthropic', 'claude-3', 'key')
        # Invalid model name
        with self.assertRaises(ValueError):
            OnlineProvider('gemini', 'invalid model with spaces', 'key')
        # Empty API key
        with self.assertRaises(ValueError):
            OnlineProvider('gemini', 'gemini-2.5-flash', '   ')
        # Timeout bounds
        with self.assertRaises(ValueError):
            OnlineProvider('gemini', 'gemini-2.5-flash', 'key', timeout=0)
        with self.assertRaises(ValueError):
            OnlineProvider('gemini', 'gemini-2.5-flash', 'key', timeout=121)
        # Token bounds
        with self.assertRaises(ValueError):
            OnlineProvider('gemini', 'gemini-2.5-flash', 'key', max_output_tokens=255)
        with self.assertRaises(ValueError):
            OnlineProvider('gemini', 'gemini-2.5-flash', 'key', max_output_tokens=32769)
        with self.assertRaises(ValueError):
            OnlineProvider('groq', 'llama-3.3-70b-versatile', 'key', max_output_tokens=8193)
        # Non-bool endpoint policy
        with self.assertRaises(ValueError):
            OnlineProvider('gemini', 'gemini-2.5-flash', 'key', force_official_endpoint='yes')

    def test_create_online_provider_factory(self):
        gemini = create_online_provider('gemini', 'gemini-2.5-flash', 'key', timeout=30)
        self.assertIsInstance(gemini, OnlineProvider)
        self.assertEqual(gemini.provider, 'gemini')

        groq = create_online_provider('groq', 'llama-3.3-70b-versatile', 'key', timeout=30)
        self.assertIsInstance(groq, OnlineProvider)
        self.assertEqual(groq.provider, 'groq')

        nvidia = create_online_provider('nvidia', 'z-ai/glm-5.3', 'k' * 30, timeout=30)
        self.assertIsInstance(nvidia, NvidiaProvider)
        self.assertEqual(nvidia.provider, 'nvidia')

        with self.assertRaises(ValueError):
            create_online_provider('unsupported', 'model', 'key')

    def test_generation_settings_helper(self):
        provider = OnlineProvider('gemini', 'gemini-3.5-flash-lite', 'key', thinking_level='medium')
        self.assertEqual(generation_settings(provider), {'thinking_level': 'medium'})
        no_thinking = OnlineProvider('gemini', 'gemini-2.5-flash', 'key')
        self.assertIsNone(generation_settings(no_thinking))


class StandaloneProviderImportTests(unittest.TestCase):
    """Verify that online_provider and provider_routing import without any Jarvis on sys.path."""

    def test_isolated_subprocess_import_online_provider(self):
        code = """
import sys
# Strip jarvis package/source directories from sys.path
for p in list(sys.path):
    p_norm = p.replace('\\\\', '/').lower()
    if any(f'skyra-jarvis/{sub}' in p_norm for sub in ('packages', 'services/core', 'workers/coding', 'apps/desktop', 'services/runner')):
        sys.path.remove(p)

import skyra_coding_service.online_provider as op
from skyra_coding_service.online_provider import OnlineProvider, NvidiaProvider, create_online_provider

# Verify classes are defined locally
assert issubclass(OnlineProvider, object)
assert issubclass(NvidiaProvider, object)
assert callable(create_online_provider)

# Confirm no jarvis packages in sys.modules
jarvis_modules = [m for m in sys.modules if m.startswith('jarvis_') or m.startswith('skyra_coding.')]
assert len(jarvis_modules) == 0, f"Unexpected jarvis modules imported: {jarvis_modules}"
print("ONLINE_PROVIDER_STANDALONE_SUCCESS")
"""
        env = dict(os.environ)
        root = os.path.abspath('skyra-coding-agent')
        env['PYTHONPATH'] = os.path.join(root, 'services', 'coding', 'src')
        result = subprocess.run(
            [sys.executable, '-c', code],
            capture_output=True,
            text=True,
            env=env,
        )
        self.assertEqual(result.returncode, 0, f"Stderr: {result.stderr}")
        self.assertIn("ONLINE_PROVIDER_STANDALONE_SUCCESS", result.stdout)

    def test_isolated_subprocess_import_provider_routing(self):
        code = """
import sys
# Strip jarvis package/source directories from sys.path
for p in list(sys.path):
    p_norm = p.replace('\\\\', '/').lower()
    if any(f'skyra-jarvis/{sub}' in p_norm for sub in ('packages', 'services/core', 'workers/coding', 'apps/desktop', 'services/runner')):
        sys.path.remove(p)

import skyra_coding_service.provider_routing as pr
from skyra_coding_service.provider_routing import ProjectAutoProvider, complete_with_failover

# Confirm no jarvis packages in sys.modules
jarvis_modules = [m for m in sys.modules if m.startswith('jarvis_') or m.startswith('skyra_coding.')]
assert len(jarvis_modules) == 0, f"Unexpected jarvis modules imported: {jarvis_modules}"
print("PROVIDER_ROUTING_STANDALONE_SUCCESS")
"""
        env = dict(os.environ)
        root = os.path.abspath('skyra-coding-agent')
        env['PYTHONPATH'] = os.path.join(root, 'services', 'coding', 'src')
        result = subprocess.run(
            [sys.executable, '-c', code],
            capture_output=True,
            text=True,
            env=env,
        )
        self.assertEqual(result.returncode, 0, f"Stderr: {result.stderr}")
        self.assertIn("PROVIDER_ROUTING_STANDALONE_SUCCESS", result.stdout)


if __name__ == '__main__':
    unittest.main()
