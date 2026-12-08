"""Live HTTP Integration and Protocol Verification Test Suite for SKYRA-C-23.

Workstreams B, C, D, E, F, G, H, I:
Exercises the comprehensive 20-step HTTP lifecycle for C-23:
1. Health check (GET /healthz)
2. Model config query - verifies default unconfigured state (GET /v1/agent/model/config)
3. Unauthorized connection probe reports not_configured (POST /v1/agent/model/probe)
4. Model configuration with explicit user authorization (POST /v1/agent/model/config)
5. Capability negotiation endpoint (POST /v1/agent/model/negotiate)
6. Tool registry query (GET /v1/agent/tools)
7. Multi-project workspace setup (proj_alpha and proj_beta)
8. Workspace file tree and language breakdown
9. Manifest & dependency inspection
10. Honest source resolution with statically resolved callers and uncertainty disclosure
11. Conversation initialization scoped to proj_alpha (POST /v1/projects/{project_id}/conversations)
12. Project isolation verification: proj_beta cannot access proj_alpha conversations
13. Agent run on proj_alpha (POST /v1/agent/runs)
14. Event polling with project_id, conversation_id, request_id correlation (GET /v1/agent/runs/{run_id}/events)
15. Change set retrieval and candidate proposal inspection (GET /v1/agent/changesets/{cs_id})
16. Change set verification in disposable synthetic sandbox (POST /v1/agent/changesets/{cs_id}/verify)
17. Review package inspection with snapshot digest (GET /v1/agent/changesets/{cs_id}/review-package)
18. Rejection of automated reviewer actors (POST /v1/agent/changesets/{cs_id}/review with bot -> 403)
19. Authoritative review approval by controller (POST /v1/agent/changesets/{cs_id}/review)
20. Synthetic delivery rehearsal and recovery inspection
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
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


class TestLiveHTTPC23(unittest.TestCase):
    """Complete 20-step HTTP lifecycle integration tests for SKYRA-C-23."""

    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="skyra_c23_http_"))
        self.db_path = self.temp_dir / "coding.sqlite3"
        self.synth_root = self.temp_dir / "synthetic"
        self.synth_root.mkdir(parents=True, exist_ok=True)

        # Workspaces for project alpha & beta
        self.ws_alpha = self.synth_root / "ws_alpha"
        self.ws_alpha.mkdir(parents=True, exist_ok=True)
        self.ws_beta = self.synth_root / "ws_beta"
        self.ws_beta.mkdir(parents=True, exist_ok=True)

        self.actor = "skyra_c23_controller"
        self.proj_alpha = "proj_alpha_" + uuid4().hex[:16]
        self.proj_beta = "proj_beta_" + uuid4().hex[:16]

        # Seed files in ws_alpha
        (self.ws_alpha / "main.py").write_text(
            "from utils.calc import add\n\n"
            "def main():\n"
            "    print(add(1, 2))\n",
            encoding="utf-8"
        )
        utils_dir = self.ws_alpha / "utils"
        utils_dir.mkdir(parents=True, exist_ok=True)
        (utils_dir / "calc.py").write_text(
            "def add(a: int, b: int) -> int:\n"
            "    return a + b\n",
            encoding="utf-8"
        )
        tests_dir = self.ws_alpha / "tests"
        tests_dir.mkdir(parents=True, exist_ok=True)
        (tests_dir / "test_calc.py").write_text(
            "from utils.calc import add\n\n"
            "def test_add():\n"
            "    assert add(1, 2) == 3\n",
            encoding="utf-8"
        )

        # Seed files in ws_beta
        (self.ws_beta / "beta.py").write_text("print('beta')\n", encoding="utf-8")

        # Container & FastAPI client
        self.store = CodingStore(self.db_path)
        self.auth_service = AuthService(dev_mode=True)
        _, self.dev_token = self.auth_service.create_principal(actor=self.actor, role="controller", token="dev_token_c23")
        self.dev_headers = {"Authorization": f"Bearer {self.dev_token}"}

        self.config = CodingConfig(
            title="Skyra C-23 Live Test",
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
        self.container.store.create_project(self.actor, "Alpha", self.proj_alpha)
        self.container.workspace_service.register_workspace(self.actor, self.proj_alpha, str(self.ws_alpha))
        self.container.store.create_project(self.actor, "Beta", self.proj_beta)
        self.container.workspace_service.register_workspace(self.actor, self.proj_beta, str(self.ws_beta))

        # Auth headers
        self.headers = self.dev_headers

    def tearDown(self) -> None:
        try:
            self.container.close()
        except Exception:
            pass
        if os.path.exists(self.temp_dir):
            shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_complete_c23_http_lifecycle(self) -> None:
        """Run all 20 lifecycle steps sequentially with strict assertions."""
        # 1. Health check
        res = self.client.get("/healthz")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json().get("status"), "ok")

        # 2. Model config query - default deterministic mode
        res = self.client.get("/v1/agent/model/config", headers=self.headers)
        self.assertEqual(res.status_code, 200)
        cfg = res.json()
        self.assertEqual(cfg["mode"], "deterministic")

        # 3. Unauthorized local model probe reports not_configured
        res = self.client.post("/v1/agent/model/config", json={
            "mode": "local_openai",
            "endpoint_url": "http://127.0.0.1:11434/v1/chat/completions",
            "model_id": "llama-test",
            "enabled": True,
            "user_authorized": False,
        }, headers=self.headers)
        self.assertEqual(res.status_code, 200)

        res = self.client.post("/v1/agent/model/probe", headers=self.headers)
        self.assertEqual(res.status_code, 200)
        probe_res = res.json()
        self.assertEqual(probe_res["status"], "not_configured")

        # 4. Explicit user opt-in configuration
        res = self.client.post("/v1/agent/model/config", json={
            "mode": "deterministic",
            "model_id": "deterministic-v11",
            "enabled": True,
            "user_authorized": True,
        }, headers=self.headers)
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()["is_authorized"])

        # 5. Capability negotiation probe
        res = self.client.post("/v1/agent/model/negotiate", headers=self.headers)
        self.assertEqual(res.status_code, 200)
        neg_res = res.json()
        self.assertIn("capabilities", neg_res)

        # 6. Tool registry discovery
        res = self.client.get("/v1/agent/tools", headers=self.headers)
        self.assertEqual(res.status_code, 200)
        tool_names = [t["name"] for t in res.json()]
        self.assertIn("workspace_read_file", tool_names)
        self.assertIn("workspace_list_files", tool_names)

        # 7. Multi-project workspace setup verified via get_workspace_info
        res_a = self.client.get(f"/v1/projects/{self.proj_alpha}/workspace", headers=self.headers)
        res_b = self.client.get(f"/v1/projects/{self.proj_beta}/workspace", headers=self.headers)
        self.assertEqual(res_a.status_code, 200)
        self.assertEqual(res_b.status_code, 200)
        self.assertNotEqual(res_a.json()["directory"], res_b.json()["directory"])

        # 8. Workspace file tree and language breakdown
        res = self.client.get(f"/v1/projects/{self.proj_alpha}/workspace/languages", headers=self.headers)
        self.assertEqual(res.status_code, 200)
        langs = [l["language"].lower() for l in res.json()["languages"]]
        self.assertIn("python", langs)

        # 9. Manifest & dependency inspection
        res = self.client.get(f"/v1/projects/{self.proj_alpha}/workspace/dependencies", headers=self.headers)
        self.assertEqual(res.status_code, 200)

        # 10. Honest source resolution with uncertainty disclosure
        impact = self.container.workspace_service.analyze_cross_file_impact(
            actor=self.actor,
            project_id=self.proj_alpha,
            target_path="utils/calc.py",
            symbol_names=["add"],
        )
        self.assertIn("uncertainty_disclosure", impact)
        self.assertGreater(len(impact["statically_resolved_callers"]), 0)

        # 11. Conversation initialization scoped to proj_alpha
        conv_alpha = "a" * 32
        res = self.client.post(
            f"/v1/projects/{self.proj_alpha}/conversations",
            json={"id": conv_alpha},
            headers=self.headers
        )
        self.assertIn(res.status_code, (200, 201))
        conv_id = conv_alpha

        # 12. Project isolation verification
        res = self.client.get(
            f"/v1/projects/{self.proj_beta}/conversations",
            headers=self.headers
        )
        self.assertEqual(res.status_code, 200)
        beta_conv_ids = [c["id"] for c in res.json()]
        self.assertNotIn(conv_id, beta_conv_ids)

        # 13. Agent run on proj_alpha
        req_id = "req_c23_" + uuid4().hex[:8]
        res = self.client.post(
            "/v1/agent/runs",
            json={
                "project_id": self.proj_alpha,
                "conversation_id": conv_id,
                "message": "Explain how add() works in utils/calc.py",
                "request_id": req_id,
            },
            headers=self.headers
        )
        self.assertEqual(res.status_code, 200)
        run_data = res.json()
        run_id = run_data["run_id"]

        # 14. Event polling with project_id, conversation_id, request_id correlation
        res = self.client.get(f"/v1/agent/runs/{run_id}/events", headers=self.headers)
        self.assertEqual(res.status_code, 200)
        events_data = res.json()
        for ev in events_data["events"]:
            self.assertEqual(ev["project_id"], self.proj_alpha)
            self.assertEqual(ev["conversation_id"], conv_id)
            self.assertEqual(ev["request_id"], req_id)

        # 15. Create and retrieve change set
        turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=conv_id,
            content="Generate proposal",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id="req_turn_http",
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
            request_id="req_http",
            candidate_proposals=[{
                "path": "utils/calc.py",
                "proposed_content": "def add(a: int, b: int) -> int:\n    \"\"\"Add two integers.\"\"\"\n    return a + b\n",
                "summary": "Add docstring to add()",
            }],
        )
        cs_id = cs.change_set_id

        res = self.client.get(f"/v1/agent/changesets/{cs_id}", headers=self.headers)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["change_set_id"], cs_id)

        # 16. Verify change set in disposable synthetic sandbox
        res = self.client.post(f"/v1/agent/changesets/{cs_id}/verify", json={}, headers=self.headers)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["status"], "verified")

        # 17. Review package inspection with snapshot digest
        res = self.client.get(f"/v1/agent/changesets/{cs_id}/review-package", headers=self.headers)
        self.assertEqual(res.status_code, 200)
        pkg = res.json()
        self.assertIn("snapshot_digest", pkg)
        digest = pkg["snapshot_digest"]

        # 18. Rejection of automated reviewer actors
        _, bot_token = self.auth_service.create_principal(actor="skyra_agent", role="controller", token="bot_token")
        res = self.client.post(
            f"/v1/agent/changesets/{cs_id}/review",
            json={"verdict": "approved", "snapshot_digest": digest},
            headers={"Authorization": f"Bearer {bot_token}"}
        )
        self.assertEqual(res.status_code, 403)

        # 19. Authoritative review approval by controller
        res = self.client.post(
            f"/v1/agent/changesets/{cs_id}/review",
            json={"verdict": "approved", "snapshot_digest": digest, "feedback": "Approved docstring"},
            headers=self.headers
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["verdict"], "approved")

        # 20. Synthetic delivery rehearsal and recovery inspection
        res = self.client.post(f"/v1/agent/changesets/{cs_id}/rehearse", json={}, headers=self.headers)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["state"], "delivered")

        res = self.client.get(f"/v1/agent/changesets/{cs_id}/rehearsal-recovery", headers=self.headers)
        self.assertEqual(res.status_code, 200)
        self.assertIn("classification", res.json())
        self.assertIn("journal_state", res.json())


if __name__ == "__main__":
    unittest.main()
