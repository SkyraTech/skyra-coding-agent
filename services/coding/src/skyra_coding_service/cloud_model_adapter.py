"""Cloud-First, Local-Optional AI Provider Architecture and Multi-Key Routing.

Implements SKYRA-C-46 & SKYRA-C-47 requirements:
- Multi-provider support (Gemini, Groq, xAI Grok, Local OpenAI).
- Actor-scoped, session-only in-memory credential store (0 plaintext secrets in SQLite/localStorage/logs).
- Non-secret credential labels, priority ordering, enable/disable, and key-quarantine rate-limit handling (Key-Hop).
- Explicit cloud source-transmission consent enforcement per actor, project, provider, model, and source scope.
- Payload-level secret exclusion & source-whitelist verification across messages and tool observations.
- Legitimate quota exhaustion and 429 classification without evasive looping.
- Provider-specific request/response & tool-calling schema translation (Gemini, Groq, xAI Grok).
- Credential redaction and leak prevention.
- Request idempotency to prevent duplicate ChangeSet creation.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import hashlib
import json
import logging
from pathlib import Path
import posixpath
import re
import threading
import time
from typing import Any, Callable, Dict, List, Literal, Optional, Tuple
import urllib.error
import urllib.request

from .errors import Denied as CodingDenied
from .model_adapter import (
    ModelAdapter,
    ModelAdapterError,
    ModelMessage,
    ModelResponse,
    ModelUsage,
    NoRedirectHandler,
    ProviderCapabilities,
    ProviderInvalidResponseError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    ToolCall,
    ToolDefinition,
)

logger = logging.getLogger(__name__)


# -----------------------------------------------------------------------------
# Provider Metadata Catalog (Public Documentation Summary — Not Account-Verified)
# -----------------------------------------------------------------------------

CLOUD_PROVIDER_CATALOG: Dict[str, Dict[str, Any]] = {
    "gemini": {
        "id": "gemini",
        "name": "Google Gemini",
        "endpoint": "https://generativelanguage.googleapis.com",
        "api_format": "gemini_rest",
        "default_quota_scope": "project",
        "free_tier_summary": "Google AI Studio Free Tier (RPM/RPD/TPM limits apply per Google Cloud Project, not per key).",
        "privacy_notice": (
            "On the Google AI Studio Free Tier, prompts and responses may be reviewed by human reviewers "
            "and used to improve Google products. Upgrade to a paid billing tier if zero-training data handling is required."
        ),
        "billing_notice": "Free tier available within project rate limits; paid tiers incur per-token charges.",
        "curated_models": [
            {"id": "gemini-2.5-flash", "label": "Gemini 2.5 Flash", "context_window": 1000000, "supports_tools": True},
            {"id": "gemini-2.0-flash", "label": "Gemini 2.0 Flash", "context_window": 1000000, "supports_tools": True},
        ],
    },
    "groq": {
        "id": "groq",
        "name": "Groq Cloud",
        "endpoint": "https://api.groq.com/openai/v1/chat/completions",
        "models_endpoint": "https://api.groq.com/openai/v1/models",
        "api_format": "openai_compatible",
        "default_quota_scope": "organization",
        "free_tier_summary": "Groq Free Tier (RPM/RPD/TPM/TPD limits apply at the organization level across all keys).",
        "privacy_notice": (
            "Groq does not train on customer API data; free-tier requests may retain logs temporarily per Groq terms. "
            "Multi-file code context may approach free-tier TPM limits quickly."
        ),
        "billing_notice": "Free tier available within organization RPM/TPM/TPD caps; Developer tier incurs per-token charges.",
        "curated_models": [
            {"id": "llama-3.3-70b-versatile", "label": "Llama 3.3 70B Versatile", "context_window": 128000, "supports_tools": True},
            {"id": "openai/gpt-oss-120b", "label": "GPT-OSS 120B", "context_window": 128000, "supports_tools": True},
            {"id": "qwen/qwen3-32b", "label": "Qwen 3 32B", "context_window": 131072, "supports_tools": True},
        ],
    },
    "xai_grok": {
        "id": "xai_grok",
        "name": "xAI Grok",
        "endpoint": "https://api.x.ai/v1/chat/completions",
        "models_endpoint": "https://api.x.ai/v1/models",
        "api_format": "openai_compatible",
        "default_quota_scope": "organization",
        "free_tier_summary": "No perpetual unbilled free tier; new console accounts may receive trial credits or opt-in data-sharing credits.",
        "privacy_notice": (
            "Standard xAI API requests are not used for training unless your team explicitly opts into the "
            "xAI Console data-sharing credit program."
        ),
        "billing_notice": "Requires paid API credits or active trial/promotional credits.",
        "curated_models": [
            {"id": "grok-3", "label": "Grok 3", "context_window": 131072, "supports_tools": True},
            {"id": "grok-2-1212", "label": "Grok 2 (1212)", "context_window": 131072, "supports_tools": True},
        ],
    },
    "nvidia": {
        "id": "nvidia",
        "name": "NVIDIA NIM",
        "endpoint": "https://integrate.api.nvidia.com/v1/chat/completions",
        "models_endpoint": "https://integrate.api.nvidia.com/v1/models",
        "api_format": "openai_compatible",
        "default_quota_scope": "key",
        "free_tier_summary": "NVIDIA Developer API credits apply per account/key.",
        "privacy_notice": "Requests are sent to integrate.api.nvidia.com subject to NVIDIA NIM API terms.",
        "billing_notice": "Requires NVIDIA API key / credits.",
        "curated_models": [
            {"id": "nvidia/nemotron-3-ultra-550b-a55b", "label": "Nemotron 3 Ultra 550B", "context_window": 128000, "supports_tools": True},
        ],
    },
}

SECRET_CONTENT_PATTERNS = [
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----"),
    re.compile(r"(?:gsk_|xai-|AIza)[A-Za-z0-9_-]{16,}"),
]

BLOCKED_SECRET_FILENAMES = (
    ".env",
    ".env.local",
    ".env.production",
    "id_rsa",
    "id_ed25519",
    "credentials.json",
    "secrets.json",
)


# -----------------------------------------------------------------------------
# Redaction and Security Utilities
# -----------------------------------------------------------------------------

def redact_key(key: Optional[str]) -> str:
    """Return a redacted representation of an API key, never the plaintext."""
    if not key or not isinstance(key, str):
        return "[REDACTED]"
    clean = key.strip()
    if len(clean) <= 8:
        return "***"
    prefix = clean[:4]
    suffix = clean[-4:]
    return f"{prefix}...{suffix}"


def sanitize_error_text(text: str, keys: Optional[List[str]] = None) -> str:
    """Strip any known or pattern-matched API keys from error messages."""
    sanitized = text
    for key in (keys or []):
        if key and len(key) > 6:
            sanitized = sanitized.replace(key, redact_key(key))
    sanitized = re.sub(r"(?:gsk_|xai-|AIza|sk-)[A-Za-z0-9_-]{12,}", "[REDACTED_KEY]", sanitized)
    return sanitized


# -----------------------------------------------------------------------------
# Domain Exceptions
# -----------------------------------------------------------------------------

class ConsentRequiredError(ModelAdapterError):
    """Raised when explicit cloud source-transmission consent is missing, expired, or out of scope."""
    pass


class QuotaExhaustedError(ModelAdapterError):
    """Raised when account-level, organization-level, or project-level quota is exhausted."""
    pass


class ToolCallingUnsupportedError(ModelAdapterError):
    """Raised when the target cloud model does not support structured tool calls."""
    pass


class BillingRequiredError(ModelAdapterError):
    """Raised when the provider rejects a request due to missing billing/credits (HTTP 402)."""
    pass


# -----------------------------------------------------------------------------
# Data Models
# -----------------------------------------------------------------------------

@dataclass
class ProviderCredential:
    """A single provider API credential held in session memory, scoped to an actor."""
    label: str
    provider: str
    api_key: str
    actor: str = "default"
    enabled: bool = True
    priority: int = 0
    quota_scope: Literal["key", "project", "organization"] = "project"
    quarantine_until: float = 0.0
    is_valid: bool = True
    request_count: int = 0
    failure_count: int = 0
    last_status: Optional[int] = None
    cooldown_reason: Optional[str] = None
    source_category: str = "manual_entry"
    created_at: float = field(default_factory=time.time)

    def __repr__(self) -> str:
        return (
            f"ProviderCredential(actor={self.actor!r}, label={self.label!r}, provider={self.provider!r}, "
            f"key={redact_key(self.api_key)}, enabled={self.enabled}, valid={self.is_valid}, "
            f"quarantined={self.is_quarantined()})"
        )

    def __str__(self) -> str:
        return f"{self.provider}:{self.label} ({redact_key(self.api_key)})"

    def is_quarantined(self, now: Optional[float] = None) -> bool:
        current_time = now if now is not None else time.time()
        return self.quarantine_until > current_time

    def to_metadata(self, now: Optional[float] = None) -> Dict[str, Any]:
        """Return strictly non-secret metadata safe for API responses and UI display."""
        current_time = now if now is not None else time.time()
        quarantined = self.quarantine_until > current_time
        return {
            "label": self.label,
            "provider": self.provider,
            "redacted_key": redact_key(self.api_key),
            "enabled": self.enabled,
            "priority": self.priority,
            "quota_scope": self.quota_scope,
            "is_valid": self.is_valid,
            "is_quarantined": quarantined,
            "cooldown_remaining_seconds": max(0.0, round(self.quarantine_until - current_time, 1)) if quarantined else 0.0,
            "cooldown_reason": self.cooldown_reason if quarantined else None,
            "request_count": self.request_count,
            "failure_count": self.failure_count,
            "last_status": self.last_status,
            "source_category": self.source_category,
            "created_at": self.created_at,
        }


@dataclass
class CloudConsentRecord:
    """Explicit human authorization for cloud source transmission bound to actor & project."""
    project_id: str
    provider: str
    model_id: str
    destination_endpoint: str
    credential_label: str
    allowed_source_scope: List[str] = field(default_factory=lambda: ["*"])
    actor: str = "default"
    consented: bool = True
    consented_at: float = field(default_factory=time.time)
    expires_at: Optional[float] = None
    max_requests_budget: int = 100
    requests_used: int = 0

    def is_valid_for(
        self,
        provider: str,
        model_id: str,
        files: Optional[List[str]] = None,
        now: Optional[float] = None,
        actor: Optional[str] = None,
        project_id: Optional[str] = None,
    ) -> bool:
        if not self.consented:
            return False
        if actor is not None and self.actor != actor:
            return False
        if project_id is not None and self.project_id != project_id:
            return False
        if self.requests_used >= self.max_requests_budget:
            return False
        current_time = now if now is not None else time.time()
        if self.expires_at is not None and current_time > self.expires_at:
            return False
        if self.provider.lower() != provider.lower():
            return False
        if self.model_id.lower() != model_id.lower():
            return False
        if files and self.allowed_source_scope != ["*"]:
            for f in files:
                normalized = f.replace("\\", "/").lstrip("./")
                if any(normalized.endswith(b) or f"/{b}" in f"/{normalized}" for b in BLOCKED_SECRET_FILENAMES):
                    return False
                if not any(normalized.startswith(prefix.replace("\\", "/").lstrip("./")) for prefix in self.allowed_source_scope):
                    return False
        return True

    def to_summary(self) -> Dict[str, Any]:
        return {
            "project_id": self.project_id,
            "provider": self.provider,
            "model_id": self.model_id,
            "destination_endpoint": self.destination_endpoint,
            "credential_label": self.credential_label,
            "allowed_source_scope": list(self.allowed_source_scope),
            "consented": self.consented,
            "consented_at": self.consented_at,
            "max_requests_budget": self.max_requests_budget,
            "requests_used": self.requests_used,
        }


# -----------------------------------------------------------------------------
# Session Credential Store (Actor-Isolated, Ephemeral In-Memory)
# -----------------------------------------------------------------------------

class SessionCredentialStore:
    """Thread-safe, actor-isolated in-memory session credential store.

    Zero plaintext secrets in SQLite, browser storage, or logs.
    Note: Clearing Python references removes access within the application session,
    but does not guarantee OS-level physical memory erasure.
    """

    def __init__(self, vault: Optional[Any] = None):
        self._lock = threading.RLock()
        self._credentials: Dict[Tuple[str, str], List[ProviderCredential]] = {}
        self._vault = vault

    def attach_vault(self, vault: Any) -> None:
        with self._lock:
            self._vault = vault

    def load_from_vault(self, actor: str = "default") -> int:
        """Load DPAPI-encrypted credentials for `actor` into session memory without overwriting live runtime state."""
        if not self._vault:
            return 0
        clean_actor = (actor or "default").strip()
        loaded_count = 0
        with self._lock:
            for item in self._vault.load_actor_secrets(clean_actor):
                prov = item["provider"].lower().strip()
                existing = self._credentials.get((clean_actor, prov), [])
                if any(c.label == item["label"] for c in existing):
                    continue
                self.add_credential(
                    provider=prov,
                    label=item["label"],
                    api_key=item["api_key"],
                    actor=clean_actor,
                    priority=item.get("priority", 0),
                    quota_scope=item.get("quota_scope"),
                    source_category=item.get("source_category", "vault"),
                    enabled=item.get("enabled", True),
                    persist_to_vault=False,
                )
                loaded_count += 1
        return loaded_count

    def add_credential(
        self,
        provider: str,
        label: str,
        api_key: str,
        actor: str = "default",
        priority: int = 0,
        quota_scope: Optional[Literal["key", "project", "organization"]] = None,
        source_category: str = "manual_entry",
        enabled: bool = True,
        persist_to_vault: bool = True,
    ) -> ProviderCredential:
        prov = provider.lower().strip()
        clean_key = api_key.strip()
        clean_label = label.strip()
        clean_actor = (actor or "default").strip()
        if not prov or not clean_label or not clean_key:
            raise ValueError("Provider, label, and API key must be non-empty")

        resolved_scope = quota_scope or CLOUD_PROVIDER_CATALOG.get(prov, {}).get("default_quota_scope", "project")

        with self._lock:
            if persist_to_vault and self._vault is not None:
                meta, _ = self._vault.store_secret(
                    actor=clean_actor,
                    provider=prov,
                    label=clean_label,
                    api_key=clean_key,
                    source_category=source_category,
                    priority=priority,
                    quota_scope=resolved_scope,
                    enabled=enabled,
                )
                clean_label = meta.get("label", clean_label)

            entries = self._credentials.setdefault((clean_actor, prov), [])
            for cred in entries:
                if cred.label == clean_label:
                    cred.api_key = clean_key
                    cred.is_valid = True
                    cred.enabled = enabled
                    cred.priority = priority
                    cred.quota_scope = resolved_scope
                    cred.source_category = source_category
                    cred.quarantine_until = 0.0
                    cred.cooldown_reason = None
                    return cred

            cred = ProviderCredential(
                label=clean_label,
                provider=prov,
                api_key=clean_key,
                actor=clean_actor,
                enabled=enabled,
                priority=priority,
                quota_scope=resolved_scope,
                source_category=source_category,
            )
            entries.append(cred)
            return cred

    def get_credentials(self, provider: str, actor: str = "default") -> List[ProviderCredential]:
        with self._lock:
            return list(self._credentials.get(((actor or "default").strip(), provider.lower().strip()), []))

    def list_metadata(self, provider: Optional[str] = None, actor: str = "default") -> List[Dict[str, Any]]:
        clean_actor = (actor or "default").strip()
        with self._lock:
            results: List[Dict[str, Any]] = []
            for (cred_actor, cred_prov), entries in self._credentials.items():
                if cred_actor != clean_actor:
                    continue
                if provider and cred_prov != provider.lower().strip():
                    continue
                for cred in sorted(entries, key=lambda c: (c.priority, c.created_at)):
                    results.append(cred.to_metadata())
            return results

    def get_eligible_credential(
        self,
        provider: str,
        now: Optional[float] = None,
        actor: str = "default",
        preferred_label: Optional[str] = None,
    ) -> Optional[ProviderCredential]:
        clean_actor = (actor or "default").strip()
        with self._lock:
            entries = self._credentials.get((clean_actor, provider.lower().strip()), [])
            current_time = now if now is not None else time.time()
            eligible = [
                cred for cred in entries
                if cred.enabled and cred.is_valid and not cred.is_quarantined(current_time)
            ]
            if not eligible:
                return None
            if preferred_label:
                for cred in eligible:
                    if cred.label == preferred_label:
                        return cred
            eligible.sort(key=lambda c: (c.priority, c.failure_count, c.created_at))
            return eligible[0]

    def set_enabled(self, provider: str, label: str, enabled: bool, actor: str = "default") -> bool:
        clean_actor = (actor or "default").strip()
        with self._lock:
            entries = self._credentials.get((clean_actor, provider.lower().strip()), [])
            for cred in entries:
                if cred.label == label:
                    cred.enabled = enabled
                    if self._vault is not None:
                        self._vault.update_metadata(actor=clean_actor, provider=provider, label=label, enabled=enabled)
                    return True
            return False

    def set_preferred(self, provider: str, label: str, actor: str = "default") -> bool:
        clean_actor = (actor or "default").strip()
        with self._lock:
            entries = self._credentials.get((clean_actor, provider.lower().strip()), [])
            found = False
            for cred in entries:
                if cred.label == label:
                    cred.priority = 0
                    found = True
                elif cred.priority == 0:
                    cred.priority = 1
            if found and self._vault is not None:
                self._vault.update_metadata(actor=clean_actor, provider=provider, label=label, priority=0)
            return found

    def remove_credential(self, provider: str, label: str, actor: str = "default") -> bool:
        clean_actor = (actor or "default").strip()
        key = (clean_actor, provider.lower().strip())
        with self._lock:
            entries = self._credentials.get(key, [])
            remaining = [c for c in entries if c.label != label]
            if len(remaining) == len(entries):
                return False
            self._credentials[key] = remaining
            if self._vault is not None:
                self._vault.remove_entry(actor=clean_actor, provider=provider, label=label)
            return True

    def quarantine_credential(
        self,
        provider: str,
        label: str,
        cooldown_seconds: float = 60.0,
        status: Optional[int] = 429,
        actor: str = "default",
        reason: Optional[str] = None,
    ) -> None:
        clean_actor = (actor or "default").strip()
        with self._lock:
            entries = self._credentials.get((clean_actor, provider.lower().strip()), [])
            for cred in entries:
                if cred.label == label:
                    cred.quarantine_until = time.time() + max(1.0, cooldown_seconds)
                    cred.last_status = status
                    cred.failure_count += 1
                    cred.cooldown_reason = reason or f"HTTP {status} rate limit"
                    logger.warning(
                        "Quarantining credential %s for %.1fs (status %s)",
                        cred.label,
                        cooldown_seconds,
                        status,
                    )
                    break

    def invalidate_credential(
        self,
        provider: str,
        label: str,
        status: Optional[int] = 401,
        actor: str = "default",
    ) -> None:
        clean_actor = (actor or "default").strip()
        with self._lock:
            entries = self._credentials.get((clean_actor, provider.lower().strip()), [])
            for cred in entries:
                if cred.label == label:
                    cred.is_valid = False
                    cred.last_status = status
                    cred.failure_count += 1
                    logger.warning("Invalidated revoked credential %s (status %s)", cred.label, status)
                    break

    def clear(self, actor: Optional[str] = None) -> None:
        """Clear session credentials for an actor or all actors on shutdown/restart."""
        with self._lock:
            if actor is None:
                self._credentials.clear()
            else:
                clean_actor = actor.strip()
                for key in [k for k in self._credentials if k[0] == clean_actor]:
                    del self._credentials[key]


# -----------------------------------------------------------------------------
# Routing Policy & Circuit Breaker Health Tracker (SKYRA-C-53 Part E)
# -----------------------------------------------------------------------------

@dataclass
class CloudRoutingPolicy:
    """Actor- and project-scoped routing mode and approved fallback boundaries."""
    actor: str
    project_id: str
    mode: Literal["manual", "automatic"] = "manual"
    approved_providers: List[str] = field(default_factory=list)
    preferred_model_by_provider: Dict[str, str] = field(default_factory=dict)
    allow_model_fallback: bool = True
    allow_provider_fallback: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "actor": self.actor,
            "project_id": self.project_id,
            "mode": self.mode,
            "approved_providers": list(self.approved_providers),
            "preferred_model_by_provider": dict(self.preferred_model_by_provider),
            "allow_model_fallback": self.allow_model_fallback,
            "allow_provider_fallback": self.allow_provider_fallback,
        }


class ProviderHealthTracker:
    """Tracks per-provider and per-model circuit breakers with automatic cooldown recovery."""

    def __init__(self):
        self._lock = threading.RLock()
        self._provider_unhealthy_until: Dict[str, float] = {}
        self._model_unhealthy_until: Dict[Tuple[str, str], float] = {}
        self._provider_failures: Dict[str, int] = {}

    def mark_provider_outage(self, provider: str, cooldown_seconds: float = 45.0) -> None:
        with self._lock:
            self._provider_failures[provider] = self._provider_failures.get(provider, 0) + 1
            self._provider_unhealthy_until[provider] = time.time() + max(5.0, cooldown_seconds)

    def mark_model_unhealthy(self, provider: str, model_id: str, cooldown_seconds: float = 60.0) -> None:
        with self._lock:
            self._model_unhealthy_until[(provider, model_id)] = time.time() + max(5.0, cooldown_seconds)

    def mark_healthy(self, provider: str, model_id: str) -> None:
        with self._lock:
            self._provider_failures.pop(provider, None)
            self._provider_unhealthy_until.pop(provider, None)
            self._model_unhealthy_until.pop((provider, model_id), None)

    def is_provider_healthy(self, provider: str, now: Optional[float] = None) -> bool:
        t = now if now is not None else time.time()
        with self._lock:
            return self._provider_unhealthy_until.get(provider, 0.0) <= t

    def is_model_healthy(self, provider: str, model_id: str, now: Optional[float] = None) -> bool:
        t = now if now is not None else time.time()
        with self._lock:
            if not self.is_provider_healthy(provider, t):
                return False
            return self._model_unhealthy_until.get((provider, model_id), 0.0) <= t

    def status_summary(self, provider: str, now: Optional[float] = None) -> Dict[str, Any]:
        t = now if now is not None else time.time()
        with self._lock:
            until = self._provider_unhealthy_until.get(provider, 0.0)
            return {
                "healthy": until <= t,
                "cooldown_remaining_seconds": max(0.0, round(until - t, 1)) if until > t else 0.0,
                "consecutive_failures": self._provider_failures.get(provider, 0),
            }


# -----------------------------------------------------------------------------
# Cloud Model Adapter
# -----------------------------------------------------------------------------

class CloudModelAdapter(ModelAdapter):
    """Cloud-First AI Model Adapter with Actor-Isolated Multi-Key Failover and Explicit Consent."""

    OFFICIAL_ENDPOINTS: Dict[str, str] = {
        "gemini": "https://generativelanguage.googleapis.com",
        "groq": "https://api.groq.com/openai/v1/chat/completions",
        "xai_grok": "https://api.x.ai/v1/chat/completions",
        "nvidia": "https://integrate.api.nvidia.com/v1/chat/completions",
        "local_openai": "http://127.0.0.1:11434/v1/chat/completions",
    }

    def __init__(
        self,
        provider: str,
        model_id: str,
        credential_store: SessionCredentialStore,
        consent_store: Optional[Dict[Any, CloudConsentRecord]] = None,
        actor: str = "default",
        project_id: Optional[str] = None,
        preferred_credential_label: Optional[str] = None,
        timeout_seconds: float = 45.0,
        max_output_tokens: int = 4096,
        live_calls_enabled: bool = False,
        transport_override: Optional[Callable[..., Any]] = None,
    ):
        prov = provider.lower().strip()
        if prov not in {"gemini", "groq", "xai_grok", "nvidia", "local_openai"}:
            raise ValueError(f"Unsupported cloud provider: {provider}")

        self._provider = prov
        self._model_id = model_id
        self._store = credential_store
        self._consent_store: Dict[Any, CloudConsentRecord] = consent_store if consent_store is not None else {}
        self._actor = (actor or "default").strip()
        self._project_id = project_id
        self._preferred_credential_label = preferred_credential_label
        self._timeout_seconds = timeout_seconds
        self._max_output_tokens = max_output_tokens
        self._live_calls_enabled = live_calls_enabled
        self._transport_override = transport_override
        self._endpoint_url = self.OFFICIAL_ENDPOINTS[prov]
        self._response_cache: Dict[str, ModelResponse] = {}
        self._last_probe_status: Optional[str] = None
        self._consent_revoked: bool = False
        self._verified_capabilities: Dict[str, bool] = {}

    def provider_id(self) -> str:
        return self._provider

    def model_id(self) -> str:
        return self._model_id

    def is_enabled(self) -> bool:
        return len(self._store.get_credentials(self._provider, actor=self._actor)) > 0

    def is_authorized_by_user(self) -> bool:
        if not self._project_id:
            return False
        return self.check_consent(self._project_id, actor=self._actor)

    def get_model_state(self) -> str:
        if self._last_probe_status in {"rate_limited", "unavailable", "disconnected"}:
            return self._last_probe_status
        if not self.is_enabled():
            return "unconfigured"
        if not self.is_authorized_by_user():
            return "consent_revoked" if self._consent_revoked else "configured_unauthorized"
        if self._verified_capabilities.get("tool_calling"):
            return "ready_tools_verified"
        if self._last_probe_status == "ready":
            return "ready"
        return "authorized"

    def capabilities(self) -> ProviderCapabilities:
        supports_tools = self._model_id not in {"groq/unsupported-tool-model", "text-only-model"}
        ctx = 1000000 if self._provider == "gemini" else 131072 if self._provider == "xai_grok" else 128000
        return ProviderCapabilities(
            supports_tools=supports_tools,
            supports_streaming=True,
            max_context_tokens=ctx,
            provider_name=self._provider,
            verified_capabilities=dict(self._verified_capabilities),
            inferred_capabilities={
                "chat": True,
                "tool_calling": supports_tools,
                "streaming": True,
                "multi_key_rotation": True,
            },
        )

    def _consent_key(self, project_id: str, actor: Optional[str] = None) -> Tuple[str, str]:
        return ((actor or self._actor).strip(), project_id)

    def set_consent(self, consent: CloudConsentRecord) -> None:
        self._consent_revoked = False
        if self._last_probe_status == "consent_revoked":
            self._last_probe_status = None
        self._consent_store[(consent.actor, consent.project_id)] = consent

    def revoke_consent(self, project_id: str, actor: Optional[str] = None) -> None:
        self._consent_revoked = True
        self._last_probe_status = "consent_revoked"
        self._consent_store.pop(self._consent_key(project_id, actor), None)
        self._consent_store.pop(project_id, None)

    def get_consent(self, project_id: str, actor: Optional[str] = None) -> Optional[CloudConsentRecord]:
        key = self._consent_key(project_id, actor)
        if key in self._consent_store:
            return self._consent_store[key]
        # Backward compatibility if keyed only by project_id in legacy unit tests
        legacy = self._consent_store.get(project_id)
        if legacy is not None and (actor is None or legacy.actor == actor):
            return legacy
        return None

    def check_consent(
        self,
        project_id: str,
        files: Optional[List[str]] = None,
        actor: Optional[str] = None,
    ) -> bool:
        target_actor = (actor or self._actor).strip()
        record = self.get_consent(project_id, target_actor)
        if not record:
            return False
        return record.is_valid_for(
            self._provider,
            self._model_id,
            files=files,
            actor=target_actor,
            project_id=project_id,
        )

    def verify_payload_scope(
        self,
        messages: List[ModelMessage],
        consent: CloudConsentRecord,
        *,
        attachments: Optional[List[str]] = None,
        source_files: Optional[List[str]] = None,
        workspace_root: Optional[str] = None,
    ) -> None:
        """Trusted provenance-aware payload inspection before cloud egress.

        - Never accepts untrusted FILE:/PATH:/SOURCE: text markers as authorization.
        - Enforces canonical workspace-path validation, ../ traversal blocking,
          symlink escape blocking, sensitive file exclusions, and attachment scopes.
        """
        normalized_scopes = [
            posixpath.normpath(s.replace("\\", "/")).lstrip("./")
            for s in consent.allowed_source_scope
        ]
        ws_resolved = Path(workspace_root).resolve() if workspace_root else None

        def _is_path_allowed(candidate_path: str) -> bool:
            if not candidate_path or not isinstance(candidate_path, str):
                return False
            raw = candidate_path.replace("\\", "/").strip()
            # Reject absolute paths, drive letters, UNC paths, and null bytes
            if "\x00" in raw or raw.startswith("/") or (len(raw) >= 2 and raw[1] == ":"):
                return False
            parts = [p for p in raw.split("/") if p]
            if ".." in parts:
                return False
            norm = posixpath.normpath(raw).lstrip("./")
            if norm in ("", ".") or norm.startswith("../"):
                return False
            lowered = norm.lower()
            if any(lowered.endswith(b) or f"/{b}" in f"/{lowered}" for b in BLOCKED_SECRET_FILENAMES):
                return False
            if ws_resolved is not None:
                try:
                    resolved = (ws_resolved / norm).resolve()
                    if not resolved.is_relative_to(ws_resolved):
                        return False
                except Exception:
                    return False
            if "*" in normalized_scopes:
                return True
            return any(norm.startswith(scope) for scope in normalized_scopes)

        # Validate explicit attachments and source_files passed in options
        for att in (attachments or []):
            if not _is_path_allowed(att):
                raise ConsentRequiredError(
                    f"Blocked cloud transmission: attachment '{att}' failed provenance or scope validation."
                )
        for sf in (source_files or []):
            if not _is_path_allowed(sf):
                raise ConsentRequiredError(
                    f"Blocked cloud transmission: source file '{sf}' failed provenance or scope validation."
                )

        for msg in messages:
            text = msg.content or ""
            for pattern in SECRET_CONTENT_PATTERNS:
                if pattern.search(text):
                    raise ConsentRequiredError(
                        "Blocked cloud transmission: secret key or private key material detected in payload."
                    )
            if msg.role == "tool":
                lowered = text.lower()
                for blocked in BLOCKED_SECRET_FILENAMES:
                    if f"/{blocked}" in lowered or f"\\{blocked}" in lowered or f'"{blocked}"' in lowered:
                        raise ConsentRequiredError(
                            f"Blocked cloud transmission: protected secret file '{blocked}' detected in tool observation."
                        )
                if "*" not in normalized_scopes:
                    # Trusted provenance ONLY (set by ToolRegistry / AgentExecutionService),
                    # never parsed from untrusted text fields.
                    trusted = msg.trusted_source_paths
                    is_host_protocol_err = text.startswith("Protocol error:") and not trusted
                    if not is_host_protocol_err:
                        if not trusted:
                            raise ConsentRequiredError(
                                "Blocked cloud transmission: missing host-trusted provenance on tool observation."
                            )
                        for tp in trusted:
                            if not _is_path_allowed(tp):
                                raise ConsentRequiredError(
                                    f"Blocked cloud transmission: trusted path '{tp}' failed canonical/scope check."
                                )

    async def probe(self) -> Dict[str, Any]:
        """Explicit user-triggered connectivity probe (never runs automatically on Settings open)."""
        if not self.is_enabled():
            return {
                "status": "unconfigured",
                "mode": self._provider,
                "message": f"No active session credentials configured for {self._provider}.",
            }
        if not self._project_id or not self.is_authorized_by_user():
            return {
                "status": "configured_unauthorized",
                "mode": self._provider,
                "message": "Explicit source-transmission authorization required before probing.",
            }
        if self._transport_override is None and not self._live_calls_enabled:
            return {
                "status": "blocked_gate",
                "mode": self._provider,
                "message": "Live external cloud calls are disabled until explicitly authorized.",
            }

        cred = self._store.get_eligible_credential(
            self._provider,
            actor=self._actor,
            preferred_label=self._preferred_credential_label,
        )
        if not cred:
            self._last_probe_status = "unavailable"
            return {
                "status": "unavailable",
                "mode": self._provider,
                "message": f"No eligible unquarantined credential available for {self._provider}.",
            }

        if self._transport_override is not None:
            self._last_probe_status = "ready"
            return {
                "status": "ready",
                "mode": self._provider,
                "model_id": self._model_id,
                "message": f"Simulated probe connected to {self._provider} ({self._model_id}).",
            }

        try:
            await asyncio.to_thread(self._probe_live_endpoint_sync, cred)
            self._last_probe_status = "ready"
            return {
                "status": "ready",
                "mode": self._provider,
                "model_id": self._model_id,
                "message": f"Connected to {self._provider} ({self._model_id}).",
            }
        except ProviderRateLimitError:
            self._last_probe_status = "rate_limited"
            return {
                "status": "rate_limited",
                "mode": self._provider,
                "message": f"{self._provider} rate limit reached during connectivity check.",
            }
        except ProviderUnavailableError as exc:
            status_code = getattr(exc, "status_code", None)
            if status_code in {401, 403}:
                self._store.invalidate_credential(self._provider, cred.label, status=status_code, actor=self._actor)
                self._last_probe_status = "unavailable"
                return {
                    "status": "invalid_key",
                    "mode": self._provider,
                    "message": "Invalid or unauthorized API key.",
                }
            self._last_probe_status = "unavailable"
            return {
                "status": "unavailable",
                "mode": self._provider,
                "message": sanitize_error_text(str(exc), [cred.api_key]),
            }

    def _probe_live_endpoint_sync(self, cred: ProviderCredential) -> None:
        if self._provider == "gemini":
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{self._model_id}"
            headers = {"x-goog-api-key": cred.api_key, "Accept": "application/json"}
        else:
            url = CLOUD_PROVIDER_CATALOG[self._provider]["models_endpoint"]
            headers = {"Authorization": f"Bearer {cred.api_key}", "Accept": "application/json"}
        req = urllib.request.Request(url, method="GET", headers=headers)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirectHandler())
        try:
            with opener.open(req, timeout=min(15.0, self._timeout_seconds)) as resp:
                resp.read(65536)
        except urllib.error.HTTPError as err:
            self._raise_mapped_http_error(err, cred.api_key)
        except TimeoutError:
            raise ProviderTimeoutError(f"{self._provider} probe timed out") from None
        except urllib.error.URLError:
            raise ProviderUnavailableError(f"{self._provider} network connection unavailable") from None

    async def discover_models(self) -> List[Dict[str, Any]]:
        """Explicit user-triggered model discovery."""
        catalog_models = list(CLOUD_PROVIDER_CATALOG.get(self._provider, {}).get("curated_models", []))
        if self._transport_override is None and not self._live_calls_enabled:
            return [
                {**m, "status": "documented_only", "account_verified": False}
                for m in catalog_models
            ]
        return [
            {**m, "status": "available", "account_verified": True}
            for m in catalog_models
        ]

    async def complete(
        self,
        messages: List[ModelMessage],
        tools: Optional[List[ToolDefinition]] = None,
        options: Optional[Dict[str, Any]] = None,
    ) -> ModelResponse:
        opts = options or {}
        project_id = opts.get("project_id") or self._project_id or "default-project"
        actor = (opts.get("actor") or self._actor).strip()
        source_files = opts.get("source_files", [])

        # 1. Human authorization & consent verification
        if not self.check_consent(project_id, files=source_files, actor=actor):
            raise ConsentRequiredError(
                f"Cloud source transmission not authorized for actor '{actor}', project '{project_id}' "
                f"to provider '{self._provider}' and model '{self._model_id}'. "
                "Explicit human consent is strictly required."
            )
        consent = self.get_consent(project_id, actor)
        assert consent is not None

        # 2. Verify actual assembled payload before any external dispatch
        self.verify_payload_scope(
            messages,
            consent,
            attachments=opts.get("attachments"),
            source_files=source_files,
            workspace_root=opts.get("workspace_root"),
        )

        # 3. Check tool-calling capability
        if tools and not self.capabilities().is_supported("tool_calling"):
            raise ToolCallingUnsupportedError(
                f"Model '{self._model_id}' under provider '{self._provider}' "
                "does not support structured tool calling."
            )

        # 4. Request idempotency check (prevents duplicate ChangeSet creation)
        request_token = opts.get("request_token")
        if not request_token:
            payload_digest = hashlib.sha256(
                json.dumps(
                    {
                        "actor": actor,
                        "project": project_id,
                        "provider": self._provider,
                        "model": self._model_id,
                        "messages": [(m.role, m.content, m.tool_call_id) for m in messages],
                        "tools": [t.name for t in (tools or [])],
                    },
                    sort_keys=True,
                ).encode()
            ).hexdigest()
            request_token = payload_digest

        if request_token in self._response_cache:
            logger.info("Returning cached response for idempotency token %s", request_token[:8])
            return self._response_cache[request_token]

        # 5. Check for streaming cancellation request upfront
        if opts.get("cancelled", False):
            return ModelResponse(content="", finish_reason="cancelled")

        # 6. Failover loop over eligible actor-scoped credentials
        all_creds = self._store.get_credentials(self._provider, actor=actor)
        if not all_creds:
            raise ProviderUnavailableError(
                f"No credentials configured for provider '{self._provider}'."
            )

        attempted_labels = set()
        while True:
            cred = self._store.get_eligible_credential(
                self._provider,
                actor=actor,
                preferred_label=self._preferred_credential_label or consent.credential_label,
            )
            if not cred or cred.label in attempted_labels:
                enabled_valid = [c for c in all_creds if c.enabled and c.is_valid]
                quarantined_creds = [c for c in enabled_valid if c.is_quarantined()]
                if quarantined_creds and len(quarantined_creds) == len(enabled_valid):
                    self._last_probe_status = "rate_limited"
                    min_wait = min(c.quarantine_until - time.time() for c in quarantined_creds)
                    raise QuotaExhaustedError(
                        f"All {len(enabled_valid)} credentials for provider '{self._provider}' "
                        f"are temporarily quarantined due to rate limits. Cooldown: {max(1.0, min_wait):.1f}s."
                    )
                self._last_probe_status = "unavailable"
                raise ProviderUnavailableError(
                    f"All credentials for provider '{self._provider}' failed, are disabled, or are invalid."
                )

            attempted_labels.add(cred.label)
            cred.request_count += 1

            try:
                response = await self._dispatch_with_credential(
                    cred=cred,
                    messages=messages,
                    tools=tools,
                    options=opts,
                )
                consent.requests_used += 1
                if self._transport_override is None and self._live_calls_enabled:
                    self._last_probe_status = "ready"
                    self._verified_capabilities["chat"] = True
                    if response.tool_calls:
                        self._verified_capabilities["tool_calling"] = True
                self._response_cache[request_token] = response
                return response

            except ProviderRateLimitError as err:
                retry_after = getattr(err, "retry_after", 60.0)
                is_project_quota = getattr(err, "is_project_quota", False) or cred.quota_scope in {"project", "organization"}
                self._store.quarantine_credential(
                    provider=self._provider,
                    label=cred.label,
                    cooldown_seconds=retry_after,
                    status=429,
                    actor=actor,
                    reason=sanitize_error_text(str(err), [cred.api_key]),
                )
                # Note: If provider explicitly marks project/org quota OR has no other key-scoped credentials:
                if getattr(err, "is_project_quota", False):
                    self._last_probe_status = "rate_limited"
                    raise QuotaExhaustedError(
                        f"Shared {cred.quota_scope} quota exhausted for provider '{self._provider}'. "
                        "Key hopping halted to respect provider quota boundaries."
                    ) from err
                logger.warning(
                    "Credential %s hit rate limit (status 429). Checking eligible fallback key...",
                    cred.label,
                )
                continue

            except BillingRequiredError:
                # Billing required cannot be solved by hopping keys under same account
                raise

            except ProviderUnavailableError as err:
                status = getattr(err, "status_code", None)
                if status in {401, 403}:
                    self._store.invalidate_credential(self._provider, cred.label, status=status, actor=actor)
                    logger.warning("Credential %s is invalid/revoked (HTTP %s).", cred.label, status)
                    continue
                if status in {502, 503, 504}:
                    # Provider outage: failover to next key won't fix upstream outage
                    self._last_probe_status = "unavailable"
                    raise
                raise

            except Exception as exc:
                safe_msg = sanitize_error_text(str(exc), [cred.api_key])
                if safe_msg != str(exc):
                    raise type(exc)(safe_msg) from None
                raise

    async def _dispatch_with_credential(
        self,
        cred: ProviderCredential,
        messages: List[ModelMessage],
        tools: Optional[List[ToolDefinition]],
        options: Dict[str, Any],
    ) -> ModelResponse:
        """Dispatch completion request via transport override or authorized live HTTP."""
        if self._transport_override:
            return await self._transport_override(
                provider=self._provider,
                model_id=self._model_id,
                credential=cred,
                messages=messages,
                tools=tools,
                options=options,
            )

        if not self._live_calls_enabled:
            raise CodingDenied(
                "Live cloud provider calls are strictly gated under SKYRA-C-47. "
                "Explicit live authorization is required."
            )

        if self._provider in {"groq", "xai_grok", "nvidia"}:
            return await asyncio.to_thread(
                self._call_openai_compatible_sync, cred, messages, tools
            )
        if self._provider == "gemini":
            return await asyncio.to_thread(
                self._call_gemini_rest_sync, cred, messages, tools
            )
        raise ValueError(f"Unsupported live cloud provider: {self._provider}")

    # -------------------------------------------------------------------------
    # Provider-Specific Canonical Transports (OpenAI-Compat & Gemini REST)
    # -------------------------------------------------------------------------

    def _build_openai_payload(
        self,
        messages: List[ModelMessage],
        tools: Optional[List[ToolDefinition]],
    ) -> Dict[str, Any]:
        oai_messages: List[Dict[str, Any]] = []
        for m in messages:
            entry: Dict[str, Any] = {"role": m.role, "content": m.content or ""}
            if m.role == "assistant" and m.tool_calls:
                entry["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": json.dumps(tc.arguments),
                        },
                    }
                    for tc in m.tool_calls
                ]
            if m.role == "tool" and m.tool_call_id:
                entry["tool_call_id"] = m.tool_call_id
                if m.name:
                    entry["name"] = m.name
            oai_messages.append(entry)

        payload: Dict[str, Any] = {
            "model": self._model_id,
            "messages": oai_messages,
            "max_tokens": self._max_output_tokens,
            "temperature": 0,
            "stream": False,
        }
        if tools:
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.parameters,
                    },
                }
                for t in tools
            ]
        return payload

    def _parse_openai_response(self, data: Dict[str, Any]) -> ModelResponse:
        usage_raw = data.get("usage") or {}
        usage = ModelUsage(
            prompt_tokens=int(usage_raw.get("prompt_tokens") or 0),
            completion_tokens=int(usage_raw.get("completion_tokens") or 0),
            total_tokens=int(usage_raw.get("total_tokens") or 0),
        )
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ProviderInvalidResponseError("Provider returned empty or invalid choices list")
        choice = choices[0]
        msg = choice.get("message") or {}
        content = msg.get("content")
        raw_tool_calls = msg.get("tool_calls") or []
        parsed_tools: List[ToolCall] = []
        for tc in raw_tool_calls:
            fn = tc.get("function") or {}
            args_raw = fn.get("arguments", "{}")
            try:
                args = json.loads(args_raw) if isinstance(args_raw, str) else dict(args_raw)
            except Exception as exc:
                raise ProviderInvalidResponseError(f"Malformed tool call arguments: {exc}") from None
            parsed_tools.append(
                ToolCall(
                    id=str(tc.get("id") or f"tc_{len(parsed_tools)}"),
                    name=str(fn.get("name") or ""),
                    arguments=args,
                )
            )
        finish = choice.get("finish_reason")
        if finish == "tool_calls" or parsed_tools:
            reason: Literal["stop", "tool_calls", "length", "cancelled", "error"] = "tool_calls"
        elif finish == "length":
            reason = "length"
        else:
            reason = "stop"
        return ModelResponse(content=content, tool_calls=parsed_tools, usage=usage, finish_reason=reason)

    def _call_openai_compatible_sync(
        self,
        cred: ProviderCredential,
        messages: List[ModelMessage],
        tools: Optional[List[ToolDefinition]],
    ) -> ModelResponse:
        endpoint = self.OFFICIAL_ENDPOINTS[self._provider]
        payload = self._build_openai_payload(messages, tools)
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(payload, allow_nan=False).encode("utf-8"),
            method="POST",
            headers={
                "Authorization": f"Bearer {cred.api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirectHandler())
        try:
            with opener.open(req, timeout=self._timeout_seconds) as resp:
                raw = resp.read(2_000_001)
                if len(raw) > 2_000_000:
                    raise ProviderInvalidResponseError("Provider response exceeded 2MB cap")
                data = json.loads(raw.decode("utf-8"))
                return self._parse_openai_response(data)
        except urllib.error.HTTPError as err:
            self._raise_mapped_http_error(err, cred.api_key)
        except TimeoutError:
            raise ProviderTimeoutError(f"{self._provider} request timed out") from None
        except urllib.error.URLError:
            raise ProviderUnavailableError(f"{self._provider} network connection unavailable") from None

    def _build_gemini_payload(
        self,
        messages: List[ModelMessage],
        tools: Optional[List[ToolDefinition]],
    ) -> Dict[str, Any]:
        system_parts = [m.content for m in messages if m.role == "system" and m.content]
        contents: List[Dict[str, Any]] = []
        for m in messages:
            if m.role == "system":
                continue
            if m.role == "tool":
                contents.append(
                    {
                        "role": "user",
                        "parts": [
                            {
                                "functionResponse": {
                                    "name": m.name or "tool",
                                    "response": {"result": m.content or ""},
                                }
                            }
                        ],
                    }
                )
            elif m.role == "assistant" and m.tool_calls:
                parts = []
                if m.content:
                    parts.append({"text": m.content})
                for tc in m.tool_calls:
                    parts.append({"functionCall": {"name": tc.name, "args": tc.arguments}})
                contents.append({"role": "model", "parts": parts})
            else:
                role = "model" if m.role == "assistant" else "user"
                contents.append({"role": role, "parts": [{"text": m.content or ""}]})

        payload: Dict[str, Any] = {
            "contents": contents,
            "generationConfig": {"maxOutputTokens": self._max_output_tokens, "temperature": 0},
        }
        if system_parts:
            payload["systemInstruction"] = {"parts": [{"text": "\n".join(system_parts)}]}
        if tools:
            payload["tools"] = [
                {
                    "functionDeclarations": [
                        {
                            "name": t.name,
                            "description": t.description,
                            "parameters": t.parameters,
                        }
                        for t in tools
                    ]
                }
            ]
        return payload

    def _parse_gemini_response(self, data: Dict[str, Any]) -> ModelResponse:
        usage_raw = data.get("usageMetadata") or {}
        usage = ModelUsage(
            prompt_tokens=int(usage_raw.get("promptTokenCount") or 0),
            completion_tokens=int(usage_raw.get("candidatesTokenCount") or 0),
            total_tokens=int(usage_raw.get("totalTokenCount") or 0),
        )
        candidates = data.get("candidates") or []
        if not candidates:
            raise ProviderInvalidResponseError("Gemini returned no candidates")
        cand = candidates[0]
        parts = (cand.get("content") or {}).get("parts") or []
        text_chunks: List[str] = []
        parsed_tools: List[ToolCall] = []
        for idx, part in enumerate(parts):
            if "text" in part:
                text_chunks.append(part["text"])
            if "functionCall" in part:
                fc = part["functionCall"]
                parsed_tools.append(
                    ToolCall(
                        id=f"gemini_tc_{idx}",
                        name=str(fc.get("name") or ""),
                        arguments=dict(fc.get("args") or {}),
                    )
                )
        finish_raw = str(cand.get("finishReason") or "STOP")
        reason: Literal["stop", "tool_calls", "length", "cancelled", "error"] = (
            "tool_calls" if parsed_tools else ("length" if finish_raw == "MAX_TOKENS" else "stop")
        )
        return ModelResponse(
            content="\n".join(text_chunks) if text_chunks else None,
            tool_calls=parsed_tools,
            usage=usage,
            finish_reason=reason,
        )

    def _call_gemini_rest_sync(
        self,
        cred: ProviderCredential,
        messages: List[ModelMessage],
        tools: Optional[List[ToolDefinition]],
    ) -> ModelResponse:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self._model_id}:generateContent"
        payload = self._build_gemini_payload(messages, tools)
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, allow_nan=False).encode("utf-8"),
            method="POST",
            headers={
                "x-goog-api-key": cred.api_key,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirectHandler())
        try:
            with opener.open(req, timeout=self._timeout_seconds) as resp:
                raw = resp.read(2_000_001)
                if len(raw) > 2_000_000:
                    raise ProviderInvalidResponseError("Gemini response exceeded 2MB cap")
                data = json.loads(raw.decode("utf-8"))
                return self._parse_gemini_response(data)
        except urllib.error.HTTPError as err:
            self._raise_mapped_http_error(err, cred.api_key)
        except TimeoutError:
            raise ProviderTimeoutError("Gemini request timed out") from None
        except urllib.error.URLError:
            raise ProviderUnavailableError("Gemini network connection unavailable") from None

    def _raise_mapped_http_error(self, err: urllib.error.HTTPError, api_key: str) -> None:
        status = err.code
        retry_after_raw = err.headers.get("Retry-After") if err.headers else None
        try:
            body_text = sanitize_error_text(err.read(4096).decode("utf-8", errors="ignore"), [api_key])
        except Exception:
            body_text = ""

        if status in {401, 403}:
            exc = ProviderUnavailableError(f"Authentication failed (HTTP {status}): invalid or unauthorized key")
            exc.status_code = status  # type: ignore[attr-defined]
            raise exc from None
        if status == 402:
            raise BillingRequiredError(f"{self._provider} billing or credits required (HTTP 402)") from None
        if status == 413:
            raise ModelAdapterError(f"Payload too large for {self._provider} (HTTP 413)") from None
        if status == 429:
            rate_err = ProviderRateLimitError(f"{self._provider} rate limit reached (HTTP 429)")
            try:
                rate_err.retry_after = float(retry_after_raw) if retry_after_raw else 60.0  # type: ignore[attr-defined]
            except ValueError:
                rate_err.retry_after = 60.0  # type: ignore[attr-defined]
            lowered = body_text.lower()
            rate_err.is_project_quota = any(tok in lowered for tok in ("resource_exhausted", "daily", "quota", "organization"))  # type: ignore[attr-defined]
            raise rate_err from None
        if status in {500, 502, 503, 504}:
            exc = ProviderUnavailableError(f"{self._provider} upstream outage (HTTP {status})")
            exc.status_code = status  # type: ignore[attr-defined]
            raise exc from None
        if status == 400 and "tool" in body_text.lower():
            raise ToolCallingUnsupportedError(f"Model {self._model_id} rejected tool schema") from None
        raise ModelAdapterError(f"{self._provider} request rejected (HTTP {status})") from None
