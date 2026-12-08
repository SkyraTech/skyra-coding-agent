"""Comprehensive contract compatibility and parity tests for provider responses.

Tests strict response parsing, token usage validation, provider error contracts,
and byte-for-byte / behavioral parity against legacy jarvis_runtime.responses.
"""
import json
import unittest

from skyra_coding_service.responses import (
    ContextBudgetExceeded,
    IncompleteResponse,
    ProviderResponseValidationError,
    VALIDATION_CODES,
    failure_code,
    failure_usage,
    parse_object,
    validate_usage,
    validation_code,
)

try:
    import jarvis_runtime.responses as jarvis_resp
    HAS_JARVIS_RESPONSES = True
except ImportError:
    HAS_JARVIS_RESPONSES = False


class ProviderResponseContractTests(unittest.TestCase):
    """Test response parsing, token usage validation, and error contract invariants."""

    def test_parse_object_valid_response(self):
        valid = '{"decision": "apply", "confidence": 0.95, "nested": {"count": 1}}'
        parsed = parse_object(valid, 1024)
        self.assertEqual(parsed, {"decision": "apply", "confidence": 0.95, "nested": {"count": 1}})

    def test_parse_object_invalid_json_raises_value_error(self):
        invalid_json = '{"decision": "apply", syntax_error}'
        with self.assertRaises(json.JSONDecodeError):
            parse_object(invalid_json, 1024)

    def test_parse_object_oversized_response_raises_value_error(self):
        text = '{"key": "' + 'x' * 500 + '"}'
        with self.assertRaises(ValueError) as ctx:
            parse_object(text, 100)
        self.assertEqual(str(ctx.exception), 'Invalid response size')

    def test_parse_object_duplicate_keys_raises_value_error(self):
        dup_json = '{"key": 1, "key": 2}'
        with self.assertRaises(ValueError) as ctx:
            parse_object(dup_json, 1024)
        self.assertEqual(str(ctx.exception), 'Duplicate response key')

    def test_parse_object_nonfinite_json_constants_rejected(self):
        for const in ('NaN', 'Infinity', '-Infinity'):
            text = f'{{"val": {const}}}'
            with self.assertRaises(ValueError) as ctx:
                parse_object(text, 1024)
            self.assertEqual(str(ctx.exception), 'Invalid JSON constant')

    def test_parse_object_non_dict_root_rejected(self):
        for payload in ('["item1", "item2"]', '"just string"', '12345', 'true', 'null'):
            with self.assertRaises(ValueError) as ctx:
                parse_object(payload, 1024)
            self.assertEqual(str(ctx.exception), 'Response object required')

    def test_validate_usage_valid_metadata(self):
        usage = {'input_tokens': 100, 'output_tokens': 50, 'total_tokens': 150}
        self.assertEqual(validate_usage(usage), usage)
        usage_with_reasoning = {'input_tokens': 10, 'output_tokens': 20, 'total_tokens': 30, 'reasoning_tokens': 5}
        self.assertEqual(validate_usage(usage_with_reasoning), usage_with_reasoning)
        self.assertEqual(validate_usage({}), {})

    def test_validate_usage_invalid_metadata_rejected(self):
        invalid_cases = [
            'not a dict',
            None,
            {'input_tokens': -1, 'output_tokens': 10},
            {'input_tokens': 100000001},
            {'input_tokens': 'ten', 'output_tokens': 10},
            {'input_tokens': 10.5, 'output_tokens': 10},
            {'input_tokens': True, 'output_tokens': 10},  # bool is subclass of int, but type is bool
            {'foreign_key': 100, 'input_tokens': 10},
        ]
        for bad in invalid_cases:
            with self.assertRaises(ValueError) as ctx:
                validate_usage(bad)
            self.assertEqual(str(ctx.exception), 'Invalid usage metadata')

    def test_incomplete_response_output_limited(self):
        usage = {'input_tokens': 500, 'output_tokens': 4096, 'total_tokens': 4596}
        exc = IncompleteResponse(output_limited=True, usage=usage)
        self.assertIsInstance(exc, ValueError)
        self.assertEqual(str(exc), 'Incomplete model response')
        self.assertEqual(exc.failure, 'provider_output_limit')
        self.assertEqual(exc.usage, usage)
        self.assertEqual(failure_usage(exc), usage)

    def test_incomplete_response_refusal_or_unaccepted_answer(self):
        exc = IncompleteResponse(output_limited=False)
        self.assertEqual(exc.failure, 'provider_incomplete_response')
        self.assertIsNone(exc.usage)
        self.assertIsNone(failure_usage(exc))

    def test_incomplete_response_invalid_usage_gracefully_none(self):
        exc = IncompleteResponse(output_limited=False, usage={'bad': 'data'})
        self.assertIsNone(exc.usage)
        self.assertIsNone(failure_usage(exc))

    def test_context_budget_exceeded_contract(self):
        exc = ContextBudgetExceeded()
        self.assertIsInstance(exc, ValueError)
        self.assertEqual(str(exc), 'Outgoing source view exceeds reviewed byte cap')

    def test_provider_response_validation_error_contract(self):
        exc = ProviderResponseValidationError('Custom validation failure')
        self.assertIsInstance(exc, ValueError)
        self.assertEqual(str(exc), 'Custom validation failure')

    def test_failure_code_classification(self):
        self.assertEqual(failure_code(ContextBudgetExceeded(), 'fallback'), 'context_budget_exceeded')
        self.assertEqual(failure_code(TimeoutError(), 'fallback', provider_failure=True), 'provider_timeout')
        self.assertEqual(failure_code(ConnectionError(), 'fallback', provider_failure=True), 'provider_connection_failed')

        limited = IncompleteResponse(output_limited=True)
        self.assertEqual(failure_code(limited, 'fallback', provider_failure=True), 'provider_output_limit')
        incomplete = IncompleteResponse(output_limited=False)
        self.assertEqual(failure_code(incomplete, 'fallback', provider_failure=True), 'provider_incomplete_response')

        class MockHttpError(Exception):
            def __init__(self, code):
                self.status_code = code

        for status in (400, 401, 403, 404, 408, 413, 429, 500, 502, 503, 504):
            self.assertEqual(failure_code(MockHttpError(status), 'fallback', provider_failure=True), f'provider_http_{status}')

        # Non-provider failure or unrecognized status returns fallback
        self.assertEqual(failure_code(MockHttpError(418), 'fallback', provider_failure=True), 'fallback')
        self.assertEqual(failure_code(TimeoutError(), 'fallback', provider_failure=False), 'fallback')

    def test_validation_code_mappings(self):
        self.assertEqual(validation_code(ValueError('Invalid response size')), 'response_size')
        self.assertEqual(validation_code(ValueError('Duplicate response key')), 'duplicate_json_key')
        self.assertEqual(validation_code(ValueError('Invalid JSON constant')), 'nonfinite_json')
        self.assertEqual(validation_code(ValueError('Response object required')), 'response_object')
        self.assertEqual(validation_code(ValueError('Unrecognized custom failure')), 'response_validation')
        try:
            json.loads('{bad')
        except json.JSONDecodeError as e:
            self.assertEqual(validation_code(e), 'invalid_json')


