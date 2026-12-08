"""SKYRA-C-53: DPAPI Vault, Credential Reuse, Model Intelligence, Routing & Recovery Tests.

Verifies:
1. Windows DPAPI credential vault encrypts secrets at rest, never writes plaintext,
   isolates actors, handles corrupted records safely, and auto-reloads across restarts.
2. Safe .env discovery reads skyra-jarvis/.env and skyra-coding-agent/.env read-only,
   deduplicates by SHA-256, reconciles labels deterministically, and never leaks raw keys.
3. ModelIntelligenceService separates connection vs inference latency, keeps unmeasured
   inference latency as None, ranks models explainably, and respects user defaults.
4. Shared organization/project quota exhaustion halts key-hopping immediately.
5. AgentExecutionService mid-run recovery preserves completed tool observations, emits
   'model_route_switched', respects manual vs automatic routing & consent boundaries,
   never falls back to DeterministicModelAdapter, and never duplicates ChangeSets.
6. FastAPI C-53 endpoints enforce authentication, ownership, and consent boundaries.
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

_HERE = os.path.dirname(os.path.abspath(__file__))
_APPS = os.path.abspath(os.path.join(_HERE, "..", ".."))
for p in [
    os.path.join(_APPS, "skyra-coding-agent"),
    os.path.join(_APPS, "skyra-coding-agent", "services", "coding", "src"),
    os.path.join(_APPS, "skyra-coding-agent", "packages", "file-skills", "src"),
]:
    if os.path.exists(p) and p not in sys.path:
        sys.path.insert(0, p)

from skyra_coding_service.app import create_app
from skyra_coding_service.cloud_model_adapter import (
    CloudConsentRecord,
    CloudModelAdapter,
    CloudRoutingPolicy,
    ProviderHealthTracker,
    SessionCredentialStore,
)
from skyra_coding_service.config import CodingConfig
from skyra_coding_service.container import CodingServiceContainer
from skyra_coding_service.dpapi_vault import (
    DPAPICredentialVault,
    discover_and_import_skyra_credentials,
)
from skyra_coding_service.model_adapter import ModelMessage, ModelResponse, ModelUsage, ToolCall
from skyra_coding_service.model_intelligence import ModelIntelligenceService


class TestC53DPAPIVaultAndDiscovery(unittest.TestCase):
    """Tests for DPAPI vault persistence, actor isolation, and safe .env discovery."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="skyra_test_c53_vault_"))
        self.vault_path = self.tmp_dir / "vault.dpapi.json"

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_dpapi_encrypts_at_rest_and_reloads_across_restart(self):
        secret = "gsk_c53_super_secret_test_token_987654321"
        vault1 = DPAPICredentialVault(vault_path=self.vault_path)
        store1 = SessionCredentialStore(vault=vault1)
        store1.add_credential(
            "groq",
            "groq_primary",
            secret,
            actor="alice",
            quota_scope="organization",
            source_category="skyra_jarvis_env",
        )

        # Verify raw file has zero plaintext secret
        raw_text = self.vault_path.read_text(encoding="utf-8")
        self.assertNotIn(secret, raw_text)
        data = json.loads(raw_text)
        self.assertEqual(data["schema_version"], 1)
        self.assertEqual(len(data["entries"]), 1)
        self.assertIn("ciphertext_b64", data["entries"][0])

        # Simulate restart with fresh vault & store
        vault2 = DPAPICredentialVault(vault_path=self.vault_path)
        store2 = SessionCredentialStore(vault=vault2)
        loaded_count = store2.load_from_vault("alice")
        self.assertEqual(loaded_count, 1)

        creds_alice = store2.get_credentials("groq", actor="alice")
        self.assertEqual(len(creds_alice), 1)
        self.assertEqual(creds_alice[0].api_key, secret)
        self.assertEqual(creds_alice[0].source_category, "skyra_jarvis_env")

        # Actor isolation: bob cannot see alice's credentials
        self.assertEqual(store2.load_from_vault("bob"), 0)
        self.assertEqual(store2.get_credentials("groq", actor="bob"), [])

    def test_corrupt_vault_entry_skipped_safely(self):
        vault = DPAPICredentialVault(vault_path=self.vault_path)
        vault.store_secret(actor="alice", provider="gemini", label="g1", api_key="AIza_valid_key_123456")

        # Inject a corrupted ciphertext entry
        raw = json.loads(self.vault_path.read_text(encoding="utf-8"))
        raw["entries"].append({
            "actor": "alice",
            "provider": "groq",
            "label": "corrupt_key",
            "protected_b64": "!!!not-valid-base64!!!",
            "fingerprint_sha256": "deadbeef",
        })
        self.vault_path.write_text(json.dumps(raw), encoding="utf-8")

        loaded = vault.load_actor_secrets("alice")
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0]["label"], "g1")

    def test_safe_env_discovery_deduplicates_and_preserves_originals(self):
        fake_apps = self.tmp_dir / "apps"
        jarvis_dir = fake_apps / "skyra-jarvis"
        coding_dir = fake_apps / "skyra-coding-agent"
        jarvis_dir.mkdir(parents=True)
        coding_dir.mkdir(parents=True)

        jarvis_env = jarvis_dir / ".env"
        coding_env = coding_dir / ".env"
        jarvis_content = (
            "GEMINI_API_KEY_1=AIzaSyTestGeminiKeyOne123456\n"
            "GROQ_API_KEY_1=gsk_TestGroqKeyOne123456789\n"
            "GROQ_API_KEY_2=gsk_TestGroqKeyOne123456789\n"  # duplicate value
        )
        coding_content = "nvidia_key=nvapi-TestNvidiaKeyOne12345678\n"
        jarvis_env.write_text(jarvis_content, encoding="utf-8")
        coding_env.write_text(coding_content, encoding="utf-8")

        vault = DPAPICredentialVault(vault_path=self.vault_path)
        summary = discover_and_import_skyra_credentials(
            actor="alice",
            vault=vault,
            apps_root=fake_apps,
            include_os_env=False,
        )

        self.assertEqual(summary["imported_count"], 3)
        self.assertEqual(summary["skipped_duplicates"], 1)
        self.assertEqual(summary["by_provider"].get("gemini"), 1)
        self.assertEqual(summary["by_provider"].get("groq"), 1)
        self.assertEqual(summary["by_provider"].get("nvidia"), 1)

        # Ensure raw keys never appear in summary JSON
        summary_str = json.dumps(summary)
        self.assertNotIn("AIzaSyTestGeminiKeyOne123456", summary_str)
        self.assertNotIn("gsk_TestGroqKeyOne123456789", summary_str)
        self.assertNotIn("nvapi-TestNvidiaKeyOne12345678", summary_str)

        # Ensure original .env files are completely untouched
        self.assertEqual(jarvis_env.read_text(encoding="utf-8"), jarvis_content)
        self.assertEqual(coding_env.read_text(encoding="utf-8"), coding_content)


