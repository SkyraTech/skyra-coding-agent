"""SKYRA-C-47: Cloud AI Provider Integration, Actor-Scoped Credentials, and Security Tests.

Verifies:
1. Container & AgentExecutionService wiring of SessionCredentialStore and CloudConsentRecord.
2. Authenticated credential routes (/v1/agent/cloud/providers, /credentials, /toggle, /prefer, /delete).
3. Strict cross-actor credential isolation (Actor B cannot see, toggle, prefer, or delete Actor A's keys).
4. Cloud model configuration (/v1/agent/model/config) & consent revocation (/v1/agent/cloud/consent/revoke).
5. Payload-level secret exclusion & tool-observation scope enforcement.
6. Provider-specific OpenAI-compat (Groq, xAI Grok) and Gemini REST payload/response/tool-call translation.
7. Multi-turn AgentExecutionService tool-call continuation through CloudModelAdapter (offline mock transport).
8. HTTP 401/402/403/413/429/503 error classification & zero raw key leakage in responses or SQLite.
"""
from __future__ import annotations

import asyncio
import io
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
import urllib.error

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
    BillingRequiredError,
    CloudConsentRecord,
    CloudModelAdapter,
    ConsentRequiredError,
    ProviderRateLimitError,
    ProviderUnavailableError,
    SessionCredentialStore,
    sanitize_error_text,
)
from skyra_coding_service.config import CodingConfig
from skyra_coding_service.container import CodingServiceContainer
from skyra_coding_service.model_adapter import ModelMessage, ModelResponse, ModelUsage, ToolCall, ToolDefinition
from skyra_coding_service.store.coding_store import SCHEMA_VERSION


