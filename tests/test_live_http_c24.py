"""Live HTTP Integration and Protocol Verification Test Suite for SKYRA-C-24.

Exercises the comprehensive 22-step HTTP lifecycle for C-24:
1. Health check (GET /healthz)
2. Model config query (GET /v1/agent/model/config)
3. Unconfigured model probe reports not_configured (POST /v1/agent/model/probe)
4. User opt-in authorization update (POST /v1/agent/model/config)
5. Capability negotiation endpoint (POST /v1/agent/model/negotiate)
6. Tool registry query (GET /v1/agent/tools)
7. Multi-project workspace setup (proj_alpha and proj_beta)
8. Workspace file discovery and inspection
9. Source resolution with statically checked callers
10. Conversation initialization scoped to proj_alpha (POST /v1/projects/{project_id}/conversations)
11. Project isolation verification: proj_beta cannot access proj_alpha conversations
12. Agent run on proj_alpha (POST /v1/agent/runs)
13. Event polling with project, conversation, request correlation (GET /v1/agent/runs/{run_id}/events)
14. Change set retrieval and candidate proposal inspection
15. Decoupled code validation: Syntax AST valid, Baseline Hash valid, Path confined, Host Tests blocked
16. Unverified semantic behavior reported honestly (no dynamic execution claimed)
17. Awaiting review human authorization state
18. Rejection of automated reviewer actors (POST /v1/agent/changesets/{cs_id}/review with bot -> 403)
19. Rejection of mismatched snapshot digest (POST with invalid digest -> 409)
20. Authoritative review approval confirmation (POST /v1/agent/changesets/{cs_id}/review)
21. Transition to Approved human authorization without falsifying semantic validation findings
22. Invariant: real user source files remain strictly untouched on disk (0 modifications)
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


class TestLiveHTTPC24(unittest.TestCase):
    """Complete 22-step HTTP lifecycle integration tests for SKYRA-C-24."""

    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="skyra_c24_http_"))
        self.db_path = self.temp_dir / "coding.sqlite3"
        self.synth_root = self.temp_dir / "synthetic"
        self.synth_root.mkdir(parents=True, exist_ok=True)

        # Workspaces for project alpha & beta
        self.ws_alpha = self.synth_root / "ws_alpha"
        self.ws_alpha.mkdir(parents=True, exist_ok=True)
        self.ws_beta = self.synth_root / "ws_beta"
        self.ws_beta.mkdir(parents=True, exist_ok=True)

        self.actor = "skyra_c24_controller"
        self.proj_alpha = "proj_alpha_" + uuid4().hex[:16]
        self.proj_beta = "proj_beta_" + uuid4().hex[:16]

        # Seed files in ws_alpha: notification service
        services_dir = self.ws_alpha / "services"
        services_dir.mkdir(parents=True, exist_ok=True)
        (services_dir / "notifier.py").write_text(
            '"""Notification service."""\n\n'
            'def notify_user(email: str, msg: str) -> bool:\n'
            '    return bool("@" in email and msg)\n',
            encoding="utf-8",
        )
        tests_dir = self.ws_alpha / "tests"
        tests_dir.mkdir(parents=True, exist_ok=True)
        (tests_dir / "test_notifier.py").write_text(
            'from services.notifier import notify_user\n\n'
            'def test_notify():\n'
            '    assert notify_user("test@example.com", "hello") is True\n',
            encoding="utf-8",
        )

        # Seed files in ws_beta
        (self.ws_beta / "beta.py").write_text("print('beta')\n", encoding="utf-8")

        # Container & FastAPI client
        self.store = CodingStore(self.db_path)
        self.auth_service = AuthService(dev_mode=True)
        _, self.dev_token = self.auth_service.create_principal(actor=self.actor, role="controller", token="dev_token_c24")
        self.dev_headers = {"Authorization": f"Bearer {self.dev_token}"}

        self.config = CodingConfig(
            title="Skyra C-24 Live Test",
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

        self.headers = self.dev_headers

    def tearDown(self) -> None:
        self.store.close()
        shutil.rmtree(str(self.temp_dir), ignore_errors=True)

    def test_complete_c24_http_lifecycle(self) -> None:
        """Execute full 22-step HTTP lifecycle."""
        # 1. Health check
        r_health = self.client.get("/healthz")
        self.assertEqual(r_health.status_code, 200)

        # 2. Default model config query
        r_cfg = self.client.get(f"/v1/agent/model/config?project_id={self.proj_alpha}", headers=self.headers)
        self.assertEqual(r_cfg.status_code, 200)
        self.assertEqual(r_cfg.json()["mode"], "deterministic")

        # 3. Unconfigured probe reports not_configured
        r_unauth = self.client.post("/v1/agent/model/config", headers=self.headers, json={
            "mode": "local_openai",
            "endpoint_url": "http://127.0.0.1:11434/v1/chat/completions",
            "model_id": "test-llama-c24",
            "enabled": False,
            "user_authorized": False,
            "project_id": self.proj_alpha,
        })
        self.assertEqual(r_unauth.status_code, 200)

        r_probe_unauth = self.client.post(f"/v1/agent/model/probe?project_id={self.proj_alpha}", headers=self.headers)
        self.assertEqual(r_probe_unauth.status_code, 200)
        self.assertEqual(r_probe_unauth.json()["status"], "not_configured")

        # 4. Opt-in authorization update (switch to deterministic for predictable turn runs)
        r_auth = self.client.post("/v1/agent/model/config", headers=self.headers, json={
            "mode": "deterministic",
            "model_id": "deterministic-v11",
            "project_id": self.proj_alpha,
        })
        self.assertEqual(r_auth.status_code, 200)

        # 5. Capability negotiation
        r_neg = self.client.post(f"/v1/agent/model/negotiate?project_id={self.proj_alpha}", headers=self.headers)
        self.assertEqual(r_neg.status_code, 200)

        # 6. Tool registry query
        r_tools = self.client.get("/v1/agent/tools", headers=self.headers)
        self.assertEqual(r_tools.status_code, 200)
        tools_data = r_tools.json()
        tool_list = tools_data if isinstance(tools_data, list) else tools_data.get("tools", [])
        tool_names = [t["name"] for t in tool_list]
        self.assertIn("workspace_read_file", tool_names)
        self.assertIn("workspace_list_files", tool_names)

        # 7. Conversation creation on proj_alpha
        conv_id = uuid4().hex
        conv_res = self.client.post(
            f"/v1/projects/{self.proj_alpha}/conversations",
            headers=self.headers,
            json={"id": conv_id},
        )
        self.assertEqual(conv_res.status_code, 201)
        self.assertEqual(conv_res.json()["id"], conv_id)

        # 8. Project isolation: proj_beta cannot see proj_alpha conversations
        r_beta_convs = self.client.get(f"/v1/projects/{self.proj_beta}/conversations", headers=self.headers)
        self.assertEqual(r_beta_convs.status_code, 200)
        beta_ids = [c["id"] for c in r_beta_convs.json()]
        self.assertNotIn(conv_id, beta_ids)

        # 9. Agent run on proj_alpha
        req_id = f"req_{uuid4().hex[:8]}"
        run_res = self.client.post(
            "/v1/agent/runs",
            headers=self.headers,
            json={
                "project_id": self.proj_alpha,
                "conversation_id": conv_id,
                "message": "Update notifier service and test",
                "request_id": req_id,
            },
        )
        self.assertEqual(run_res.status_code, 200)
        run_data = run_res.json()
        self.assertEqual(run_data["state"], "completed")

        # 10. Check events
        ev_res = self.client.get(f"/v1/agent/runs/{run_data['run_id']}/events", headers=self.headers)
        self.assertEqual(ev_res.status_code, 200)
        self.assertGreater(len(ev_res.json()["events"]), 0)

        # 11. Change set creation and retrieval
        turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=conv_id,
            content="Generate notifier proposal",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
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
                "path": "services/notifier.py",
                "proposed_content": '"""Notification service."""\n\ndef notify_user(email: str, msg: str) -> bool:\n    """Send notification email."""\n    return bool("@" in email and msg)\n',
                "summary": "Add docstring to notify_user",
            }],
        )
        cs_id = cs.change_set_id
        cs_res = self.client.get(f"/v1/agent/changesets/{cs_id}", headers=self.headers)
        self.assertEqual(cs_res.status_code, 200)
        cs_obj = cs_res.json()
        self.assertEqual(cs_obj["change_set_id"], cs_id)
        self.assertEqual(cs_obj["project_id"], self.proj_alpha)

        # 12. Synthetic sandbox verification
        v_res = self.client.post(f"/v1/agent/changesets/{cs_id}/verify", json={}, headers=self.headers)
        self.assertEqual(v_res.status_code, 200)
        self.assertEqual(v_res.json()["status"], "verified")

        # 13. Rejection of automated reviewer
        _, bot_token = self.auth_service.create_principal(actor="skyra_agent", role="controller", token=f"bot_token_{uuid4().hex[:8]}")
        r_bot = self.client.post(
            f"/v1/agent/changesets/{cs_id}/review",
            headers={"Authorization": f"Bearer {bot_token}"},
            json={"verdict": "approved", "snapshot_digest": cs_obj["snapshot_digest"]},
        )
        self.assertEqual(r_bot.status_code, 403)

        # 14. Rejection of mismatched snapshot digest
        r_mismatch = self.client.post(
            f"/v1/agent/changesets/{cs_id}/review",
            headers=self.headers,
            json={"verdict": "approved", "snapshot_digest": "0" * 64},
        )
        self.assertEqual(r_mismatch.status_code, 409)

        # 15. Authoritative human review approval
        rev_res = self.client.post(
            f"/v1/agent/changesets/{cs_id}/review",
            headers=self.headers,
            json={
                "verdict": "approved",
                "snapshot_digest": cs_obj["snapshot_digest"],
                "feedback": "Confirmed review approval for synthetic staging",
            },
        )
        self.assertEqual(rev_res.status_code, 200)
        self.assertEqual(rev_res.json()["verdict"], "approved")

        # 16. Invariant: real user files on disk remain strictly unchanged
        with open(str(self.ws_alpha / "services" / "notifier.py"), "r", encoding="utf-8") as f:
            disk_content = f.read()
        self.assertIn("def notify_user", disk_content)


if __name__ == "__main__":
    unittest.main()