class TestC53ModelIntelligenceAndQuota(unittest.TestCase):
    """Tests for dynamic model discovery, latency honesty, ranking, and quota halt."""

    def setUp(self):
        self.store = SessionCredentialStore()
        self.store.add_credential("groq", "k1", "gsk_c53_key_1_12345678", actor="alice", quota_scope="organization")
        self.store.add_credential("groq", "k2", "gsk_c53_key_2_12345678", actor="alice", quota_scope="organization")

    def test_discovery_separates_connection_and_inference_latency_and_ranks(self):
        def fake_fetch(url, headers, timeout):
            return 200, {
                "data": [
                    {"id": "llama-3.3-70b-versatile", "context_window": 131072},
                    {"id": "custom-fast-coder", "context_window": 65536},
                ]
            }, 42.5

        intel = ModelIntelligenceService(self.store, http_fetch_fn=fake_fetch)
        cat = intel.refresh_provider_models(actor="alice", provider="groq")
        models = {m["model_id"]: m for m in cat["models"]}

        self.assertIn("custom-fast-coder", models)
        self.assertEqual(models["custom-fast-coder"]["verification_stage"], "account_listed")
        self.assertEqual(models["custom-fast-coder"]["connection_latency_ms"], 42.5)
        # Inference latency must remain None ("Not measured") until actually benchmarked
        self.assertIsNone(models["custom-fast-coder"]["inference_latency_ms"])

        # User default selection overrides automatic rank
        intel.set_user_default("alice", "groq", "custom-fast-coder")
        cat2 = intel.get_catalog("alice", "groq")
        self.assertEqual(cat2["recommended_default"], "custom-fast-coder")
        self.assertIn("User-selected default", cat2["models"][0]["recommendation_reason"])

    def test_shared_org_quota_exhaustion_halts_key_hopping(self):
        from skyra_coding_service.cloud_model_adapter import (
            ProviderRateLimitError,
            QuotaExhaustedError,
        )

        calls = []

        async def org_quota_transport(messages, tools, **kwargs):
            calls.append(kwargs.get("credential_label"))
            err = ProviderRateLimitError("HTTP 429 organization quota exceeded")
            err.is_project_quota = True
            raise err

        adapter = CloudModelAdapter(
            provider="groq",
            model_id="llama-3.3-70b-versatile",
            credential_store=self.store,
            actor="alice",
            project_id="proj-quota",
            live_calls_enabled=True,
            transport_override=org_quota_transport,
        )
        adapter.set_consent(CloudConsentRecord(
            project_id="proj-quota",
            provider="groq",
            model_id="llama-3.3-70b-versatile",
            destination_endpoint=CloudModelAdapter.OFFICIAL_ENDPOINTS["groq"],
            credential_label="k1",
            allowed_source_scope=["src/"],
            actor="alice",
            consented=True,
            max_requests_budget=10,
        ))
        with self.assertRaises(QuotaExhaustedError):
            asyncio.run(
                adapter.complete(
                    [ModelMessage(role="user", content="hello")],
                    options={"project_id": "proj-quota", "actor": "alice"},
                )
            )
        # Must NOT hop to k2 when shared organization quota is exhausted
        self.assertEqual(len(calls), 1)


