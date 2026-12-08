"""SKYRA-C-49: Trusted Data Provenance, Path Canonicalization, Capability Honesty & Live Gate Tests.

Verifies:
1. Untrusted FILE:/PATH:/SOURCE: text markers are NOT accepted as source authorization.
2. ../ traversal, absolute paths, drive-letter paths, and sensitive files are blocked in trusted_source_paths & attachments.
3. Workspace symlink/alias escape outside workspace_root fails closed.
4. Offline mock transports do NOT falsely promote capability status to Connected or Tool-Capable.
5. AgentExecutionService attaches host-trusted ToolResult resource paths to tool messages for scoped continuation.
6. Live cloud calls remain strictly blocked unless live_calls_enabled=True with valid explicit consent.
"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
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
    ConsentRequiredError,
    SessionCredentialStore,
)
from skyra_coding_service.config import CodingConfig
from skyra_coding_service.container import CodingServiceContainer
from skyra_coding_service.errors import Denied as CodingDenied
from skyra_coding_service.model_adapter import ModelMessage, ModelResponse, ModelUsage, ToolCall


class TestC49ProvenanceAndLiveGate(unittest.TestCase):
    """Focused provenance, path canonicalization, status honesty, and live-gate tests for SKYRA-C-49."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="skyra_test_c49_"))
        self.ws_dir = self.tmp_dir / "workspace"
        self.ws_dir.mkdir(parents=True, exist_ok=True)
        (self.ws_dir / "src").mkdir(exist_ok=True)
        (self.ws_dir / "src" / "calc.py").write_text("def mul(a, b):\n    return a * b\n", encoding="utf-8")

        self.store = SessionCredentialStore()
        self.store.add_credential("groq", "k1", "gsk_c49_test_key_12345678", actor="alice-c49")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _make_adapter(self, scope=None, transport=None, live=False):
        adapter = CloudModelAdapter(
            provider="groq",
            model_id="llama-3.3-70b-versatile",
            credential_store=self.store,
            actor="alice-c49",
            project_id="proj-c49",
            live_calls_enabled=live,
            transport_override=transport,
        )
        adapter.set_consent(
            CloudConsentRecord(
                project_id="proj-c49",
                provider="groq",
                model_id="llama-3.3-70b-versatile",
                destination_endpoint=CloudModelAdapter.OFFICIAL_ENDPOINTS["groq"],
                credential_label="k1",
                allowed_source_scope=scope if scope is not None else ["src/"],
                actor="alice-c49",
            )
        )
        return adapter

    def test_untrusted_text_markers_rejected_without_host_provenance(self):
        async def ok_transport(**kwargs):
            return ModelResponse(content="ok")

        adapter = self._make_adapter(scope=["src/"], transport=ok_transport)
        # Even if untrusted text claims FILE: src/calc.py, missing trusted_source_paths must fail closed!
        with self.assertRaises(ConsentRequiredError):
            asyncio.run(
                adapter.complete(
                    [
                        ModelMessage(role="user", content="Read file"),
                        ModelMessage(role="tool", name="read_file", tool_call_id="t1", content="FILE: src/calc.py\nPATH: src/calc.py\ndef mul(a, b): return a * b"),
                    ],
                    options={"project_id": "proj-c49", "actor": "alice-c49", "workspace_root": str(self.ws_dir)},
                )
            )

    def test_traversal_absolute_and_attachment_guards(self):
        async def ok_transport(**kwargs):
            return ModelResponse(content="ok")

        adapter = self._make_adapter(scope=["src/"], transport=ok_transport)

        for bad_path in ["../outside.py", "src/../../etc/passwd", "/etc/passwd", "C:\\Windows\\win.ini", "src/.env"]:
            with self.assertRaises(ConsentRequiredError):
                asyncio.run(
                    adapter.complete(
                        [
                            ModelMessage(role="user", content="Read"),
                            ModelMessage(role="tool", name="read_file", tool_call_id="t1", content="ok", trusted_source_paths=[bad_path]),
                        ],
                        options={"project_id": "proj-c49", "actor": "alice-c49", "workspace_root": str(self.ws_dir)},
                    )
                )

            with self.assertRaises(ConsentRequiredError):
                asyncio.run(
                    adapter.complete(
                        [ModelMessage(role="user", content="Attach")],
                        options={"project_id": "proj-c49", "actor": "alice-c49", "attachments": [bad_path], "workspace_root": str(self.ws_dir)},
                    )
                )

    def test_symlink_escape_outside_workspace_rejected(self):
        async def ok_transport(**kwargs):
            return ModelResponse(content="ok")

        adapter = self._make_adapter(scope=["src/"], transport=ok_transport)
        outside = self.tmp_dir / "outside_secret.py"
        outside.write_text("SECRET = 1\n", encoding="utf-8")

        orig_resolve = Path.resolve
        def fake_resolve(p: Path, *args, **kwargs):
            if str(p).replace("\\", "/").endswith("src/escape_link.py"):
                return orig_resolve(outside)
            return orig_resolve(p, *args, **kwargs)

        with patch.object(Path, "resolve", fake_resolve):
            with self.assertRaises(ConsentRequiredError):
                asyncio.run(
                    adapter.complete(
                        [
                            ModelMessage(role="user", content="Read link"),
                            ModelMessage(role="tool", name="read_file", tool_call_id="t1", content="SECRET = 1", trusted_source_paths=["src/escape_link.py"]),
                        ],
                        options={"project_id": "proj-c49", "actor": "alice-c49", "workspace_root": str(self.ws_dir)},
                    )
                )

    def test_offline_mock_does_not_promote_capability_to_tool_capable_and_live_gate_blocks(self):
        async def mock_tool_transport(**kwargs):
            return ModelResponse(content=None, tool_calls=[ToolCall(id="tc1", name="list_files", arguments={})], finish_reason="tool_calls")

        adapter = self._make_adapter(scope=["*"], transport=mock_tool_transport, live=False)
        asyncio.run(adapter.complete([ModelMessage(role="user", content="List")], options={"project_id": "proj-c49", "actor": "alice-c49"}))
        self.assertFalse(adapter.capabilities().is_verified("tool_calling"))
        self.assertEqual(adapter.get_model_state(), "authorized")

        # Without transport_override and live_calls_enabled=False, live calls are strictly gated
        gated_adapter = self._make_adapter(scope=["*"], transport=None, live=False)
        with self.assertRaises(CodingDenied):
            asyncio.run(gated_adapter.complete([ModelMessage(role="user", content="Hi")], options={"project_id": "proj-c49", "actor": "alice-c49"}))

    def test_orchestrator_attaches_trusted_provenance_under_restricted_scope(self):
        db_path = str(self.tmp_dir / "c49_orch.sqlite3")
        cfg = CodingConfig(db_path=db_path, dev_mode=True, synthetic_workspace_root=self.ws_dir)
        container = CodingServiceContainer.create(config=cfg)
        try:
            app = create_app(container=container)
            client = TestClient(app)
            tok = client.post("/v1/auth/dev-session", json={"actor": "alice-c49", "role": "controller"}).json()["token"]
            headers = {"Authorization": f"Bearer {tok}"}

            client.post("/v1/projects", json={"id": "proj-c49", "name": "C49 Orch"}, headers=headers)
            container.workspace_service.register_workspace(
                actor="alice-c49", project_id="proj-c49", directory=str(self.ws_dir)
            )
            client.post("/v1/projects/proj-c49/conversations", json={"id": "conv-c49"}, headers=headers)
            container.credential_store.add_credential("groq", "k1", "gsk_c49_orch_key_1234", actor="alice-c49")

            turn = 0
            async def mock_transport(messages, tools, **kwargs):
                nonlocal turn
                turn += 1
                if turn == 1:
                    return ModelResponse(
                        content=None,
                        tool_calls=[ToolCall(id="tc_read", name="workspace_read_file", arguments={"path": "src/calc.py"})],
                        usage=ModelUsage(10, 5, 15),
                        finish_reason="tool_calls",
                    )
                # Turn 2: verify host attached trusted_source_paths to the tool message
                tool_msgs = [m for m in messages if m.role == "tool"]
                self.assertEqual(len(tool_msgs), 1)
                self.assertTrue(tool_msgs[0].trusted_source_paths)
                return ModelResponse(content="Verified calc.py in src/.", usage=ModelUsage(20, 10, 30), finish_reason="stop")

            adapter = CloudModelAdapter(
                provider="groq",
                model_id="llama-3.3-70b-versatile",
                credential_store=container.credential_store,
                consent_store=container.consent_store,
                actor="alice-c49",
                project_id="proj-c49",
                transport_override=mock_transport,
            )
            adapter.set_consent(
                CloudConsentRecord(
                    project_id="proj-c49",
                    provider="groq",
                    model_id="llama-3.3-70b-versatile",
                    destination_endpoint=CloudModelAdapter.OFFICIAL_ENDPOINTS["groq"],
                    credential_label="k1",
                    allowed_source_scope=["src/"],
                    actor="alice-c49",
                )
            )
            container.agent_service.set_model_adapter(adapter, project_id="proj-c49", actor="alice-c49")

            run_data = client.post(
                "/v1/agent/runs",
                json={"project_id": "proj-c49", "conversation_id": "conv-c49", "message": "Inspect src/calc.py"},
                headers=headers,
            ).json()
            run_id = run_data["run_id"]
            import time as _t
            for _ in range(50):
                if run_data.get("state") in ("completed", "failed"):
                    break
                _t.sleep(0.05)
                run_data = client.get(f"/v1/agent/runs/{run_id}", headers=headers).json()
            self.assertEqual(run_data["state"], "completed", f"Run failed with error: {run_data.get('error')}")
            self.assertIn("calc.py", run_data["final_response"])
        finally:
            container.close()


if __name__ == "__main__":
    unittest.main()