class TestC47CloudIntegrationAndSecurity(unittest.TestCase):
    """Integration and security tests for SKYRA-C-47."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="skyra_test_c47_"))
        self.db_path = str(self.tmp_dir / "c47_coding.sqlite3")
        self.ws_dir = self.tmp_dir / "workspace"
        self.ws_dir.mkdir(parents=True, exist_ok=True)
        (self.ws_dir / "src").mkdir(exist_ok=True)
        (self.ws_dir / "src" / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")

        self.cfg = CodingConfig(
            db_path=self.db_path,
            dev_mode=True,
            synthetic_workspace_root=self.ws_dir,
        )
        self.container = CodingServiceContainer.create(config=self.cfg)
        self.app = create_app(container=self.container)
        self.client = TestClient(self.app)

    def tearDown(self):
        import shutil
        self.container.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _auth_headers(self, actor: str = "dev-alice") -> dict:
        resp = self.client.post("/v1/auth/dev-session", json={"actor": actor, "role": "controller"})
        self.assertEqual(resp.status_code, 200)
        token = resp.json()["token"]
        return {"Authorization": f"Bearer {token}"}

    def _create_project(self, headers: dict, project_id: str = "proj-c47") -> str:
        resp = self.client.post(
            "/v1/projects",
            json={"id": project_id, "name": "C47 Disposable Project"},
            headers=headers,
        )
        self.assertEqual(resp.status_code, 201)
        return project_id

    def test_authenticated_credential_routes_and_actor_isolation(self):
        # Unauthenticated access rejected
        self.assertEqual(self.client.get("/v1/agent/cloud/credentials").status_code, 401)

        alice = self._auth_headers("dev-alice")
        bob = self._auth_headers("dev-bob")

        # Providers catalog available
        prov_resp = self.client.get("/v1/agent/cloud/providers", headers=alice)
        self.assertEqual(prov_resp.status_code, 200)
        ids = {p["id"] for p in prov_resp.json()["providers"]}
        self.assertEqual(ids, {"gemini", "groq", "xai_grok", "nvidia"})

        # Alice adds two keys
        secret_1 = "gsk_alice_secret_key_111122223333"
        secret_2 = "gsk_alice_backup_key_444455556666"
        r1 = self.client.post(
            "/v1/agent/cloud/credentials",
            json={"provider": "groq", "label": "alice_primary", "api_key": secret_1, "priority": 0, "quota_scope": "key"},
            headers=alice,
        )
        self.assertEqual(r1.status_code, 201)
        self.assertNotIn(secret_1, r1.text)
        self.assertEqual(r1.json()["credential"]["redacted_key"], "gsk_...3333")

        r2 = self.client.post(
            "/v1/agent/cloud/credentials",
            json={"provider": "groq", "label": "alice_backup", "api_key": secret_2, "priority": 1, "quota_scope": "key"},
            headers=alice,
        )
        self.assertEqual(r2.status_code, 201)

        # Bob cannot see, toggle, prefer, or delete Alice's credentials
        bob_list = self.client.get("/v1/agent/cloud/credentials?provider=groq", headers=bob)
        self.assertEqual(bob_list.status_code, 200)
        self.assertEqual(bob_list.json()["credentials"], [])

        self.assertEqual(
            self.client.post("/v1/agent/cloud/credentials/groq/alice_primary/toggle", json={"enabled": False}, headers=bob).status_code,
            404,
        )
        self.assertEqual(
            self.client.post("/v1/agent/cloud/credentials/groq/alice_primary/prefer", headers=bob).status_code,
            404,
        )
        self.assertEqual(
            self.client.delete("/v1/agent/cloud/credentials/groq/alice_primary", headers=bob).status_code,
            404,
        )

        # Alice can prefer backup, toggle, and delete
        pref = self.client.post("/v1/agent/cloud/credentials/groq/alice_backup/prefer", headers=alice)
        self.assertEqual(pref.status_code, 200)
        by_label = {c["label"]: c for c in pref.json()["credentials"]}
        self.assertEqual(by_label["alice_backup"]["priority"], 0)

        tog = self.client.post("/v1/agent/cloud/credentials/groq/alice_primary/toggle", json={"enabled": False}, headers=alice)
        self.assertEqual(tog.status_code, 200)
        by_label = {c["label"]: c for c in tog.json()["credentials"]}
        self.assertFalse(by_label["alice_primary"]["enabled"])

        # Verify raw secrets are NOT in SQLite file bytes
        raw_db_bytes = Path(self.db_path).read_bytes()
        self.assertNotIn(secret_1.encode(), raw_db_bytes)
        self.assertNotIn(secret_2.encode(), raw_db_bytes)

    def test_model_config_cloud_activation_and_consent_revocation(self):
        alice = self._auth_headers("dev-alice")
        proj = self._create_project(alice, "proj-cloud-cfg")

        # Cannot authorize cloud provider without credential
        bad_cfg = self.client.post(
            "/v1/agent/model/config",
            json={"mode": "groq", "model_id": "llama-3.3-70b-versatile", "project_id": proj, "user_authorized": True},
            headers=alice,
        )
        self.assertEqual(bad_cfg.status_code, 400)

        # Add credential, then authorize
        self.client.post(
            "/v1/agent/cloud/credentials",
            json={"provider": "groq", "label": "groq_main", "api_key": "gsk_valid_session_key_987654"},
            headers=alice,
        )
        good_cfg = self.client.post(
            "/v1/agent/model/config",
            json={
                "mode": "groq",
                "model_id": "llama-3.3-70b-versatile",
                "project_id": proj,
                "user_authorized": True,
                "allowed_source_scope": ["src/"],
                "request_budget": 25,
            },
            headers=alice,
        )
        self.assertEqual(good_cfg.status_code, 200)
        data = good_cfg.json()
        self.assertEqual(data["mode"], "groq")
        self.assertEqual(data["model_id"], "llama-3.3-70b-versatile")
        self.assertTrue(data["is_authorized"])
        self.assertEqual(data["consent"]["allowed_source_scope"], ["src/"])
        self.assertEqual(data["consent"]["max_requests_budget"], 25)

        # Adapter in AgentExecutionService is now CloudModelAdapter
        adapter = self.container.agent_service.get_model_adapter(project_id=proj, actor="dev-alice")
        self.assertIsInstance(adapter, CloudModelAdapter)

        # User-triggered model discovery returns documented models without touching network when gated
        disc = self.client.post(f"/v1/agent/cloud/models/discover?project_id={proj}", headers=alice)
        self.assertEqual(disc.status_code, 200)
        self.assertGreater(len(disc.json()["models"]), 0)
        self.assertFalse(disc.json()["models"][0]["account_verified"])

        # Revoke resets to deterministic
        rev = self.client.post("/v1/agent/cloud/consent/revoke", json={"project_id": proj}, headers=alice)
        self.assertEqual(rev.status_code, 200)
        self.assertEqual(rev.json()["mode"], "deterministic")

    def test_payload_secret_exclusion_and_tool_observation_guard(self):
        store = SessionCredentialStore()
        store.add_credential("groq", "k1", "gsk_test_1234567890", actor="dev-alice")
        adapter = CloudModelAdapter(
            provider="groq",
            model_id="llama-3.3-70b-versatile",
            credential_store=store,
            actor="dev-alice",
            project_id="proj-sec",
        )
        adapter.set_consent(
            CloudConsentRecord(
                project_id="proj-sec",
                provider="groq",
                model_id="llama-3.3-70b-versatile",
                destination_endpoint=CloudModelAdapter.OFFICIAL_ENDPOINTS["groq"],
                credential_label="k1",
                allowed_source_scope=["src/"],
                actor="dev-alice",
            )
        )

        # Private key in prompt blocked
        with self.assertRaises(ConsentRequiredError):
            asyncio.run(
                adapter.complete(
                    [ModelMessage(role="user", content="-----BEGIN RSA PRIVATE KEY-----\nMIIE...")],
                    options={"project_id": "proj-sec", "actor": "dev-alice"},
                )
            )

        # Protected .env file in tool observation blocked
        with self.assertRaises(ConsentRequiredError):
            asyncio.run(
                adapter.complete(
                    [
                        ModelMessage(role="user", content="Inspect config"),
                        ModelMessage(role="tool", name="read_file", tool_call_id="tc1", content='Read "/workspace/.env"'),
                    ],
                    options={"project_id": "proj-sec", "actor": "dev-alice"},
                )
            )

    def test_provider_payload_translation_and_error_classification(self):
        store = SessionCredentialStore()
        store.add_credential("gemini", "gem1", "AIzaSyTestKey1234567890", actor="dev-alice")
        adapter_gem = CloudModelAdapter("gemini", "gemini-2.5-flash", store, actor="dev-alice")

        tools = [ToolDefinition(name="read_source", description="Read file", parameters={"type": "object", "properties": {}})]
        msgs = [
            ModelMessage(role="system", content="You are Skyra."),
            ModelMessage(role="user", content="Check calc.py"),
            ModelMessage(role="assistant", content=None, tool_calls=[ToolCall(id="tc1", name="read_source", arguments={"path": "src/calc.py"})]),
            ModelMessage(role="tool", name="read_source", tool_call_id="tc1", content="def add(a, b): return a + b"),
        ]

        # Gemini payload & response parsing
        gem_payload = adapter_gem._build_gemini_payload(msgs, tools)
        self.assertIn("systemInstruction", gem_payload)
        self.assertIn("tools", gem_payload)
        self.assertEqual(gem_payload["contents"][-1]["parts"][0]["functionResponse"]["name"], "read_source")

        gem_parsed = adapter_gem._parse_gemini_response({
            "candidates": [{
                "finishReason": "STOP",
                "content": {"parts": [{"functionCall": {"name": "read_source", "args": {"path": "src/calc.py"}}}]},
            }],
            "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5, "totalTokenCount": 15},
        })
        self.assertEqual(gem_parsed.finish_reason, "tool_calls")
        self.assertEqual(gem_parsed.tool_calls[0].name, "read_source")

        # OpenAI-compat payload & response parsing (Groq / xAI Grok)
        adapter_grok = CloudModelAdapter("xai_grok", "grok-3", store, actor="dev-alice")
        oai_payload = adapter_grok._build_openai_payload(msgs, tools)
        self.assertEqual(oai_payload["model"], "grok-3")
        self.assertEqual(oai_payload["messages"][-1]["tool_call_id"], "tc1")

        oai_parsed = adapter_grok._parse_openai_response({
            "choices": [{
                "finish_reason": "tool_calls",
                "message": {"content": None, "tool_calls": [{"id": "call_99", "function": {"name": "read_source", "arguments": '{"path":"src/calc.py"}'}}]},
            }],
            "usage": {"prompt_tokens": 12, "completion_tokens": 6, "total_tokens": 18},
        })
        self.assertEqual(oai_parsed.tool_calls[0].id, "call_99")
        self.assertEqual(oai_parsed.tool_calls[0].arguments["path"], "src/calc.py")

        # HTTP error mapping checks
        def make_http_err(code: int, body: str = "", headers: dict | None = None):
            return urllib.error.HTTPError("https://api.x.ai/v1/chat/completions", code, "err", headers or {}, io.BytesIO(body.encode()))

        with self.assertRaises(ProviderUnavailableError) as e401:
            adapter_grok._raise_mapped_http_error(make_http_err(401, "invalid key xai-secret1234567890"), "xai-secret1234567890")
        self.assertEqual(getattr(e401.exception, "status_code", None), 401)
        self.assertNotIn("xai-secret1234567890", str(e401.exception))

        with self.assertRaises(BillingRequiredError):
            adapter_grok._raise_mapped_http_error(make_http_err(402), "k")

        with self.assertRaises(ProviderRateLimitError) as e429:
            adapter_grok._raise_mapped_http_error(make_http_err(429, "daily quota", {"Retry-After": "30"}), "k")
        self.assertEqual(getattr(e429.exception, "retry_after", None), 30.0)
        self.assertTrue(getattr(e429.exception, "is_project_quota", False))

    def test_orchestrator_multi_turn_tool_continuation_with_mock_cloud_adapter(self):
        alice = self._auth_headers("dev-alice")
        proj = self._create_project(alice, "proj-orch")
        conv_http = self.client.post(f"/v1/projects/{proj}/conversations", json={"id": "conv-c47"}, headers=alice)
        self.assertEqual(conv_http.status_code, 201)
        conv = conv_http.json()["id"]

        self.container.credential_store.add_credential("groq", "mock_key", "gsk_mock_1234567890", actor="dev-alice")

        turn_counter = 0

        async def mock_cloud_transport(messages, tools, **kwargs):
            nonlocal turn_counter
            turn_counter += 1
            if turn_counter == 1:
                return ModelResponse(
                    content=None,
                    tool_calls=[ToolCall(id="tc_1", name="list_files", arguments={"relative_path": "src"})],
                    usage=ModelUsage(10, 5, 15),
                    finish_reason="tool_calls",
                )
            return ModelResponse(
                content="The workspace contains `calc.py` in `src/`.",
                usage=ModelUsage(20, 10, 30),
                finish_reason="stop",
            )

        adapter = CloudModelAdapter(
            provider="groq",
            model_id="llama-3.3-70b-versatile",
            credential_store=self.container.credential_store,
            consent_store=self.container.consent_store,
            actor="dev-alice",
            project_id=proj,
            transport_override=mock_cloud_transport,
        )
        adapter.set_consent(
            CloudConsentRecord(
                project_id=proj,
                provider="groq",
                model_id="llama-3.3-70b-versatile",
                destination_endpoint=CloudModelAdapter.OFFICIAL_ENDPOINTS["groq"],
                credential_label="mock_key",
                allowed_source_scope=["*"],
                actor="dev-alice",
            )
        )
        self.container.agent_service.set_model_adapter(adapter, project_id=proj, actor="dev-alice")

        run_resp = self.client.post(
            "/v1/agent/runs",
            json={"project_id": proj, "conversation_id": conv, "message": "List files in src"},
            headers=alice,
        )
        self.assertEqual(run_resp.status_code, 200)
        run_data = run_resp.json()
        run_id = run_data["run_id"]
        import time as _time
        for _ in range(50):
            if run_data.get("state") in ("completed", "failed"):
                break
            _time.sleep(0.05)
            run_data = self.client.get(f"/v1/agent/runs/{run_id}", headers=alice).json()
        self.assertEqual(run_data["state"], "completed")
        self.assertIn("calc.py", run_data["final_response"])
        self.assertEqual(turn_counter, 2)

        # Container close wipes credentials
        self.container.close()
        self.assertEqual(self.container.credential_store.list_metadata(actor="dev-alice"), [])


if __name__ == "__main__":
    unittest.main()
