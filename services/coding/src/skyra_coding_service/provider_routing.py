"""Route one completion through project-approved, ordered model bindings."""

from dataclasses import dataclass
import hashlib
import json
import logging

logger = logging.getLogger(__name__)


class ProvidersUnavailable(ConnectionError):
    """Every eligible account or provider in the approved route failed."""


@dataclass(frozen=True)
class ProviderCandidate:
    binding: object
    account_id: str


def select_verified_candidates(observations):
    """Keep provider priority and rank up to two verified models within each."""
    groups = {}
    for candidate, latency in observations:
        group = groups.setdefault(candidate.binding.provider, [])
        if latency is not None:
            group.append((candidate, latency))

    selected = []
    for group in groups.values():
        models = set()
        for candidate, _ in sorted(group, key=lambda entry: entry[1]):
            model = candidate.binding.model
            if model not in models and len(models) == 2:
                continue
            models.add(model)
            selected.append(candidate)
    return selected


class ProjectAutoProvider:
    """Expose an explicitly approved binding list as a single runtime provider."""

    provider = 'auto'
    model = 'Auto'
    thinking_level = None

    def __init__(self, actor, project, candidates):
        self._scope = (actor, project)
        self._candidates = tuple(candidates)
        if not self._candidates:
            raise ValueError('An approved model route is required')
        models = {}
        identities = []
        for candidate in self._candidates:
            binding = candidate.binding
            binding.check_scope(actor, project)
            models.setdefault(binding.provider, set()).add(binding.model)
            identities.append([binding.binding_sha256, candidate.account_id])
        if any(len(names) > 2 for names in models.values()):
            raise ValueError('Auto supports at most two models per provider')
        self.timeout = max(candidate.binding.timeout for candidate in self._candidates)
        self.max_output_tokens = max(candidate.binding.max_output_tokens for candidate in self._candidates)
        self.binding_sha256 = hashlib.sha256(json.dumps([actor, project, identities]).encode()).hexdigest()

    def check_scope(self, actor, project):
        if (actor, project) != self._scope:
            raise ValueError('Auto route outside owner/project scope')

    def complete(self, system, context, schema):
        return complete_with_failover(self._candidates, *self._scope, system, context, schema)


def complete_with_failover(candidates, actor, project, system, context, schema):
    """Try approved bindings in order, grouping alternate accounts by provider.

    Candidates must come from a standing project policy. A catalog entry alone
    grants no permission to send project content.
    """
    from .online_provider import NvidiaStructuredRequestRejected
    from .responses import IncompleteResponse

    groups = {}
    for candidate in candidates:
        binding = candidate.binding
        groups.setdefault(binding.provider, []).append(candidate)

    output_limit = None
    for group in groups.values():
        unavailable_accounts = set()
        attempted_bindings = set()
        for candidate in group:
            binding = candidate.binding
            if candidate.account_id in unavailable_accounts or binding.binding_id in attempted_bindings:
                continue
            try:
                binding.check_scope(actor, project)
            except ValueError:
                continue
            attempted_bindings.add(binding.binding_id)
            try:
                result = binding.complete(system, context, schema)
                logger.info('Auto provider completed: %s', binding.provider)
                return result
            except NvidiaStructuredRequestRejected:
                # A different provider can serialize the same host schema differently.
                logger.warning('Auto provider rejected request format: %s', binding.provider)
                break
            except IncompleteResponse as error:
                if error.failure != 'provider_output_limit':
                    raise
                output_limit = error
                logger.warning('Auto model reached its output limit: %s', binding.provider)
            except Exception as error:
                status = getattr(error, 'status_code', None) or getattr(error, 'code', None)
                body = getattr(error, 'body', None)
                detail = body.get('error', body) if isinstance(body, dict) else None
                code = detail.get('code') if isinstance(detail, dict) else None
                if binding.provider == 'groq' and status == 400 and code == 'json_validate_failed':
                    logger.warning('Auto provider failed to generate valid JSON: groq')
                    continue
                if status == 413:
                    # Another approved provider may accept a different request size.
                    # Retrying the same payload with another key cannot shrink it.
                    logger.warning('Auto provider rejected payload size: %s', binding.provider)
                    break
                if status in {401, 429}:
                    logger.warning('Auto account unavailable: provider=%s status=%s', binding.provider, status)
                    unavailable_accounts.add(candidate.account_id)
                elif not isinstance(error, (TimeoutError, ConnectionError)) and status not in {500, 502, 503, 504}:
                    logger.warning('Auto provider request failed: provider=%s status=%s', binding.provider, status)
                    raise
                else:
                    logger.warning('Auto provider temporarily unavailable: provider=%s status=%s', binding.provider, status)
    if output_limit is not None:
        raise output_limit from None
    raise ProvidersUnavailable('No approved model route is currently available') from None