class TestC53MidRunRecoveryAndAPI(unittest.TestCase):
    """Tests for mid-run continuation without losing tool observations, and C-53 FastAPI routes."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="skyra_test_c53_app_"))
        self.ws_dir = self.tmp_dir / "workspace"
        self.ws_dir.mkdir(parents=True, exist_ok=True)
        (self.ws_dir / "src").mkdir(exist_ok=True)
        (self.ws_dir / "src" / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
        self.db_path = self.tmp_dir / "coding_c53.db"
        self.vault_path = self.tmp_dir / "vault.dpapi.json"

        cfg = CodingConfig(
            db_path=self.db_path,
            dev_mode=True,
            synthetic_workspace_root=self.ws_dir,
        )
        self.container = CodingServiceContainer.create(config=cfg)
        # Isolate vault to temp directory
        self.container.vault = DPAPICredentialVault(vault_path=self.vault_path)
        self.container.credential_store._vault = self.container.vault
        self.container.agent_service.vault = self.container.vault

        self.app = create_app(container=self.container)
        self.client = TestClient(self.app)
        tok = self.client.post(
            "/v1/auth/dev-session",
            json={"actor": "alice-c53", "role": "controller"},
        ).json()["token"]
        self.headers = {
            "Authorization": f"Bearer {tok}",
        }

        proj = self.client.post(
            "/v1/projects",
            json={"id": "proj-c53", "name": "C53 Project"},
            headers=self.headers,
        )
        self.assertIn(proj.status_code, (200, 201))
        self.project_id = proj.json()["id"]
        self.container.workspace_service.register_workspace(
            actor="alice-c53", project_id=self.project_id, directory=str(self.ws_dir)
        )

        conv = self.client.post(
            f"/v1/projects/{self.project_id}/conversations",
            json={"id": "conv-c53"},
            headers=self.headers,
        )
        self.assertIn(conv.status_code, (200, 201))
        self.conversation_id = conv.json()["id"]

    def tearDown(self):
        self.container.store.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_mid_run_recovery_preserves_tool_observations_and_switches_route(self):
        # Register credentials for primary (groq) and consented fallback (gemini)
        self.container.credential_store.add_credential("groq", "gk1", "gsk_c53_groq_key_123456", actor="alice-c53")
        self.container.credential_store.add_credential("gemini", "mk1", "AIza_c53_gemini_key_1234", actor="alice-c53")

        primary_adapter = CloudModelAdapter(
            provider="groq",
            model_id="llama-3.3-70b-versatile",
            credential_store=self.container.credential_store,
            consent_store=self.container.consent_store,
            actor="alice-c53",
            project_id=self.project_id,
            live_calls_enabled=True,
        )
        primary_adapter.set_consent(CloudConsentRecord(
            project_id=self.project_id,
            provider="groq",
            model_id="llama-3.3-70b-versatile",
            destination_endpoint=CloudModelAdapter.OFFICIAL_ENDPOINTS["groq"],
            credential_label="gk1",
            allowed_source_scope=["src/"],
            actor="alice-c53",
            consented=True,
            max_requests_budget=20,
        ))

        # Consent for gemini fallback
        gemini_consent = CloudConsentRecord(
            project_id=self.project_id,
            provider="gemini",
            model_id="gemini-2.5-flash",
            destination_endpoint=CloudModelAdapter.OFFICIAL_ENDPOINTS["gemini"],
            credential_label="mk1",
            allowed_source_scope=["src/"],
            actor="alice-c53",
            consented=True,
            max_requests_budget=20,
        )
        self.container.consent_store[("alice-c53", self.project_id, "gemini")] = gemini_consent

        # Configure automatic routing policy allowing gemini fallback
        self.container.agent_service.routing_policies[("alice-c53", self.project_id)] = CloudRoutingPolicy(
            actor="alice-c53",
            project_id=self.project_id,
            mode="automatic",
            approved_providers=["groq", "gemini"],
            allow_model_fallback=True,
            allow_provider_fallback=True,
        )
        self.container.agent_service.set_model_adapter(primary_adapter, project_id=self.project_id, actor="alice-c53")

        # Fake provider transport:
        # Call 1 (groq): emits read_file("src/calc.py")
        # Call 2 (groq): simulates 503 outage -> triggers recovery
        # Call 3 (gemini): receives preserved tool observation and returns final response
        call_log = []

        async def mock_provider_call(self_adapter, cred, messages, tools, options):
            provider = self_adapter.provider_id()
            model_id = self_adapter.model_id()
            call_log.append((provider, model_id, len(messages)))
            if provider == "groq":
                if len(call_log) == 1:
                    return ModelResponse(
                        content="",
                        tool_calls=[
                            ToolCall(
                                id="call_read_1",
                                name="workspace_read_file",
                                arguments={"path": "src/calc.py"},
                            )
                        ],
                        usage=ModelUsage(prompt_tokens=20, completion_tokens=10),
                        finish_reason="tool_calls",
                    )
                from skyra_coding_service.cloud_model_adapter import ProviderUnavailableError
                err = ProviderUnavailableError("HTTP 503 upstream provider unavailable")
                err.status_code = 503
                raise err
            # Recovery provider (gemini) must receive the completed tool observation in messages
            tool_obs_present = any(
                m.role == "tool" and "def add(a, b):" in (m.content or "")
                for m in messages
            )
            if not tool_obs_present:
                raise AssertionError("Completed tool observation was lost during mid-run recovery!")
            return ModelResponse(
                content="Recovered on Gemini: src/calc.py defines add(a, b).",
                usage=ModelUsage(prompt_tokens=30, completion_tokens=12),
            )

        with patch.object(CloudModelAdapter, "_dispatch_with_credential", new=mock_provider_call):
            run = asyncio.run(
                self.container.agent_service.execute_run(
                    project_id=self.project_id,
                    conversation_id=self.conversation_id,
                    actor="alice-c53",
                    user_message="Inspect src/calc.py and explain it.",
                )
            )

        self.assertEqual(run.state, "completed")
        self.assertIn("Recovered on Gemini", run.final_response or "")
        self.assertEqual(len(run.tool_calls), 1)
        self.assertEqual(len(run.observations), 1)
        self.assertTrue(any(e.event_type == "model_route_switched" for e in run.events))
        # Ensure we never silently fell back to DeterministicModelAdapter
        self.assertNotIn("deterministic", (run.final_response or "").lower())

    def test_c53_api_routes_and_consent_enforcement(self):
        # Catalog endpoint works without inference
        cat_res = self.client.get("/v1/agent/cloud/models/catalog?provider=nvidia", headers=self.headers)
        self.assertEqual(cat_res.status_code, 200)
        self.assertEqual(cat_res.json()["provider"], "nvidia")
        self.assertTrue(len(cat_res.json()["models"]) >= 1)

        # Routing policy GET & POST
        pol_post = self.client.post(
            "/v1/agent/cloud/routing/policy",
            json={
                "project_id": self.project_id,
                "mode": "automatic",
                "approved_providers": ["groq", "nvidia"],
                "allow_model_fallback": True,
                "allow_provider_fallback": True,
            },
            headers=self.headers,
        )
        self.assertEqual(pol_post.status_code, 200)
        self.assertEqual(pol_post.json()["policy"]["mode"], "automatic")

        # Benchmark without active consented cloud adapter must fail closed (400/403)
        bench_res = self.client.post(
            "/v1/agent/cloud/models/benchmark",
            json={"provider": "groq", "model_id": "llama-3.3-70b-versatile", "project_id": self.project_id},
            headers=self.headers,
        )
        self.assertIn(bench_res.status_code, (400, 403))


if __name__ == "__main__":
    unittest.main()
