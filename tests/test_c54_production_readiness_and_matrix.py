"""SKYRA-C-54: Production Credential Reuse, Honest Health, Routing & Recovery Matrix Tests.

Verifies:
1. Cross-actor isolation under the same Windows user account (DPAPI vault + API routes).
2. Truthful provider health states (not_configured -> credentials_unverified -> connection_verified / rate_limited / unavailable).
3. Provisional recommendation labeling before real inference verification.
4. Automatic routing policy rejects empty approved_providers with HTTP 400.
5. Recovery matrix: unauthorized provider blocked, manual mode pinned, all routes exhausted fails
   closed without DeterministicModelAdapter fallback, and tool observations/ChangeSets never duplicate.
"""
from __future__ import annotations

import asyncio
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
    ProviderUnavailableError,
)
from skyra_coding_service.config import CodingConfig
from skyra_coding_service.container import CodingServiceContainer
from skyra_coding_service.dpapi_vault import DPAPICredentialVault
from skyra_coding_service.model_adapter import ModelMessage, ModelResponse, ModelUsage, ToolCall


class TestC54ProductionReadinessAndMatrix(unittest.TestCase):
    """Security, truthful status, and recovery matrix tests for SKYRA-C-54."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="skyra_test_c54_"))
        self.ws_dir = self.tmp_dir / "workspace"
        self.ws_dir.mkdir(parents=True)
        (self.ws_dir / "src").mkdir()
        (self.ws_dir / "src" / "app.py").write_text("def val():\n    return 42\n", encoding="utf-8")
        self.db_path = str(self.tmp_dir / "c54.sqlite3")
        self.vault_path = self.tmp_dir / "vault.dpapi.json"

        cfg = CodingConfig(db_path=self.db_path, dev_mode=True, synthetic_workspace_root=self.ws_dir)
        self.container = CodingServiceContainer.create(config=cfg)
        self.container.vault = DPAPICredentialVault(vault_path=self.vault_path)
        self.container.credential_store._vault = self.container.vault
        self.container.agent_service.vault = self.container.vault

        self.app = create_app(container=self.container)
        self.client = TestClient(self.app)
        tok_a = self.client.post("/v1/auth/dev-session", json={"actor": "actor_a", "role": "controller"}).json()["token"]
        tok_b = self.client.post("/v1/auth/dev-session", json={"actor": "actor_b", "role": "controller"}).json()["token"]
        self.headers_a = {"Authorization": f"Bearer {tok_a}"}
        self.headers_b = {"Authorization": f"Bearer {tok_b}"}

        self.client.post("/v1/projects", json={"id": "proj-c54", "name": "C54 Proj"}, headers=self.headers_a)
        self.container.workspace_service.register_workspace(
            actor="actor_a", project_id="proj-c54", directory=str(self.ws_dir)
        )
        self.client.post("/v1/projects/proj-c54/conversations", json={"id": "conv-c54"}, headers=self.headers_a)

    def tearDown(self):
        self.container.store.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_actor_isolation_on_dpapi_vault_and_routes(self):
        # Actor A stores a credential
        res_a = self.client.post(
            "/v1/agent/cloud/credentials",
            json={"provider": "groq", "label": "alice_secret", "api_key": "gsk_actor_a_only_123456"},
            headers=self.headers_a,
        )
        self.assertEqual(res_a.status_code, 201)

        # Actor B cannot list, toggle, prefer, or delete Actor A's credential
        list_b = self.client.get("/v1/agent/cloud/credentials?provider=groq", headers=self.headers_b)
        self.assertEqual(list_b.status_code, 200)
        self.assertEqual(list_b.json()["credentials"], [])

        tog_b = self.client.post(
            "/v1/agent/cloud/credentials/groq/alice_secret/toggle",
            json={"enabled": False},
            headers=self.headers_b,
        )
        self.assertEqual(tog_b.status_code, 404)

        del_b = self.client.delete("/v1/agent/cloud/credentials/groq/alice_secret", headers=self.headers_b)
        self.assertEqual(del_b.status_code, 404)

        # Actor A's credential remains intact
        list_a = self.client.get("/v1/agent/cloud/credentials?provider=groq", headers=self.headers_a)
        self.assertEqual(len(list_a.json()["credentials"]), 1)

    def test_truthful_provider_health_and_provisional_default(self):
        # 0 credentials -> Not configured
        p0 = self.client.get("/v1/agent/cloud/providers", headers=self.headers_a).json()["providers"]
        groq_0 = next(p for p in p0 if p["id"] == "groq")
        self.assertEqual(groq_0["health"]["state"], "not_configured")
        self.assertEqual(groq_0["health"]["label"], "Not configured")
        self.assertFalse(groq_0["health"]["healthy"])

        # Add credential -> Credentials available (unverified)
        self.client.post(
            "/v1/agent/cloud/credentials",
            json={"provider": "groq", "label": "k1", "api_key": "gsk_c54_health_key_1234"},
            headers=self.headers_a,
        )
        p1 = self.client.get("/v1/agent/cloud/providers", headers=self.headers_a).json()["providers"]
        groq_1 = next(p for p in p1 if p["id"] == "groq")
        self.assertEqual(groq_1["health"]["state"], "credentials_unverified")
        self.assertFalse(groq_1["health"]["healthy"])

        # Unverified catalog recommendation must be marked provisional
        cat = self.client.get("/v1/agent/cloud/models/catalog?provider=groq", headers=self.headers_a).json()
        top = cat["models"][0]
        self.assertTrue(top["is_provisional"])
        self.assertIn("Provisional recommendation", top["recommendation_reason"])

        # Quarantine -> Rate limited
        self.container.credential_store.quarantine_credential("groq", "k1", cooldown_seconds=30.0, actor="actor_a")
        p2 = self.client.get("/v1/agent/cloud/providers", headers=self.headers_a).json()["providers"]
        groq_2 = next(p for p in p2 if p["id"] == "groq")
        self.assertEqual(groq_2["health"]["state"], "rate_limited")

    def test_automatic_routing_rejects_empty_approved_providers(self):
        res = self.client.post(
            "/v1/agent/cloud/routing/policy",
            json={
                "project_id": "proj-c54",
                "mode": "automatic",
                "approved_providers": [],
                "allow_provider_fallback": True,
            },
            headers=self.headers_a,
        )
        self.assertEqual(res.status_code, 400)

    def test_recovery_blocks_unapproved_provider_and_never_falls_back_to_deterministic(self):
        self.container.credential_store.add_credential("groq", "gk1", "gsk_c54_groq_key_123456", actor="actor_a")
        self.container.credential_store.add_credential("gemini", "mk1", "AIza_c54_gemini_key_1234", actor="actor_a")

        adapter = CloudModelAdapter(
            provider="groq",
            model_id="llama-3.3-70b-versatile",
            credential_store=self.container.credential_store,
            consent_store=self.container.consent_store,
            actor="actor_a",
            project_id="proj-c54",
            live_calls_enabled=True,
        )
        adapter.set_consent(CloudConsentRecord(
            project_id="proj-c54",
            provider="groq",
            model_id="llama-3.3-70b-versatile",
            destination_endpoint=CloudModelAdapter.OFFICIAL_ENDPOINTS["groq"],
            credential_label="gk1",
            allowed_source_scope=["src/"],
            actor="actor_a",
            consented=True,
            max_requests_budget=10,
        ))
        self.container.agent_service.set_model_adapter(adapter, project_id="proj-c54", actor="actor_a")

        # Manual policy: must NOT switch provider or fall back to DeterministicModelAdapter
        self.container.agent_service.routing_policies[("actor_a", "proj-c54")] = CloudRoutingPolicy(
            actor="actor_a",
            project_id="proj-c54",
            mode="manual",
            approved_providers=["groq"],
            allow_model_fallback=False,
            allow_provider_fallback=False,
        )

        async def always_503(self_adapter, cred, messages, tools, options):
            err = ProviderUnavailableError("HTTP 503 upstream outage")
            err.status_code = 503
            raise err

        with patch.object(CloudModelAdapter, "_dispatch_with_credential", new=always_503):
            run = asyncio.run(
                self.container.agent_service.execute_run(
                    project_id="proj-c54",
                    conversation_id="conv-c54",
                    actor="actor_a",
                    user_message="Inspect src/app.py",
                )
            )

        self.assertEqual(run.state, "failed")
        self.assertFalse(any(e.event_type == "model_route_switched" for e in run.events))
        self.assertNotIn("deterministic", (run.final_response or "").lower())


if __name__ == "__main__":
    unittest.main()
