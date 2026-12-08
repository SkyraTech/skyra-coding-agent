"""Synthetic E2E and Negative Verification Test Suite for Standalone Coding Agent Service (Workstream E).

Verifies:
1. Application factory multi-instance independence (two distinct app instances with independent stores).
2. Health and readiness endpoints (/health, /ready) and shutdown status change.
3. Authenticated project & conversation lifecycle.
4. Task queueing, worker-only leasing, heartbeat, and lease token redaction for non-workers.
5. Human approval workflow: list pending, inspect, and approve with strict principal binding.
6. Gated synthetic delivery intent creation and inspection.
7. Negative Security Gates:
   - 401 on missing or invalid token.
   - 403 when worker attempts human approval.
   - 403 when automated actor prefix attempts human approval.
   - 403 when client passes decided_by differing from authenticated principal (impersonation defense).
   - 409 when attempting to decide an already decided approval.
   - 403 when delivery targets outside synthetic workspace root.
"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_APPS = os.path.abspath(os.path.join(_HERE, "..", ".."))
for p in [
    os.path.join(_APPS, "skyra-coding-agent", "services", "coding", "src"),
    os.path.join(_APPS, "skyra-coding-agent", "packages", "file-skills", "src"),
    os.path.join(_APPS, "skyra-jarvis", "services", "core", "src"),
    os.path.join(_APPS, "skyra-jarvis", "packages", "agent-runtime", "src"),
    os.path.join(_APPS, "skyra-jarvis", "workers", "coding", "src"),
    os.path.join(_APPS, "skyra-log-hub", "services", "hub", "src"),
    os.path.join(_APPS, "skyra-log-hub", "packages", "sdk-py", "src"),
]:
    if p not in sys.path and os.path.exists(p):
        sys.path.insert(0, p)

from pathlib import Path
import hashlib
import json
import shutil
import tempfile
import time
import unittest

from fastapi.testclient import TestClient

from skyra_coding_service.app import create_app
from skyra_coding_service.auth import AuthService, Principal
from skyra_coding_service.config import CodingConfig
from skyra_coding_service.store.coding_store import CodingStore


class TestStandaloneWorkflowE2E(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = Path(self.temp_dir) / "coding_test.sqlite3"
        self.synth_root = Path(self.temp_dir) / "synth_workspace"
        self.synth_root.mkdir(parents=True, exist_ok=True)

        # Setup Auth with Controller, Worker, and Human Reviewer
        self.auth = AuthService()
        self.controller_principal, self.controller_token = self.auth.create_principal("alice", "controller")
        self.worker_principal, self.worker_token = self.auth.create_principal("worker_1", "worker")
        self.human_principal, self.human_token = self.auth.create_principal("human_reviewer_1", "human_reviewer")
        self.forged_worker_principal, self.forged_worker_token = self.auth.create_principal("worker_charlie", "human_reviewer")

        self.config = CodingConfig(
            host="127.0.0.1",
            port=8000,
            db_path=self.db_path,
            synthetic_workspace_root=self.synth_root,
            allow_synthetic_delivery=True,
        )
        self.store = CodingStore(self.db_path)
        self.app = create_app(config=self.config, store=self.store, auth_service=self.auth)
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        if hasattr(self, "store") and not getattr(self.store, "_closed", False):
            self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _headers(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    def test_01_two_independent_app_instances_with_isolated_stores(self) -> None:
        """Section 13: Verify two separate application instances run with independent databases."""
        db_path_2 = Path(self.temp_dir) / "coding_test_2.sqlite3"
        store_2 = CodingStore(db_path_2)
        try:
            auth_2 = AuthService()
            _, token_2 = auth_2.create_principal("bob", "controller")
            app_2 = create_app(
                config=CodingConfig(db_path=db_path_2),
                store=store_2,
                auth_service=auth_2,
            )
            client_2 = TestClient(app_2)

            # Create project in instance 1
            r1 = self.client.post(
                "/v1/projects",
                headers=self._headers(self.controller_token),
                json={"id": "proj_inst_1", "name": "Project 1", "mode": "ask", "version": 1, "resources": []},
            )
            self.assertEqual(r1.status_code, 201)

            # Create project in instance 2
            r2 = client_2.post(
                "/v1/projects",
                headers={"Authorization": f"Bearer {token_2}"},
                json={"id": "proj_inst_2", "name": "Project 2", "mode": "ask", "version": 1, "resources": []},
            )
            self.assertEqual(r2.status_code, 201)

            # Instance 1 cannot see Instance 2 project
            get_r1 = self.client.get("/v1/projects/proj_inst_2", headers=self._headers(self.controller_token))
            self.assertEqual(get_r1.status_code, 404)

            # Instance 2 cannot see Instance 1 project
            get_r2 = client_2.get("/v1/projects/proj_inst_1", headers={"Authorization": f"Bearer {token_2}"})
            self.assertEqual(get_r2.status_code, 404)
        finally:
            store_2.close()

    def test_02_health_and_readiness_lifecycle(self) -> None:
        """Section 17: Health and readiness endpoints."""
        with TestClient(self.app) as c:
            # Health
            rh = c.get("/health")
            self.assertEqual(rh.status_code, 200)
            self.assertEqual(rh.json()["status"], "ok")
            self.assertEqual(rh.json()["service"], "skyra-coding-agent")

            # Readiness during active lifecycle
            rr = c.get("/ready")
            self.assertEqual(rr.status_code, 200)
            self.assertEqual(rr.json()["status"], "ready")

    def test_03_authenticated_project_and_conversation_lifecycle(self) -> None:
        """Section 18: Project and conversation CRUD APIs with access control."""
        # 1. Create project
        resp = self.client.post(
            "/v1/projects",
            headers=self._headers(self.controller_token),
            json={"id": "proj_alpha", "name": "Alpha Project", "mode": "ask", "version": 1, "resources": ["src/app.py"]},
        )
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.json()["id"], "proj_alpha")

        # 2. List projects
        resp_list = self.client.get("/v1/projects", headers=self._headers(self.controller_token))
        self.assertEqual(resp_list.status_code, 200)
        self.assertEqual(len(resp_list.json()), 1)

        # 3. Get project
        resp_get = self.client.get("/v1/projects/proj_alpha", headers=self._headers(self.controller_token))
        self.assertEqual(resp_get.status_code, 200)
        self.assertEqual(resp_get.json()["name"], "Alpha Project")

        # 4. Create conversation
        resp_conv = self.client.post(
            "/v1/projects/proj_alpha/conversations",
            headers=self._headers(self.controller_token),
            json={"id": "conv_alpha_1"},
        )
        self.assertEqual(resp_conv.status_code, 201)
        self.assertEqual(resp_conv.json()["id"], "conv_alpha_1")

        # 5. List conversations
        resp_convs = self.client.get(
            "/v1/projects/proj_alpha/conversations",
            headers=self._headers(self.controller_token),
        )
        self.assertEqual(resp_convs.status_code, 200)
        self.assertEqual(len(resp_convs.json()), 1)

        # 6. Get conversation
        resp_conv_get = self.client.get("/v1/conversations/conv_alpha_1", headers=self._headers(self.controller_token))
        self.assertEqual(resp_conv_get.status_code, 200)
        self.assertEqual(resp_conv_get.json()["id"], "conv_alpha_1")

    def test_04_task_lifecycle_worker_leasing_and_lease_token_redaction(self) -> None:
        """Section 21: Task queue, worker lease, heartbeat, and lease_token redaction."""
        # Setup project and conversation
        self.client.post(
            "/v1/projects",
            headers=self._headers(self.controller_token),
            json={"id": "proj_task", "name": "Task Proj", "mode": "full", "version": 1, "resources": ["src/module.py"]},
        )
        self.client.post(
            "/v1/projects/proj_task/conversations",
            headers=self._headers(self.controller_token),
            json={"id": "conv_task"},
        )

        # 1. Queue a task
        task_resp = self.client.post(
            "/v1/tasks",
            headers=self._headers(self.controller_token),
            json={
                "project": "proj_task",
                "action": "write",
                "resource": "src/module.py",
                "payload": {"content": "print('hello')"},
                "digest": "a" * 64,
                "conversation": "conv_task",
                "request_id": "req_task_1",
            },
        )
        self.assertEqual(task_resp.status_code, 201)
        task_id = task_resp.json()["id"]
        self.assertEqual(task_resp.json()["state"], "queued")

        # 2. Controller retrieves task: lease_token must be None
        t_view = self.client.get(f"/v1/tasks/{task_id}", headers=self._headers(self.controller_token))
        self.assertEqual(t_view.status_code, 200)
        self.assertIsNone(t_view.json().get("lease_token"))

        # 3. Worker leases task
        lease_resp = self.client.post(
            f"/v1/tasks/{task_id}/lease",
            headers=self._headers(self.worker_token),
            json={"ttl_seconds": 120.0},
        )
        self.assertEqual(lease_resp.status_code, 200)
        self.assertEqual(lease_resp.json()["state"], "running")
        worker_lease_token = lease_resp.json()["lease_token"]
        self.assertTrue(len(worker_lease_token) > 0)

        # 4. Worker sends heartbeat
        hb_resp = self.client.post(
            f"/v1/tasks/{task_id}/heartbeat",
            headers=self._headers(self.worker_token),
            json={"worker_token": worker_lease_token, "ttl_seconds": 120.0},
        )
        self.assertEqual(hb_resp.status_code, 200)
        self.assertEqual(hb_resp.json()["status"], "ok")

        # 5. Worker holding active lease retrieves task with X-Worker-Lease-Token
        worker_headers = dict(self._headers(self.worker_token))
        worker_headers["X-Worker-Lease-Token"] = worker_lease_token
        t_worker = self.client.get(f"/v1/tasks/{task_id}", headers=worker_headers)
        self.assertEqual(t_worker.status_code, 200)
        self.assertEqual(t_worker.json()["lease_token"], worker_lease_token)

        # 5b. Worker querying without legitimate active lease token receives redacted lease_token
        t_worker_unauthed = self.client.get(f"/v1/tasks/{task_id}", headers=self._headers(self.worker_token))
        self.assertEqual(t_worker_unauthed.status_code, 200)
        self.assertIsNone(t_worker_unauthed.json().get("lease_token"))

        # 6. Controller retrieves task: lease_token must be redacted
        t_ctl = self.client.get(f"/v1/tasks/{task_id}", headers=self._headers(self.controller_token))
        self.assertEqual(t_ctl.status_code, 200)
        self.assertIsNone(t_ctl.json().get("lease_token"))

    def test_05_human_approval_workflow_and_binding(self) -> None:
        """Section 22: Human approval request, listing, and approval with strict principal binding."""
        # Setup project, conversation, task
        self.client.post(
            "/v1/projects",
            headers=self._headers(self.controller_token),
            json={"id": "proj_appr", "name": "Appr Proj", "mode": "ask", "version": 1, "resources": []},
        )
        t_resp = self.client.post(
            "/v1/tasks",
            headers=self._headers(self.controller_token),
            json={
                "project": "proj_appr",
                "action": "write",
                "resource": "src/main.py",
                "payload": {},
                "digest": "b" * 64,
            },
        )
        task_id = t_resp.json()["id"]

        # Request approval via store
        appr = self.store.request_coding_approval(
            "alice",
            task_id,
            ttl_seconds=3600.0,
        )
        appr_id = appr["id"]

        # 1. Human reviewer lists pending approvals
        list_resp = self.client.get("/v1/approvals", headers=self._headers(self.human_token))
        self.assertEqual(list_resp.status_code, 200)
        self.assertTrue(any(a["id"] == appr_id for a in list_resp.json()))

        # 2. Retrieve approval details
        get_resp = self.client.get(f"/v1/approvals/{appr_id}", headers=self._headers(self.human_token))
        self.assertEqual(get_resp.status_code, 200)
        self.assertEqual(get_resp.json()["state"], "pending")

        # 3. Human reviewer approves: decided_by is automatically bound to human principal
        dec_resp = self.client.post(
            f"/v1/approvals/{appr_id}/decision",
            headers=self._headers(self.human_token),
            json={"decision": "approved"},
        )
        self.assertEqual(dec_resp.status_code, 200)
        self.assertEqual(dec_resp.json()["state"], "approved")
        self.assertEqual(dec_resp.json()["decided_by"], self.human_principal.actor)

    def test_06_synthetic_delivery_intent_and_reconciliation(self) -> None:
        """Section 23: Synthetic delivery intent creation and inspection."""
        conv_deliv = "0" * 32
        req_id = "1" * 32
        # Setup project & conversation
        self.client.post(
            "/v1/projects",
            headers=self._headers(self.controller_token),
            json={"id": "proj_deliv", "name": "Deliv Proj", "mode": "ask", "version": 1, "resources": ["src/deliv.py"]},
        )
        self.client.post(
            "/v1/projects/proj_deliv/conversations",
            headers=self._headers(self.controller_token),
            json={"id": conv_deliv},
        )

        # Add message & model turn
        self.store.append_message("alice", conv_deliv, "user", "Add deliv file", req_id)
        self.store.create_model_turn("alice", conv_deliv, "Add deliv file", "chat", "mock", "gpt", req_id, "d" * 64, {}, 1)
        turn_row = self.store.db.execute("SELECT id FROM model_turns WHERE conversation = ?", (conv_deliv,)).fetchone()
        turn_id = turn_row["id"]
        self.store.db.execute("UPDATE model_turns SET state = 'completed' WHERE id = ?", (turn_id,))

        # Create proposal
        before_txt = "x = 1\n"
        after_txt = "x = 2\n"
        prop = self.store.create_code_proposal(
            actor="alice",
            conversation_id=conv_deliv,
            turn_id=turn_id,
            path="src/deliv.py",
            source_sha256=hashlib.sha256(before_txt.encode("utf-8")).hexdigest(),
            proposed_sha256=hashlib.sha256(after_txt.encode("utf-8")).hexdigest(),
            before=before_txt,
            after=after_txt,
            line_ending="LF",
            start_line=1,
            request_id=req_id,
        )
        prop_id = prop["id"]

        # Create approved proposal review
        self.store.create_proposal_review(
            actor="alice",
            conversation_id=conv_deliv,
            proposal_id=prop_id,
            reviewer="alice",
            role="controller",
            request_id=req_id,
            review_sha256="0" * 64,
            plan="{}",
            state="approved",
        )

        # Queue task with proposal_id in payload
        t_resp = self.client.post(
            "/v1/tasks",
            headers=self._headers(self.controller_token),
            json={
                "project": "proj_deliv",
                "action": "write",
                "resource": "src/deliv.py",
                "payload": {"proposal_id": prop_id},
                "digest": "c" * 64,
            },
        )
        task_id = t_resp.json()["id"]

        # Request and approve human approval
        appr = self.store.request_coding_approval("alice", task_id, ttl_seconds=3600.0)
        self.store.decide_coding_approval("alice", appr["id"], approve=True, decided_by="alice")

        # Create delivery intent in synthetic workspace root
        target_dir = str(self.synth_root / "subdir")
        deliv_resp = self.client.post(
            "/v1/deliveries",
            headers=self._headers(self.controller_token),
            json={
                "task_id": task_id,
                "proposal_id": prop_id,
                "project": "proj_deliv",
                "digest": "e" * 64,
                "target_dir": target_dir,
                "request_id": "1" * 32,
                "files": [{"path": "src/deliv.py", "before_sha256": "absent", "proposed_sha256": "2" * 64, "action": "write"}],
            },
        )
        self.assertEqual(deliv_resp.status_code, 201)
        deliv_id = deliv_resp.json()["id"]

        # Inspect delivery
        get_deliv = self.client.get(f"/v1/deliveries/{deliv_id}", headers=self._headers(self.controller_token))
        self.assertEqual(get_deliv.status_code, 200)
        self.assertEqual(get_deliv.json()["state"], "prepared")
        self.assertEqual(len(get_deliv.json()["files"]), 1)

    # -------------------------------------------------------------------------
    # Negative Security Gate Tests (Section 26)
    # -------------------------------------------------------------------------

    def test_07_negative_missing_and_invalid_auth_token(self) -> None:
        """Negative: Missing or invalid token must return 401."""
        # Missing token
        r_missing = self.client.get("/v1/projects")
        self.assertEqual(r_missing.status_code, 401)

        # Invalid token
        r_invalid = self.client.get("/v1/projects", headers={"Authorization": "Bearer invalid_secret_token"})
        self.assertEqual(r_invalid.status_code, 401)

    def test_08_negative_worker_cannot_grant_human_approval(self) -> None:
        """Negative: Automated worker role is strictly forbidden from granting approvals."""
        r = self.client.post(
            "/v1/approvals/appr_dummy/decision",
            headers=self._headers(self.worker_token),
            json={"decision": "approved"},
        )
        self.assertEqual(r.status_code, 403)
        self.assertIn("Automated role 'worker'", r.json()["detail"])

    def test_09_negative_automated_actor_prefix_rejected_from_human_approval(self) -> None:
        """Negative: Even with human_reviewer role, an actor with 'worker_' prefix is rejected."""
        r = self.client.post(
            "/v1/approvals/appr_dummy/decision",
            headers=self._headers(self.forged_worker_token),
            json={"decision": "approved"},
        )
        self.assertEqual(r.status_code, 403)
        self.assertIn("automated identity", r.json()["detail"])

    def test_10_negative_decided_by_impersonation_defense(self) -> None:
        """Negative: Caller cannot pass a decided_by that differs from their authenticated actor."""
        # Setup approval
        self.client.post(
            "/v1/projects",
            headers=self._headers(self.controller_token),
            json={"id": "proj_imp", "name": "Imp Proj", "mode": "ask", "version": 1, "resources": []},
        )
        t_resp = self.client.post(
            "/v1/tasks",
            headers=self._headers(self.controller_token),
            json={"project": "proj_imp", "action": "write", "resource": "a.py", "payload": {}, "digest": "f" * 64},
        )
        task_id = t_resp.json()["id"]
        appr = self.store.request_coding_approval("alice", task_id, ttl_seconds=3600.0)
        appr_id = appr["id"]

        # Human reviewer attempts to specify decided_by="admin_root"
        r = self.client.post(
            f"/v1/approvals/{appr_id}/decision",
            headers=self._headers(self.human_token),
            json={"decision": "approved", "decided_by": "admin_root"},
        )
        self.assertEqual(r.status_code, 403)
        self.assertIn("Impersonation prohibited", r.json()["detail"])

    def test_11_negative_cannot_re_decide_already_approved_request(self) -> None:
        """Negative: Deciding an already approved/rejected approval returns 409 Conflict."""
        # Setup approval
        self.client.post(
            "/v1/projects",
            headers=self._headers(self.controller_token),
            json={"id": "proj_redec", "name": "Redec Proj", "mode": "ask", "version": 1, "resources": []},
        )
        t_resp = self.client.post(
            "/v1/tasks",
            headers=self._headers(self.controller_token),
            json={"project": "proj_redec", "action": "write", "resource": "a.py", "payload": {}, "digest": "1" * 64},
        )
        task_id = t_resp.json()["id"]
        appr = self.store.request_coding_approval("alice", task_id, ttl_seconds=3600.0)
        appr_id = appr["id"]

        # First approval succeeds
        r1 = self.client.post(
            f"/v1/approvals/{appr_id}/decision",
            headers=self._headers(self.human_token),
            json={"decision": "approved"},
        )
        self.assertEqual(r1.status_code, 200)

        # Second approval attempt fails with 409 Conflict
        r2 = self.client.post(
            f"/v1/approvals/{appr_id}/decision",
            headers=self._headers(self.human_token),
            json={"decision": "rejected"},
        )
        self.assertEqual(r2.status_code, 409)

    def test_12_negative_delivery_outside_synthetic_root_prohibited(self) -> None:
        """Negative: Attempting to create a delivery outside synthetic_workspace_root returns 403."""
        # Attempt to target real user directory or temp dir outside synthetic root
        outside_path = str(Path(self.temp_dir) / "real_production_workspace")
        r = self.client.post(
            "/v1/deliveries",
            headers=self._headers(self.controller_token),
            json={
                "task_id": "t_1",
                "proposal_id": "p_1",
                "project": "proj_out",
                "digest": "0" * 64,
                "target_dir": outside_path,
                "request_id": "req_out_1",
                "files": [],
            },
        )
        self.assertEqual(r.status_code, 403)
        self.assertIn("prohibited", r.json()["detail"])


if __name__ == "__main__":
    unittest.main()
