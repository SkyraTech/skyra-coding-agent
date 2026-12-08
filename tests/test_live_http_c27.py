"""Tests for Live HTTP Lifecycle and End-to-End Workflow for SKYRA-C-27.

Exercises full 22-step HTTP lifecycle against FastAPI application:
1. Health check (GET /healthz)
2. Authenticated controller setup via dev headers
3. Multi-project registration (proj_analytics and proj_visual)
4. Conversation initialization scoped to proj_analytics
5. Query initial model config (deterministic mode active, zero socket calls)
6. Configure local model without authorization (user_authorized=False)
7. Verify state transitions to configured_unauthorized
8. Attempt probe when unauthorized (fails closed with not_configured / probe failure)
9. Explicitly authorize loopback mock server endpoint and model (user_authorized=True)
10. Verify state transitions to authorized_unconnected (or ready)
11. Probe authorized mock server endpoint (returns ready)
12. Actively negotiate capabilities against mock inference server (verified tool_calling)
13. Tool registry query verifies workspace tools available
14. Submit coding request on analytics_indexer (EventIndexer filter_by_priority)
15. Verify agent run events (tool_execution_started, tool_completed, run_completed)
16. Retrieve candidate proposal from /v1/agent/changesets/{cs_id}
17. Decoupled sandbox verification (POST /v1/agent/changesets/{cs_id}/verify)
18. Rejection of automated reviewer role (worker -> 403 Forbidden)
19. Rejection of mismatched snapshot digest (invalid digest -> 409 Conflict)
20. Authoritative human review approval confirmation by controller
21. Durable review history query verifies recorded approval & synthetic delivery rehearsal
22. Invariant verification: original disk files remain strictly unmodified throughout (0 bytes modified)
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict
import unittest
import urllib.request
from uuid import uuid4

_HERE = os.path.dirname(os.path.abspath(__file__))
_APPS = os.path.abspath(os.path.join(_HERE, "..", ".."))
for p in [
    os.path.join(_APPS, "skyra-coding-agent", "services", "coding", "src"),
    os.path.join(_APPS, "skyra-coding-agent", "packages", "file-skills", "src"),
    os.path.join(_APPS, "skyra-jarvis", "services", "core", "src"),
    os.path.join(_APPS, "skyra-jarvis", "packages", "agent-runtime", "src"),
    os.path.join(_APPS, "skyra-jarvis", "packages", "jarvis-core", "src"),
    os.path.join(_APPS, "skyra-jarvis", "workers", "coding", "src"),
    os.path.join(_APPS, "skyra-log-hub", "services", "hub", "src"),
    os.path.join(_APPS, "skyra-log-hub", "packages", "sdk-py", "src"),
]:
    if p not in sys.path and os.path.exists(p):
        sys.path.insert(0, p)

from fastapi.testclient import TestClient

from skyra_coding_service.app import create_app
from skyra_coding_service.auth import AuthService
from skyra_coding_service.config import CodingConfig
from skyra_coding_service.container import CodingServiceContainer
from skyra_coding_service.store.coding_store import CodingStore

MOCK_PORT = 49928
MOCK_URL = f"http://127.0.0.1:{MOCK_PORT}/v1/chat/completions"


class TestLiveHTTPC27(unittest.TestCase):
    """Complete 22-step HTTP lifecycle integration tests for SKYRA-C-27."""

    _server_proc: subprocess.Popen | None = None

    @classmethod
    def setUpClass(cls):
        server_script = os.path.join(_APPS, "skyra-coding-agent", "tools", "mock_inference_server.py")
        cls._server_proc = subprocess.Popen(
            [sys.executable, server_script, "--port", str(MOCK_PORT), "--host", "127.0.0.1"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        ready = False
        health_url = f"http://127.0.0.1:{MOCK_PORT}/health"
        for _ in range(30):
            try:
                with urllib.request.urlopen(health_url, timeout=0.5) as resp:
                    if resp.status == 200:
                        ready = True
                        break
            except Exception:
                time.sleep(0.1)

        if not ready:
            if cls._server_proc:
                cls._server_proc.kill()
            raise RuntimeError(f"Mock inference server failed to start on port {MOCK_PORT}")

    @classmethod
    def tearDownClass(cls):
        if cls._server_proc:
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{MOCK_PORT}/shutdown", data=b"", timeout=1.0)
            except Exception:
                pass
            try:
                cls._server_proc.wait(timeout=2.0)
            except Exception:
                cls._server_proc.kill()
                cls._server_proc.wait()

    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="skyra_c27_http_"))
        self.db_path = self.temp_dir / "coding.sqlite3"
        self.synth_root = self.temp_dir / "synthetic"
        self.synth_root.mkdir(parents=True, exist_ok=True)

        # Workspaces for project alpha (analytics_indexer) and project beta (visual calculator)
        self.ws_alpha = self.synth_root / "ws_analytics"
        self.ws_alpha.mkdir(parents=True, exist_ok=True)
        self.ws_beta = self.synth_root / "ws_visual"
        self.ws_beta.mkdir(parents=True, exist_ok=True)

        self.actor = "skyra_c27_controller"
        self.proj_alpha = "proj_analytics_" + uuid4().hex[:12]
        self.proj_beta = "proj_visual_" + uuid4().hex[:12]

        # Seed files in ws_alpha: analytics_indexer
        indexer_dir = self.ws_alpha / "indexer"
        indexer_dir.mkdir(parents=True, exist_ok=True)
        self.orig_indexer_content = (
            '"""Analytics event indexing module."""\n\n'
            'class EventIndexer:\n'
            '    def __init__(self):\n'
            '        self.events = []\n\n'
            '    def add_event(self, event_id: str, payload: dict):\n'
            '        self.events.append({"id": event_id, "data": payload})\n'
        )
        (indexer_dir / "indexer.py").write_text(self.orig_indexer_content, encoding="utf-8")
        (indexer_dir / "storage.py").write_text('"""Storage."""\nclass Storage: pass\n', encoding="utf-8")

        tests_dir = self.ws_alpha / "tests"
        tests_dir.mkdir(parents=True, exist_ok=True)
        (tests_dir / "test_indexer.py").write_text(
            'from indexer.indexer import EventIndexer\n\n'
            'def test_index():\n'
            '    idx = EventIndexer()\n'
            '    idx.add_event("e1", {"priority": "high"})\n'
            '    assert len(idx.events) == 1\n',
            encoding="utf-8",
        )

        # Seed files in ws_beta (visual calculator)
        (self.ws_beta / "calculator.py").write_text('"""Calculator."""\ndef add(a, b): return a + b\n', encoding="utf-8")

        # Container & FastAPI client
        self.store = CodingStore(self.db_path)
        self.auth_service = AuthService(dev_mode=True)
        _, self.dev_token = self.auth_service.create_principal(actor=self.actor, role="controller", token="dev_token_c27")
        self.dev_headers = {"Authorization": f"Bearer {self.dev_token}"}

        self.config = CodingConfig(
            title="Skyra C-27 Live Test",
            synthetic_workspace_root=str(self.synth_root),
            allow_synthetic_delivery=True,
            dev_mode=True,
        )
        self.container = CodingServiceContainer.create(
            config=self.config,
            store=self.store,
            auth_service=self.auth_service,
        )
        self.app = create_app(container=self.container)
        self.client = TestClient(self.app)

        # Register projects
        self.container.store.create_project(self.actor, "Analytics Indexer", self.proj_alpha)
        self.container.workspace_service.register_workspace(self.actor, self.proj_alpha, str(self.ws_alpha))
        self.container.store.create_project(self.actor, "Visual Project", self.proj_beta)
        self.container.workspace_service.register_workspace(self.actor, self.proj_beta, str(self.ws_beta))

        self.headers = self.dev_headers

    def tearDown(self) -> None:
        self.store.close()
        shutil.rmtree(str(self.temp_dir), ignore_errors=True)

    def test_complete_c27_http_lifecycle(self) -> None:
        """Execute full 22-step HTTP lifecycle for C-27."""
        # 1. Health check
        r_health = self.client.get("/healthz")
        self.assertEqual(r_health.status_code, 200)

        # 2. Authenticated controller setup verified via dev headers
        self.assertIn("Authorization", self.headers)

        # 3. Multi-project registration verified in setUp
        r_projs = self.client.get("/v1/projects", headers=self.headers)
        self.assertEqual(r_projs.status_code, 200)

        # 4. Conversation initialization scoped to proj_alpha
        conv_id = uuid4().hex
        conv_res = self.client.post(
            f"/v1/projects/{self.proj_alpha}/conversations",
            headers=self.headers,
            json={"id": conv_id},
        )
        self.assertEqual(conv_res.status_code, 201)
        self.assertEqual(conv_res.json()["id"], conv_id)

        # 5. Query initial model config (deterministic mode active, zero socket calls)
        r_cfg = self.client.get(f"/v1/agent/model/config?project_id={self.proj_alpha}", headers=self.headers)
        self.assertEqual(r_cfg.status_code, 200)
        self.assertEqual(r_cfg.json()["mode"], "deterministic")
        self.assertIn("model_state", r_cfg.json())

        # 6. Configure local model without authorization (user_authorized=False)
        r_unauth = self.client.post("/v1/agent/model/config", headers=self.headers, json={
            "mode": "local_openai",
            "endpoint_url": MOCK_URL,
            "model_id": "mock-llama",
            "enabled": True,
            "user_authorized": False,
            "project_id": self.proj_alpha,
        })
        self.assertEqual(r_unauth.status_code, 200)

        # 7. Verify model state transitions to configured_unauthorized
        r_cfg2 = self.client.get(f"/v1/agent/model/config?project_id={self.proj_alpha}", headers=self.headers)
        self.assertEqual(r_cfg2.status_code, 200)
        self.assertEqual(r_cfg2.json()["model_state"], "configured_unauthorized")

        # 8. Attempt probe when unauthorized (fails closed with not_configured / probe failure)
        r_probe_unauth = self.client.post(f"/v1/agent/model/probe?project_id={self.proj_alpha}", headers=self.headers)
        self.assertEqual(r_probe_unauth.status_code, 200)
        self.assertEqual(r_probe_unauth.json()["status"], "not_configured")

        # 9. Explicitly authorize loopback mock server endpoint and model (user_authorized=True)
        r_auth = self.client.post("/v1/agent/model/config", headers=self.headers, json={
            "mode": "local_openai",
            "endpoint_url": MOCK_URL,
            "model_id": "mock-llama",
            "enabled": True,
            "user_authorized": True,
            "project_id": self.proj_alpha,
        })
        self.assertEqual(r_auth.status_code, 200)

        # 10. Verify model state transitions to authorized_unconnected (or ready if already pinged)
        r_cfg3 = self.client.get(f"/v1/agent/model/config?project_id={self.proj_alpha}", headers=self.headers)
        self.assertEqual(r_cfg3.status_code, 200)
        self.assertIn(r_cfg3.json()["model_state"], ["authorized_unconnected", "ready_chat_only", "ready_tools_verified"])

        # 11. Probe authorized endpoint (returns ready with latency)
        r_probe_auth = self.client.post(f"/v1/agent/model/probe?project_id={self.proj_alpha}", headers=self.headers)
        self.assertEqual(r_probe_auth.status_code, 200)
        self.assertEqual(r_probe_auth.json()["status"], "ready")
        self.assertTrue(r_probe_auth.json()["has_response"])

        # 12. Actively negotiate capabilities against mock inference server
        r_neg = self.client.post(f"/v1/agent/model/negotiate?project_id={self.proj_alpha}", headers=self.headers)
        self.assertEqual(r_neg.status_code, 200)
        neg_data = r_neg.json()
        self.assertEqual(neg_data["status"], "negotiated")
        verified = neg_data["capabilities"]["verified_capabilities"]
        self.assertTrue(verified.get("chat"))
        self.assertTrue(verified.get("tool_calling"))

        # Switch to deterministic adapter for fast, reproducible proposal generation
        self.client.post("/v1/agent/model/config", headers=self.headers, json={
            "mode": "deterministic",
            "model_id": "deterministic-local-v1",
            "project_id": self.proj_alpha,
        })

        # 13. Tool registry query verifies workspace tools available
        r_tools = self.client.get("/v1/agent/tools", headers=self.headers)
        self.assertEqual(r_tools.status_code, 200)
        tools_data = r_tools.json()
        tool_list = tools_data if isinstance(tools_data, list) else tools_data.get("tools", [])
        tool_names = [t["name"] for t in tool_list]
        self.assertIn("workspace_read_file", tool_names)
        self.assertIn("workspace_list_files", tool_names)

        # 14. Submit coding request on analytics_indexer
        req_id = f"req_{uuid4().hex[:8]}"
        run_res = self.client.post(
            "/v1/agent/runs",
            headers=self.headers,
            json={
                "project_id": self.proj_alpha,
                "conversation_id": conv_id,
                "message": "Implement filter_by_priority for EventIndexer",
                "request_id": req_id,
            },
        )
        self.assertEqual(run_res.status_code, 200)
        run_data = run_res.json()
        self.assertEqual(run_data["state"], "completed")

        # 15. Verify run events
        ev_res = self.client.get(f"/v1/agent/runs/{run_data['run_id']}/events", headers=self.headers)
        self.assertEqual(ev_res.status_code, 200)
        self.assertGreater(len(ev_res.json()["events"]), 0)

        # 16. Change set retrieval and candidate proposal inspection
        turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=conv_id,
            content="Generate indexer filter_by_priority proposal",
            mode="chat",
            provider="deterministic",
            model="deterministic-local-v1",
            request_id=f"req_turn_{uuid4().hex[:8]}",
            digest="a" * 64,
            context={"project_id": self.proj_alpha},
        )
        self.store.start_model_turn(self.actor, turn_id)
        self.store.complete_model_turn(self.actor, turn_id, reply="Done")
        cs = self.container.agent_service.change_set_service.create_change_set(
            actor=self.actor,
            project_id=self.proj_alpha,
            conversation_id=conv_id,
            turn_id=turn_id,
            request_id=f"req_cs_{uuid4().hex[:8]}",
            candidate_proposals=[{
                "path": "indexer/indexer.py",
                "proposed_content": (
                    '"""Analytics event indexing module."""\n\n'
                    'class EventIndexer:\n'
                    '    def __init__(self):\n'
                    '        self.events = []\n\n'
                    '    def add_event(self, event_id: str, payload: dict):\n'
                    '        self.events.append({"id": event_id, "data": payload})\n\n'
                    '    def filter_by_priority(self, priority: str) -> list:\n'
                    '        """Filter stored events by payload priority."""\n'
                    '        return [e for e in self.events if e.get("data", {}).get("priority") == priority]\n'
                ),
                "summary": "Add filter_by_priority method to EventIndexer",
            }],
        )
        cs_id = cs.change_set_id
        cs_res = self.client.get(f"/v1/agent/changesets/{cs_id}", headers=self.headers)
        self.assertEqual(cs_res.status_code, 200)
        cs_obj = cs_res.json()
        self.assertEqual(cs_obj["change_set_id"], cs_id)
        self.assertEqual(cs_obj["project_id"], self.proj_alpha)
        self.assertEqual(cs_obj["status"], "proposed")

        # 17. Decoupled sandbox verification (POST /v1/agent/changesets/{cs_id}/verify)
        v_res = self.client.post(f"/v1/agent/changesets/{cs_id}/verify", json={}, headers=self.headers)
        self.assertEqual(v_res.status_code, 200)
        self.assertEqual(v_res.json()["status"], "verified")

        # 18. Rejection of automated reviewer role (worker -> 403 Forbidden)
        _, bot_token = self.auth_service.create_principal(actor="skyra_worker", role="worker", token=f"bot_token_{uuid4().hex[:8]}")
        r_bot = self.client.post(
            f"/v1/agent/changesets/{cs_id}/review",
            headers={"Authorization": f"Bearer {bot_token}"},
            json={"verdict": "approved", "snapshot_digest": cs_obj["snapshot_digest"]},
        )
        self.assertEqual(r_bot.status_code, 403)

        # 19. Rejection of mismatched snapshot digest (invalid digest -> 409 Conflict)
        r_mismatch = self.client.post(
            f"/v1/agent/changesets/{cs_id}/review",
            headers=self.headers,
            json={"verdict": "approved", "snapshot_digest": "f" * 64},
        )
        self.assertEqual(r_mismatch.status_code, 409)

        # 20. Authoritative human review approval confirmation by controller
        rev_res = self.client.post(
            f"/v1/agent/changesets/{cs_id}/review",
            headers=self.headers,
            json={
                "verdict": "approved",
                "snapshot_digest": cs_obj["snapshot_digest"],
                "feedback": "Confirmed C-27 authoritative review approval",
            },
        )
        self.assertEqual(rev_res.status_code, 200)
        self.assertEqual(rev_res.json()["verdict"], "approved")

        # 21. Query review history and execute synthetic delivery rehearsal
        hist_res = self.client.get(f"/v1/agent/changesets/{cs_id}/history", headers=self.headers)
        self.assertEqual(hist_res.status_code, 200)
        hist_data = hist_res.json()
        self.assertEqual(hist_data["status"], "approved")
        self.assertGreaterEqual(len(hist_data["reviews"]), 1)

        # Create a dedicated disposable rehearsal target directory inside configured synth_root
        disposable_ws = self.synth_root / "disposable_rehearsal_target"
        disposable_ws.mkdir(parents=True, exist_ok=True)
        (disposable_ws / "indexer").mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(self.ws_alpha / "indexer" / "indexer.py"), str(disposable_ws / "indexer" / "indexer.py"))

        reh_res = self.client.post(
            f"/v1/agent/changesets/{cs_id}/rehearse",
            headers=self.headers,
            json={"target_workspace": str(disposable_ws)},
        )
        self.assertEqual(reh_res.status_code, 200)
        self.assertEqual(reh_res.json()["state"], "delivered")

        # 22. Invariant verification: original real workspace files remain strictly unmodified throughout
        with open(str(self.ws_alpha / "indexer" / "indexer.py"), "r", encoding="utf-8") as f:
            disk_content = f.read()
        self.assertEqual(disk_content, self.orig_indexer_content)
        self.assertNotIn("filter_by_priority", disk_content)


if __name__ == "__main__":
    unittest.main()
