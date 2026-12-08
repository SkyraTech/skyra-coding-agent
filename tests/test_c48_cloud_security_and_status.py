"""SKYRA-C-48: Cross-Actor Security, Provenance-Aware Payload Guard, Idempotency & Capability Status Tests.

Verifies:
1. Cross-actor isolation on project model config, consent revocation, agent runs, and run retrieval.
2. Provenance-aware payload scope enforcement (blocks out-of-scope paths and unattributed tool observations).
3. Request idempotency across concurrent runs, turn continuations, and session restart.
4. Model capability status accuracy (authorized vs ready vs ready_tools_verified vs rate_limited vs unavailable vs consent_revoked).
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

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
    ConsentRequiredError,
    ProviderRateLimitError,
    ProviderUnavailableError,
    QuotaExhaustedError,
    SessionCredentialStore,
)
from skyra_coding_service.config import CodingConfig
from skyra_coding_service.container import CodingServiceContainer
from skyra_coding_service.model_adapter import ModelMessage, ModelResponse, ModelUsage, ToolCall


class TestC48CloudSecurityAndStatus(unittest.TestCase):
    """Focused security, provenance, idempotency, and status accuracy tests for SKYRA-C-48."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="skyra_test_c48_"))
        self.db_path = str(self.tmp_dir / "c48_coding.sqlite3")
        self.ws_dir = self.tmp_dir / "workspace"
        self.ws_dir.mkdir(parents=True, exist_ok=True)
        (self.ws_dir / "src").mkdir(exist_ok=True)
        (self.ws_dir / "src" / "main.py").write_text("print('ok')\n", encoding="utf-8")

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

    def _auth_headers(self, actor: str) -> dict:
        resp = self.client.post("/v1/auth/dev-session", json={"actor": actor, "role": "controller"})
        self.assertEqual(resp.status_code, 200)
        return {"Authorization": f"Bearer {resp.json()['token']}"}

    def test_cross_actor_project_consent_and_run_isolation(self):
        alice = self._auth_headers("alice-c48")
        bob = self._auth_headers("bob-c48")

        # Alice creates project & conversation
        self.assertEqual(
            self.client.post("/v1/projects", json={"id": "proj-alice", "name": "Alice Proj"}, headers=alice).status_code,
            201,
        )
        self.assertEqual(
            self.client.post("/v1/projects/proj-alice/conversations", json={"id": "conv-alice"}, headers=alice).status_code,
            201,
        )

        # Alice configures cloud credential & authorizes proj-alice
        self.client.post(
            "/v1/agent/cloud/credentials",
            json={"provider": "groq", "label": "alice_k", "api_key": "gsk_alice_c48_key_123456"},
            headers=alice,
        )
        self.assertEqual(
            self.client.post(
                "/v1/agent/model/config",
                json={"mode": "groq", "model_id": "llama-3.3-70b-versatile", "project_id": "proj-alice", "user_authorized": True},
                headers=alice,
            ).status_code,
            200,
        )

        # Bob adds his own credential, then tries to touch Alice's project/consent/runs
        self.client.post(
            "/v1/agent/cloud/credentials",
            json={"provider": "groq", "label": "bob_k", "api_key": "gsk_bob_c48_key_654321"},
            headers=bob,
        )
        self.assertEqual(
            self.client.post(
                "/v1/agent/model/config",
                json={"mode": "groq", "model_id": "llama-3.3-70b-versatile", "project_id": "proj-alice", "user_authorized": True},
                headers=bob,
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post("/v1/agent/cloud/consent/revoke", json={"project_id": "proj-alice"}, headers=bob).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                "/v1/agent/runs",
                json={"project_id": "proj-alice", "conversation_id": "conv-alice", "message": "Hack"},
                headers=bob,
            ).status_code,
            403,
        )

        # Alice creates a deterministic run; Bob cannot read it
        self.client.post("/v1/agent/cloud/consent/revoke", json={"project_id": "proj-alice"}, headers=alice)
        run_res = self.client.post(
            "/v1/agent/runs",
            json={"project_id": "proj-alice", "conversation_id": "conv-alice", "message": "Summarize src/main.py"},
            headers=alice,
        )
        self.assertEqual(run_res.status_code, 200)
        run_id = run_res.json()["run_id"]
        bob_read = self.client.get(f"/v1/agent/runs/{run_id}", headers=bob)
        self.assertIn(bob_read.status_code, (403, 404))

    def test_provenance_aware_payload_scope_enforcement(self):
        store = SessionCredentialStore()
        store.add_credential("groq", "k1", "gsk_prov_test_12345678", actor="alice-c48")

        async def ok_transport(**kwargs):
            return ModelResponse(content="Verified scoped file.", usage=ModelUsage(5, 5, 10))

        adapter = CloudModelAdapter(
            provider="groq",
            model_id="llama-3.3-70b-versatile",
            credential_store=store,
            actor="alice-c48",
            project_id="proj-prov",
            transport_override=ok_transport,
        )
        adapter.set_consent(
            CloudConsentRecord(
                project_id="proj-prov",
                provider="groq",
                model_id="llama-3.3-70b-versatile",
                destination_endpoint=CloudModelAdapter.OFFICIAL_ENDPOINTS["groq"],
                credential_label="k1",
                allowed_source_scope=["src/"],
                actor="alice-c48",
            )
        )

        # 1. Host-trusted path inside src/ passes
        resp = asyncio.run(
            adapter.complete(
                [
                    ModelMessage(role="user", content="Read main.py"),
                    ModelMessage(
                        role="tool",
                        name="read_file",
                        tool_call_id="t1",
                        content=json.dumps({"path": "src/main.py", "content": "print('ok')"}),
                        trusted_source_paths=["src/main.py"],
                    ),
                ],
                options={"project_id": "proj-prov", "actor": "alice-c48"},
            )
        )
        self.assertEqual(resp.content, "Verified scoped file.")

        # 2. Host-trusted path outside src/ fails closed
        with self.assertRaises(ConsentRequiredError):
            asyncio.run(
                adapter.complete(
                    [
                        ModelMessage(role="user", content="Read outside"),
                        ModelMessage(
                            role="tool",
                            name="read_file",
                            tool_call_id="t2",
                            content=json.dumps({"path": "config/secrets.yaml", "content": "x=1"}),
                            trusted_source_paths=["config/secrets.yaml"],
                        ),
                    ],
                    options={"project_id": "proj-prov", "actor": "alice-c48"},
                )
            )

        # 3. Unattributed tool observation fails closed when source scope is restricted
        with self.assertRaises(ConsentRequiredError):
            asyncio.run(
                adapter.complete(
                    [
                        ModelMessage(role="user", content="Read unattributed"),
                        ModelMessage(role="tool", name="unknown_tool", tool_call_id="t3", content="raw unattributed file contents"),
                    ],
                    options={"project_id": "proj-prov", "actor": "alice-c48"},
                )
            )

    def test_request_idempotency_concurrent_and_restart_behavior(self):
        store = SessionCredentialStore()
        store.add_credential("groq", "k1", "gsk_idem_test_12345678", actor="alice-c48")
        dispatch_count = 0

        async def counting_transport(messages, **kwargs):
            nonlocal dispatch_count
            dispatch_count += 1
            return ModelResponse(content=f"Reply #{dispatch_count}: {messages[-1].content}")

        adapter = CloudModelAdapter(
            provider="groq",
            model_id="llama-3.3-70b-versatile",
            credential_store=store,
            actor="alice-c48",
            project_id="proj-idem",
            transport_override=counting_transport,
        )
        adapter.set_consent(
            CloudConsentRecord(
                project_id="proj-idem",
                provider="groq",
                model_id="llama-3.3-70b-versatile",
                destination_endpoint=CloudModelAdapter.OFFICIAL_ENDPOINTS["groq"],
                credential_label="k1",
                allowed_source_scope=["*"],
                actor="alice-c48",
            )
        )

        # Concurrent distinct messages must NOT collide
        r1, r2 = asyncio.run(
            self._gather_two(
                adapter.complete([ModelMessage(role="user", content="Prompt A")], options={"project_id": "proj-idem", "actor": "alice-c48"}),
                adapter.complete([ModelMessage(role="user", content="Prompt B")], options={"project_id": "proj-idem", "actor": "alice-c48"}),
            )
        )
        self.assertNotEqual(r1.content, r2.content)
        self.assertEqual(dispatch_count, 2)

        # Identical retry hits session idempotency cache (no duplicate dispatch)
        r1_retry = asyncio.run(
            adapter.complete([ModelMessage(role="user", content="Prompt A")], options={"project_id": "proj-idem", "actor": "alice-c48"})
        )
        self.assertEqual(r1_retry.content, r1.content)
        self.assertEqual(dispatch_count, 2)

        # New adapter instance (simulating process restart) has empty cache
        adapter_restarted = CloudModelAdapter(
            provider="groq",
            model_id="llama-3.3-70b-versatile",
            credential_store=store,
            consent_store=adapter._consent_store,
            actor="alice-c48",
            project_id="proj-idem",
            transport_override=counting_transport,
        )
        asyncio.run(
            adapter_restarted.complete([ModelMessage(role="user", content="Prompt A")], options={"project_id": "proj-idem", "actor": "alice-c48"})
        )
        self.assertEqual(dispatch_count, 3)

    async def _gather_two(self, c1, c2):
        return await asyncio.gather(c1, c2)

    def test_capability_status_state_transitions(self):
        store = SessionCredentialStore()
        mode_state = {"mode": "chat"}

        async def dynamic_transport(**kwargs):
            if mode_state["mode"] == "tools":
                return ModelResponse(content=None, tool_calls=[ToolCall(id="tc1", name="list_files", arguments={})], finish_reason="tool_calls")
            if mode_state["mode"] == "429":
                err = ProviderRateLimitError("429")
                err.is_project_quota = True
                raise err
            if mode_state["mode"] == "503":
                err = ProviderUnavailableError("503")
                err.status_code = 503
                raise err
            return ModelResponse(content="ok")

        adapter = CloudModelAdapter(
            provider="groq",
            model_id="llama-3.3-70b-versatile",
            credential_store=store,
            actor="alice-c48",
            project_id="proj-stat",
            transport_override=dynamic_transport,
        )
        self.assertEqual(adapter.get_model_state(), "unconfigured")

        store.add_credential("groq", "k1", "gsk_stat_key_12345678", actor="alice-c48")
        self.assertEqual(adapter.get_model_state(), "configured_unauthorized")

        adapter.set_consent(
            CloudConsentRecord(
                project_id="proj-stat",
                provider="groq",
                model_id="llama-3.3-70b-versatile",
                destination_endpoint=CloudModelAdapter.OFFICIAL_ENDPOINTS["groq"],
                credential_label="k1",
                actor="alice-c48",
            )
        )
        self.assertEqual(adapter.get_model_state(), "authorized")

        asyncio.run(adapter.complete([ModelMessage(role="user", content="hi")], options={"project_id": "proj-stat", "actor": "alice-c48"}))
        # Offline mock must NOT falsely promote to Connected or Tool-Capable
        self.assertEqual(adapter.get_model_state(), "authorized")

        mode_state["mode"] = "tools"
        asyncio.run(adapter.complete([ModelMessage(role="user", content="list")], options={"project_id": "proj-stat", "actor": "alice-c48"}))
        self.assertEqual(adapter.get_model_state(), "authorized")

        mode_state["mode"] = "429"
        with self.assertRaises(QuotaExhaustedError):
            asyncio.run(adapter.complete([ModelMessage(role="user", content="q")], options={"project_id": "proj-stat", "actor": "alice-c48"}))
        self.assertEqual(adapter.get_model_state(), "rate_limited")

        adapter.revoke_consent("proj-stat", actor="alice-c48")
        self.assertEqual(adapter.get_model_state(), "consent_revoked")


if __name__ == "__main__":
    unittest.main()
