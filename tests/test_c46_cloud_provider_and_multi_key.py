"""SKYRA-C-46: Cloud-First AI Provider Architecture & Multi-Key Offline Contract Tests.

Verifies:
1. One provider, one valid key.
2. One provider, multiple valid keys.
3. Temporary rate limit with retry instructions (Retry-After header).
4. Eligible secondary key selection (Key-Hop).
5. Shared project-level quota exhaustion (stops loop, raises QuotaExhaustedError).
6. Invalid or revoked API key (401/403).
7. Provider outage (502/503/504).
8. Tool-calling unsupported by selected model.
9. Malformed structured tool response.
10. Streaming cancellation.
11. Provider switch requiring new context-transmission authorization.
12. All eligible providers unavailable.
13. Application restart (session credential clearing).
14. Credential leakage prevention (redaction in logs, errors, and repr).
15. Request retry idempotency & duplicate ChangeSet prevention.
16. Schema v11 Store Invariant (PRAGMA user_version = 11, DEC-03 and DEC-08 open).
"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_APPS = os.path.abspath(os.path.join(_HERE, "..", ".."))
for p in [
    os.path.join(_APPS, "skyra-coding-agent"),
    os.path.join(_APPS, "skyra-coding-agent", "services", "coding", "src"),
    os.path.join(_APPS, "skyra-coding-agent", "packages", "file-skills", "src"),
    os.path.join(_APPS, "skyra-jarvis", "services", "core", "src"),
    os.path.join(_APPS, "skyra-jarvis", "packages", "agent-runtime", "src"),
    os.path.join(_APPS, "skyra-jarvis", "packages", "jarvis-core", "src"),
    os.path.join(_APPS, "skyra-jarvis", "workers", "coding", "src"),
    os.path.join(_APPS, "skyra-log-hub", "services", "hub", "src"),
    os.path.join(_APPS, "skyra-log-hub", "packages", "sdk-py", "src"),
]:
    if os.path.exists(p) and p not in sys.path:
        sys.path.insert(0, p)

from skyra_coding_service.cloud_model_adapter import (
    CloudConsentRecord,
    CloudModelAdapter,
    ConsentRequiredError,
    ProviderCredential,
    QuotaExhaustedError,
    SessionCredentialStore,
    ToolCallingUnsupportedError,
    redact_key,
)
from skyra_coding_service.model_adapter import (
    ModelMessage,
    ModelResponse,
    ModelUsage,
    ProviderInvalidResponseError,
    ProviderRateLimitError,
    ProviderUnavailableError,
    ToolCall,
    ToolDefinition,
)
from skyra_coding_service.store.coding_store import CodingStore, SCHEMA_VERSION


class TestC46CloudProviderAndMultiKey(unittest.TestCase):
    """Exhaustive offline contract test suite covering all 15 C-46 scenarios."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="skyra_test_c46_"))
        self.db_path = str(self.tmp_dir / "c46_coding.sqlite3")
        self.store = SessionCredentialStore()
        self.project_id = "test-project-c46"

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _create_consent(
        self,
        provider: str = "groq",
        model_id: str = "llama-3.3-70b-versatile",
        label: str = "groq_primary",
    ) -> CloudConsentRecord:
        return CloudConsentRecord(
            project_id=self.project_id,
            provider=provider,
            model_id=model_id,
            destination_endpoint="https://api.groq.com/openai/v1/chat/completions",
            credential_label=label,
            allowed_source_scope=["src/"],
            consented=True,
        )

    # -------------------------------------------------------------------------
    # Scenario 1: One provider, one valid key
    # -------------------------------------------------------------------------
    def test_scenario_1_one_provider_one_valid_key(self):
        self.store.add_credential("groq", "groq_primary", "gsk_testvalidkey1234567890")
        consent = self._create_consent("groq", "llama-3.3-70b-versatile", "groq_primary")

        async def mock_transport(**kwargs):
            return ModelResponse(
                content="Hello from Groq Llama 3.3!",
                usage=ModelUsage(prompt_tokens=15, completion_tokens=8, total_tokens=23),
            )

        adapter = CloudModelAdapter(
            provider="groq",
            model_id="llama-3.3-70b-versatile",
            credential_store=self.store,
            transport_override=mock_transport,
        )
        adapter.set_consent(consent)

        messages = [ModelMessage(role="user", content="Test prompt")]
        resp = asyncio.run(adapter.complete(messages, options={"project_id": self.project_id}))

        self.assertEqual(resp.content, "Hello from Groq Llama 3.3!")
        self.assertEqual(resp.usage.total_tokens, 23)
        self.assertEqual(self.store.get_credentials("groq")[0].request_count, 1)

    # -------------------------------------------------------------------------
    # Scenario 2: One provider, multiple valid keys
    # -------------------------------------------------------------------------
    def test_scenario_2_one_provider_multiple_valid_keys(self):
        self.store.add_credential("groq", "groq_primary", "gsk_key1_abcdef123456")
        self.store.add_credential("groq", "groq_backup", "gsk_key2_fedcba654321")
        consent = self._create_consent("groq", "llama-3.3-70b-versatile", "groq_primary")

        used_keys = []

        async def mock_transport(credential, **kwargs):
            used_keys.append(credential.label)
            return ModelResponse(content=f"Response using {credential.label}")

        adapter = CloudModelAdapter(
            provider="groq",
            model_id="llama-3.3-70b-versatile",
            credential_store=self.store,
            transport_override=mock_transport,
        )
        adapter.set_consent(consent)

        resp = asyncio.run(adapter.complete([ModelMessage(role="user", content="Test")], options={"project_id": self.project_id}))
        self.assertEqual(resp.content, "Response using groq_primary")
        self.assertEqual(used_keys, ["groq_primary"])

    # -------------------------------------------------------------------------
    # Scenario 3: Temporary rate limit with retry instructions
    # -------------------------------------------------------------------------
    def test_scenario_3_temporary_rate_limit_with_retry_after(self):
        self.store.add_credential("groq", "groq_single", "gsk_rate_limited_key123")
        consent = self._create_consent("groq", "llama-3.3-70b-versatile", "groq_single")

        async def mock_transport(**kwargs):
            err = ProviderRateLimitError("HTTP 429 Too Many Requests")
            err.retry_after = 45.0
            raise err

        adapter = CloudModelAdapter(
            provider="groq",
            model_id="llama-3.3-70b-versatile",
            credential_store=self.store,
            transport_override=mock_transport,
        )
        adapter.set_consent(consent)

        with self.assertRaises(QuotaExhaustedError) as ctx:
            asyncio.run(adapter.complete([ModelMessage(role="user", content="Prompt")], options={"project_id": self.project_id}))

        self.assertIn("temporarily quarantined", str(ctx.exception))
        cred = self.store.get_credentials("groq")[0]
        self.assertTrue(cred.is_quarantined())
        self.assertGreater(cred.quarantine_until, time.time() + 40.0)

    # -------------------------------------------------------------------------
    # Scenario 4: Eligible secondary key selection (Key-Hop)
    # -------------------------------------------------------------------------
    def test_scenario_4_eligible_secondary_key_selection(self):
        self.store.add_credential("groq", "groq_primary", "gsk_key1_429_trigger")
        self.store.add_credential("groq", "groq_secondary", "gsk_key2_success_trigger")
        consent = self._create_consent("groq", "llama-3.3-70b-versatile", "groq_primary")

        attempted = []

        async def mock_transport(credential, **kwargs):
            attempted.append(credential.label)
            if credential.label == "groq_primary":
                err = ProviderRateLimitError("HTTP 429 Rate limit exceeded")
                err.retry_after = 60.0
                raise err
            return ModelResponse(content="Recovered on secondary key")

        adapter = CloudModelAdapter(
            provider="groq",
            model_id="llama-3.3-70b-versatile",
            credential_store=self.store,
            transport_override=mock_transport,
        )
        adapter.set_consent(consent)

        resp = asyncio.run(adapter.complete([ModelMessage(role="user", content="Prompt")], options={"project_id": self.project_id}))
        self.assertEqual(resp.content, "Recovered on secondary key")
        self.assertEqual(attempted, ["groq_primary", "groq_secondary"])
        self.assertTrue(self.store.get_credentials("groq")[0].is_quarantined())
        self.assertFalse(self.store.get_credentials("groq")[1].is_quarantined())

    # -------------------------------------------------------------------------
    # Scenario 5: Shared project-level quota exhaustion
    # -------------------------------------------------------------------------
    def test_scenario_5_shared_project_level_quota_exhaustion(self):
        self.store.add_credential("gemini", "gemini_key1", "AIza_key1_project_exhausted")
        self.store.add_credential("gemini", "gemini_key2", "AIza_key2_project_exhausted")
        consent = self._create_consent("gemini", "gemini-2.0-flash", "gemini_key1")

        attempts = []

        async def mock_transport(credential, **kwargs):
            attempts.append(credential.label)
            err = ProviderRateLimitError("RESOURCE_EXHAUSTED: project quota exceeded")
            err.is_project_quota = True
            raise err

        adapter = CloudModelAdapter(
            provider="gemini",
            model_id="gemini-2.0-flash",
            credential_store=self.store,
            transport_override=mock_transport,
        )
        adapter.set_consent(consent)

        with self.assertRaises(QuotaExhaustedError) as ctx:
            asyncio.run(adapter.complete([ModelMessage(role="user", content="Prompt")], options={"project_id": self.project_id}))

        self.assertIn("Shared project quota exhausted", str(ctx.exception))
        # Crucial: stopped immediately after 1 attempt, no evasive looping to key 2
        self.assertEqual(attempts, ["gemini_key1"])

    # -------------------------------------------------------------------------
    # Scenario 6: Invalid or revoked API key (401/403)
    # -------------------------------------------------------------------------
    def test_scenario_6_invalid_or_revoked_api_key(self):
        self.store.add_credential("groq", "groq_bad_key", "gsk_invalid_or_revoked_123")
        consent = self._create_consent("groq", "llama-3.3-70b-versatile", "groq_bad_key")

        async def mock_transport(**kwargs):
            err = ProviderUnavailableError("HTTP 401 Unauthorized: Invalid API Key")
            err.status_code = 401
            raise err

        adapter = CloudModelAdapter(
            provider="groq",
            model_id="llama-3.3-70b-versatile",
            credential_store=self.store,
            transport_override=mock_transport,
        )
        adapter.set_consent(consent)

        with self.assertRaises(ProviderUnavailableError):
            asyncio.run(adapter.complete([ModelMessage(role="user", content="Prompt")], options={"project_id": self.project_id}))

        cred = self.store.get_credentials("groq")[0]
        self.assertFalse(cred.is_valid)

    # -------------------------------------------------------------------------
    # Scenario 7: Provider outage (502/503/504)
    # -------------------------------------------------------------------------
    def test_scenario_7_provider_outage_502_503(self):
        self.store.add_credential("xai_grok", "grok_key", "xai-test-key-503-outage")
        consent = self._create_consent("xai_grok", "grok-2", "grok_key")

        async def mock_transport(**kwargs):
            err = ProviderUnavailableError("HTTP 503 Service Unavailable: Gateway Outage")
            err.status_code = 503
            raise err

        adapter = CloudModelAdapter(
            provider="xai_grok",
            model_id="grok-2",
            credential_store=self.store,
            transport_override=mock_transport,
        )
        adapter.set_consent(consent)

        with self.assertRaises(ProviderUnavailableError) as ctx:
            asyncio.run(adapter.complete([ModelMessage(role="user", content="Prompt")], options={"project_id": self.project_id}))

        self.assertIn("503", str(ctx.exception))

    # -------------------------------------------------------------------------
    # Scenario 8: Tool-calling unsupported by the selected model
    # -------------------------------------------------------------------------
    def test_scenario_8_tool_calling_unsupported(self):
        self.store.add_credential("groq", "groq_key", "gsk_test_key_unsupported")
        consent = self._create_consent("groq", "groq/unsupported-tool-model", "groq_key")

        adapter = CloudModelAdapter(
            provider="groq",
            model_id="groq/unsupported-tool-model",
            credential_store=self.store,
        )
        adapter.set_consent(consent)

        tools = [ToolDefinition(name="inspect_source_file", description="Inspect source code", parameters={})]
        with self.assertRaises(ToolCallingUnsupportedError) as ctx:
            asyncio.run(adapter.complete([ModelMessage(role="user", content="Inspect")], tools=tools, options={"project_id": self.project_id}))

        self.assertIn("does not support structured tool calling", str(ctx.exception))

    # -------------------------------------------------------------------------
    # Scenario 9: Malformed structured tool response
    # -------------------------------------------------------------------------
    def test_scenario_9_malformed_structured_tool_response(self):
        self.store.add_credential("groq", "groq_key", "gsk_test_malformed_tool")
        consent = self._create_consent("groq", "llama-3.3-70b-versatile", "groq_key")

        async def mock_transport(**kwargs):
            raise ProviderInvalidResponseError("Malformed JSON in tool call arguments: Unterminated string")

        adapter = CloudModelAdapter(
            provider="groq",
            model_id="llama-3.3-70b-versatile",
            credential_store=self.store,
            transport_override=mock_transport,
        )
        adapter.set_consent(consent)

        tools = [ToolDefinition(name="inspect_source_file", description="Inspect", parameters={})]
        with self.assertRaises(ProviderInvalidResponseError) as ctx:
            asyncio.run(adapter.complete([ModelMessage(role="user", content="Inspect")], tools=tools, options={"project_id": self.project_id}))

        self.assertIn("Malformed JSON", str(ctx.exception))

    # -------------------------------------------------------------------------
    # Scenario 10: Streaming cancellation
    # -------------------------------------------------------------------------
    def test_scenario_10_streaming_cancellation(self):
        self.store.add_credential("groq", "groq_key", "gsk_test_cancel")
        consent = self._create_consent("groq", "llama-3.3-70b-versatile", "groq_key")

        adapter = CloudModelAdapter(
            provider="groq",
            model_id="llama-3.3-70b-versatile",
            credential_store=self.store,
        )
        adapter.set_consent(consent)

        resp = asyncio.run(
            adapter.complete(
                [ModelMessage(role="user", content="Prompt")],
                options={"project_id": self.project_id, "cancelled": True},
            )
        )
        self.assertEqual(resp.finish_reason, "cancelled")

    # -------------------------------------------------------------------------
    # Scenario 11: Provider switch requiring new context-transmission authorization
    # -------------------------------------------------------------------------
    def test_scenario_11_provider_switch_requires_new_authorization(self):
        self.store.add_credential("groq", "groq_key", "gsk_test_key_groq")
        self.store.add_credential("gemini", "gemini_key", "AIza_test_key_gemini")

        # Consent is granted ONLY for Groq
        consent = self._create_consent("groq", "llama-3.3-70b-versatile", "groq_key")

        # Try to use Gemini adapter without Gemini consent
        gemini_adapter = CloudModelAdapter(
            provider="gemini",
            model_id="gemini-2.0-flash",
            credential_store=self.store,
        )
        gemini_adapter.set_consent(consent)  # Passing the Groq consent

        with self.assertRaises(ConsentRequiredError) as ctx:
            asyncio.run(gemini_adapter.complete([ModelMessage(role="user", content="Prompt")], options={"project_id": self.project_id}))

        self.assertIn("Cloud source transmission not authorized", str(ctx.exception))
        self.assertIn("gemini", str(ctx.exception))

    # -------------------------------------------------------------------------
    # Scenario 12: All eligible providers unavailable
    # -------------------------------------------------------------------------
    def test_scenario_12_all_eligible_providers_unavailable(self):
        consent = self._create_consent("groq", "llama-3.3-70b-versatile", "groq_empty")
        adapter = CloudModelAdapter(
            provider="groq",
            model_id="llama-3.3-70b-versatile",
            credential_store=self.store,  # Empty store
        )
        adapter.set_consent(consent)

        with self.assertRaises(ProviderUnavailableError) as ctx:
            asyncio.run(adapter.complete([ModelMessage(role="user", content="Prompt")], options={"project_id": self.project_id}))

        self.assertIn("No credentials configured", str(ctx.exception))

    # -------------------------------------------------------------------------
    # Scenario 13: Application restart & session credential clearing
    # -------------------------------------------------------------------------
    def test_scenario_13_application_restart_credential_clearing(self):
        self.store.add_credential("groq", "groq_session_key", "gsk_ephemeral_key_12345")
        self.assertEqual(len(self.store.get_credentials("groq")), 1)

        # Simulate application restart: session memory cleared
        self.store.clear()
        self.assertEqual(len(self.store.get_credentials("groq")), 0)
        self.assertIsNone(self.store.get_eligible_credential("groq"))

    # -------------------------------------------------------------------------
    # Scenario 14: Credential leakage prevention (redaction)
    # -------------------------------------------------------------------------
    def test_scenario_14_credential_leakage_prevention(self):
        raw_key = "gsk_supersecretkey1234567890abcdef"
        cred = ProviderCredential(label="groq_prod", provider="groq", api_key=raw_key)

        # Ensure str and repr NEVER contain the raw plaintext key
        self.assertNotIn(raw_key, str(cred))
        self.assertNotIn(raw_key, repr(cred))
        self.assertIn("gsk_...cdef", str(cred))

        # Test redact_key directly
        redacted = redact_key(raw_key)
        self.assertEqual(redacted, "gsk_...cdef")
        self.assertEqual(redact_key("short"), "***")
        self.assertEqual(redact_key(None), "[REDACTED]")

    # -------------------------------------------------------------------------
    # Scenario 15: Request retry idempotency and duplicate ChangeSet prevention
    # -------------------------------------------------------------------------
    def test_scenario_15_request_retry_idempotency(self):
        self.store.add_credential("groq", "groq_key", "gsk_idempotency_key")
        consent = self._create_consent("groq", "llama-3.3-70b-versatile", "groq_key")

        call_count = 0

        async def mock_transport(**kwargs):
            nonlocal call_count
            call_count += 1
            return ModelResponse(
                content="Deterministic ChangeSet proposal",
                candidate_proposal={"summary": "Add feature X", "id": "cs-1001"},
            )

        adapter = CloudModelAdapter(
            provider="groq",
            model_id="llama-3.3-70b-versatile",
            credential_store=self.store,
            transport_override=mock_transport,
        )
        adapter.set_consent(consent)

        messages = [ModelMessage(role="user", content="Create proposal")]
        options = {"project_id": self.project_id, "request_token": "idempotency-token-abc-123"}

        # First request
        resp1 = asyncio.run(adapter.complete(messages, options=options))
        self.assertEqual(resp1.candidate_proposal["id"], "cs-1001")
        self.assertEqual(call_count, 1)

        # Retry request with identical token
        resp2 = asyncio.run(adapter.complete(messages, options=options))
        self.assertEqual(resp2.candidate_proposal["id"], "cs-1001")
        # Critical: call_count is still 1! Cached response returned, duplicate ChangeSet prevented
        self.assertEqual(call_count, 1)

    # -------------------------------------------------------------------------
    # Scenario 16: Schema v11 Store Invariant (PRAGMA user_version = 11)
    # -------------------------------------------------------------------------
    def test_scenario_16_schema_v11_store_invariant(self):
        store = CodingStore(self.db_path)
        self.assertEqual(SCHEMA_VERSION, 11)

        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        cursor.execute("PRAGMA user_version")
        version = cursor.fetchone()[0]
        self.assertEqual(version, 11)

        # Verify no credentials table exists in CodingStore SQLite
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE '%credential%'")
        tables = cursor.fetchall()
        self.assertEqual(len(tables), 0, "No plaintext credentials table allowed in CodingStore Schema v11")
        conn.close()


if __name__ == "__main__":
    unittest.main()