class ProviderResponseJarvisParityTests(unittest.TestCase):
    """Verify 100% byte-for-byte and semantic parity against jarvis_runtime.responses."""

    def setUp(self):
        if not HAS_JARVIS_RESPONSES:
            self.skipTest('jarvis_runtime.responses not available in standalone execution')

    def test_parse_object_parity_success(self):
        payload = '{"status": "ok", "items": [1, 2, 3]}'
        self.assertEqual(parse_object(payload, 500), jarvis_resp.parse_object(payload, 500))

    def test_parse_object_parity_exceptions(self):
        cases = [
            ('{"key": 1, "key": 2}', 500),
            ('{"val": NaN}', 500),
            ('{"key": "toolong"}', 10),
            ('[1, 2, 3]', 500),
        ]
        for text, max_b in cases:
            with self.assertRaises(ValueError) as local_err:
                parse_object(text, max_b)
            with self.assertRaises(ValueError) as jarvis_err:
                jarvis_resp.parse_object(text, max_b)
            self.assertEqual(str(local_err.exception), str(jarvis_err.exception))

    def test_validate_usage_parity(self):
        valid = {'input_tokens': 123, 'output_tokens': 456, 'total_tokens': 579}
        self.assertEqual(validate_usage(valid), jarvis_resp.validate_usage(valid))

        invalid_cases = [
            {'input_tokens': -10},
            {'unknown_key': 5},
            {'input_tokens': True},
            'string_usage',
        ]
        for bad in invalid_cases:
            with self.assertRaises(ValueError) as local_err:
                validate_usage(bad)
            with self.assertRaises(ValueError) as jarvis_err:
                jarvis_resp.validate_usage(bad)
            self.assertEqual(str(local_err.exception), str(jarvis_err.exception))

    def test_incomplete_response_parity(self):
        local_limited = IncompleteResponse(output_limited=True, usage={'input_tokens': 10})
        jarvis_limited = jarvis_resp.IncompleteResponse(output_limited=True, usage={'input_tokens': 10})
        self.assertEqual(str(local_limited), str(jarvis_limited))
        self.assertEqual(local_limited.failure, jarvis_limited.failure)
        self.assertEqual(local_limited.usage, jarvis_limited.usage)

    def test_validation_codes_parity(self):
        self.assertEqual(VALIDATION_CODES, jarvis_resp.VALIDATION_CODES)


if __name__ == '__main__':
    unittest.main()
