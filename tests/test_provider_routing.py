import unittest
from skyra_coding_service.online_provider import NvidiaStructuredRequestRejected

from skyra_coding_service.provider_routing import (
    ProjectAutoProvider,
    ProviderCandidate,
    ProvidersUnavailable,
    complete_with_failover,
    select_verified_candidates,
)


class HTTPFailure(Exception):
    def __init__(self, status_code):
        self.status_code = status_code


class Binding:
    model = 'model'
    timeout = 30
    max_output_tokens = 4096

    def __init__(self, provider, binding_id, calls, result=None, project='project'):
        self.provider = provider
        self.binding_id = binding_id
        self.binding_sha256 = binding_id
        self.calls = calls
        self.result = result
        self.project = project

    def check_scope(self, actor, project):
        if (actor, project) != ('owner', self.project):
            raise ValueError('Out of scope')

    def complete(self, system, context, schema):
        self.calls.append((self.binding_id, system, context, schema))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class ProviderRoutingTests(unittest.TestCase):
    def test_output_limit_tries_another_model_and_preserves_terminal_reason(self):
        from skyra_coding_service.responses import IncompleteResponse

        calls = []
        limited = IncompleteResponse(output_limited=True)
        primary = ProviderCandidate(Binding('groq', 'first', calls, limited), 'a')
        alternate = ProviderCandidate(Binding('groq', 'second', calls, 'complete'), 'a')
        self.assertEqual(self.route([primary, alternate]), 'complete')
        self.assertEqual([call[0] for call in calls], ['first', 'second'])
        with self.assertRaises(IncompleteResponse) as failure:
            self.route([primary])
        self.assertEqual(failure.exception.failure, 'provider_output_limit')

    def test_groq_json_generation_failure_is_distinct_from_other_bad_requests(self):
        calls = []
        error = HTTPFailure(400)
        primary = ProviderCandidate(Binding('groq', 'first', calls, error), 'a')
        fallback = ProviderCandidate(Binding('gemini', 'next', calls, 'success'), 'b')
        error.body = {'error': {'code': 'json_validate_failed', 'failed_generation': 'private output'}}
        with self.assertLogs('skyra_coding_service.provider_routing', level='WARNING') as log:
            self.assertEqual(self.route([primary, fallback]), 'success')
        self.assertNotIn('private output', '\n'.join(log.output))
        alternate = ProviderCandidate(Binding('groq', 'alternate-model', calls, 'alternate'), 'a')
        self.assertEqual(self.route([primary, alternate, fallback]), 'alternate')
        error.body = {'code': 'invalid_request_error'}
        with self.assertRaises(HTTPFailure):
            self.route([primary, fallback])
        self.assertEqual([call[0] for call in calls], ['first', 'next', 'first', 'alternate-model', 'first'])

    def test_payload_limit_skips_accounts_on_the_rejecting_provider(self):
        calls = []
        result = self.route([
            ProviderCandidate(Binding('groq', 'first', calls, HTTPFailure(413)), 'a'),
            ProviderCandidate(Binding('groq', 'other-account', calls), 'b'),
            ProviderCandidate(Binding('gemini', 'fallback', calls, 'success'), 'c'),
        ])
        self.assertEqual(result, 'success')
        self.assertEqual([call[0] for call in calls], ['first', 'fallback'])

    def test_structured_request_rejection_uses_a_different_provider(self):
        calls = []
        self.assertEqual(self.route([
            ProviderCandidate(Binding('nvidia', 'primary', calls, NvidiaStructuredRequestRejected(400)), 'a'),
            ProviderCandidate(Binding('nvidia', 'alternate-account', calls), 'b'),
            ProviderCandidate(Binding('groq', 'fallback', calls, 'success'), 'c'),
        ]), 'success')
        self.assertEqual([call[0] for call in calls], ['primary', 'fallback'])

    def test_selection_keeps_two_verified_models_and_their_alternate_accounts(self):
        def candidate(provider, model, account):
            binding = Binding(provider, f'{provider}:{model}:{account}', [])
            binding.model = model
            return ProviderCandidate(binding, account)

        slow = candidate('first', 'slow', 'a')
        fast = candidate('first', 'fast', 'a')
        backup = candidate('first', 'fast', 'b')
        medium = candidate('first', 'medium', 'a')
        unverified = candidate('first', 'unverified', 'a')
        next_provider = candidate('next', 'fast', 'a')
        self.assertEqual(select_verified_candidates([
            (slow, 90), (next_provider, 1), (fast, 10), (backup, 10),
            (medium, 50), (unverified, None),
        ]), [fast, backup, medium, next_provider])

    def test_auto_identity_covers_the_ordered_route(self):
        calls = []
        first = ProviderCandidate(Binding('first', 'primary', calls, HTTPFailure(429)), 'a')
        second = ProviderCandidate(Binding('first', 'backup', calls, 'success'), 'b')
        route = ProjectAutoProvider('owner', 'project', [first, second])
        reversed_route = ProjectAutoProvider('owner', 'project', [second, first])
        self.assertNotEqual(route.binding_sha256, reversed_route.binding_sha256)
        with self.assertRaises(ValueError):
            route.check_scope('owner', 'another-project')
        self.assertEqual(route.complete('system', 'checkpoint', {}), 'success')

    def route(self, candidates):
        return complete_with_failover(candidates, 'owner', 'project', 'system', 'checkpoint', {})

    def test_quota_tries_another_account_before_another_provider(self):
        calls = []
        result = self.route([
            ProviderCandidate(Binding('first', 'primary', calls, HTTPFailure(429)), 'a'),
            ProviderCandidate(Binding('next', 'fallback', calls, 'fallback'), 'a'),
            ProviderCandidate(Binding('first', 'same-account', calls), 'a'),
            ProviderCandidate(Binding('first', 'second-account', calls, 'success'), 'b'),
        ])
        self.assertEqual(result, 'success')
        self.assertEqual(calls, [
            ('primary', 'system', 'checkpoint', {}),
            ('second-account', 'system', 'checkpoint', {}),
        ])

    def test_outage_falls_back_and_excludes_out_of_scope_bindings(self):
        calls = []
        result = self.route([
            ProviderCandidate(Binding('first', 'primary', calls, HTTPFailure(503)), 'a'),
            ProviderCandidate(Binding('next', 'other-project', calls, project='other'), 'a'),
            ProviderCandidate(Binding('next', 'fallback', calls, 'success'), 'b'),
        ])
        self.assertEqual(result, 'success')
        self.assertEqual([call[0] for call in calls], ['primary', 'fallback'])

    def test_exhaustion_and_request_rejection_are_distinct(self):
        calls = []
        with self.assertRaises(ProvidersUnavailable):
            self.route([ProviderCandidate(Binding('first', 'primary', calls, TimeoutError()), 'a')])
        with self.assertRaises(HTTPFailure):
            self.route([
                ProviderCandidate(Binding('first', 'primary', calls, HTTPFailure(400)), 'a'),
                ProviderCandidate(Binding('next', 'fallback', calls, 'success'), 'b'),
            ])
        self.assertEqual([call[0] for call in calls], ['primary', 'primary'])
