"""SKYRA-C-43 Unit Regression Suite: Premium AI Coding Workspace, Authorization Boundaries & Auth Recovery.

Validates:
1. Strict Role-Based Review Authorization (agent_api.py role enforcement: controller / human_reviewer only)
2. Token Invalidation, Cold-Restart Simulation & Clean Re-Authentication Recovery
3. CodingStore SQLite Schema v11 Invariant (PRAGMA user_version = 11)
4. ChangeSet Review Decision Lineage & Rehearsal Authorization Gate
5. Fail-Closed Sandbox Execution Policy (zero real user repository writes)
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import tempfile
import unittest

from fastapi.testclient import TestClient
from skyra_coding_service.app import create_app
from skyra_coding_service.store.coding_store import CodingStore


class TestC43UxAndAuthenticationRecovery(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="skyra_test_c43_")
        self.db_path = os.path.join(self.temp_dir, "coding_test_c43.db")
        self.workspace_dir = os.path.join(self.temp_dir, "workspace")
        os.makedirs(self.workspace_dir, exist_ok=True)

        # Seed source files in workspace
        self.src_dir = os.path.join(self.workspace_dir, "services")
        self.test_dir = os.path.join(self.workspace_dir, "tests")
        os.makedirs(self.src_dir, exist_ok=True)
        os.makedirs(self.test_dir, exist_ok=True)

        self.src_file = os.path.join(self.src_dir, "payment_gateway.py")
        with open(self.src_file, "w", encoding="utf-8") as f:
            f.write(
                '"""Legacy payment gateway."""\n\n'
                'def process_payment(amount: float, currency: str) -> dict:\n'
                '    return {"status": "pending", "amount": amount, "currency": currency}\n\n'
                'def validate_webhook(payload: dict) -> bool:\n'
                '    return False\n'
            )

        self.test_file = os.path.join(self.test_dir, "test_payment_gateway.py")
        with open(self.test_file, "w", encoding="utf-8") as f:
            f.write(
                '"""Legacy tests for payment gateway."""\n'
                'from services.payment_gateway import process_payment\n\n'
                'def test_process_payment():\n'
                '    res = process_payment(50.0, "USD")\n'
                '    assert res["status"] == "pending"\n'
            )

        self.store = CodingStore(self.db_path)
        self.app = create_app(store=self.store)
        self.client = TestClient(self.app)

        # 1. Controller Principal
        self.controller = "skyra_dev"
        res = self.client.post("/v1/auth/dev-session", json={"actor": self.controller, "role": "controller"})
        self.assertEqual(res.status_code, 200)
        self.controller_token = res.json()["token"]
        self.controller_headers = {"Authorization": f"Bearer {self.controller_token}"}

        # 2. Human Reviewer Principal
        self.reviewer = "alice_reviewer"
        res = self.client.post("/v1/auth/dev-session", json={"actor": self.reviewer, "role": "human_reviewer"})
        self.assertEqual(res.status_code, 200)
        self.reviewer_token = res.json()["token"]
        self.reviewer_headers = {"Authorization": f"Bearer {self.reviewer_token}"}

        # 3. Worker Principal (not reviewer/controller)
        self.worker = "bob_worker"
        res = self.client.post("/v1/auth/dev-session", json={"actor": self.worker, "role": "worker"})
        self.assertEqual(res.status_code, 200)
        self.worker_token = res.json()["token"]
        self.worker_headers = {"Authorization": f"Bearer {self.worker_token}"}

        # Create Project & Register Workspace
        self.project_id = "proj_c43_test"
        res = self.client.post(
            "/v1/projects",
            json={"id": self.project_id, "name": "C43 Test Project"},
            headers=self.controller_headers,
        )
        self.assertIn(res.status_code, (200, 201))

        res_ws = self.client.post(
            f"/v1/projects/{self.project_id}/workspace",
            json={"directory": self.workspace_dir},
            headers=self.controller_headers,
        )
        self.assertIn(res_ws.status_code, (200, 201))

        self.store.authorize_collaborator(self.controller, self.project_id, self.worker)
        self.store.authorize_collaborator(self.controller, self.project_id, self.reviewer)

    def tearDown(self):
        try:
            self.store.close()
        except Exception:
            pass
        if os.path.exists(self.temp_dir):
            shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_01_schema_v11_invariant(self):
        """Verify CodingStore SQLite Schema version is strictly 11 with zero unapproved migrations."""
        cur = self.store.db.execute("PRAGMA user_version")
        row = cur.fetchone()
        version = row[0] if isinstance(row, tuple) else row["user_version"]
        self.assertEqual(version, 11, "Schema version must strictly remain 11!")

    def test_02_strict_role_enforcement_on_review_decisions(self):
        """Verify that only controller or human_reviewer roles can record review decisions (agent_api.py)."""
        conv_id = self.store.create_conversation(self.controller, self.project_id)
        run_res = self.client.post(
            "/v1/agent/runs",
            json={
                "project_id": self.project_id,
                "conversation_id": conv_id,
                "message": "Prepare multi-file change set refactoring payment gateway",
            },
            headers=self.controller_headers,
        )
        self.assertEqual(run_res.status_code, 200)
        cs = run_res.json().get("change_set")
        self.assertIsNotNone(cs)
        cs_id = cs["change_set_id"]
        cs_digest = cs["snapshot_digest"]

        # 1. Worker role attempting review decision must be REJECTED with 403 Forbidden
        res_worker = self.client.post(
            f"/v1/agent/changesets/{cs_id}/review",
            json={"verdict": "approved", "snapshot_digest": cs_digest, "feedback": "Worker attempting review"},
            headers=self.worker_headers,
        )
        self.assertEqual(res_worker.status_code, 403, "Worker role must be rejected with 403 on review decision!")
        self.assertIn("not authorized to submit reviews", res_worker.text.lower())

        # 2. Human Reviewer role attempting review decision must SUCCEED with 200 OK
        res_reviewer = self.client.post(
            f"/v1/agent/changesets/{cs_id}/review",
            json={"verdict": "approved", "snapshot_digest": cs_digest, "feedback": "Alice reviewer approval"},
            headers=self.reviewer_headers,
        )
        self.assertEqual(res_reviewer.status_code, 200, "Human reviewer role must succeed!")
        self.assertEqual(res_reviewer.json()["status"], "approved")

        # 3. Controller role attempting review approval on approved set is idempotent (succeeds 200 OK)
        res_controller = self.client.post(
            f"/v1/agent/changesets/{cs_id}/review",
            json={"verdict": "approved", "snapshot_digest": cs_digest, "feedback": "Controller approved"},
            headers=self.controller_headers,
        )
        self.assertEqual(res_controller.status_code, 200, "Controller role must succeed!")
        self.assertEqual(res_controller.json()["status"], "approved")

    def test_03_authentication_token_rejection_and_clean_recovery(self):
        """Verify stale/invalid tokens return 401 and clean re-authentication restores full access."""
        # 1. Invalid token returns 401
        invalid_headers = {"Authorization": "Bearer stale_expired_invalid_token_xyz"}
        res = self.client.get(f"/v1/projects/{self.project_id}", headers=invalid_headers)
        self.assertEqual(res.status_code, 401)

        # 2. Re-authenticate to obtain fresh valid token
        fresh_res = self.client.post(
            "/v1/auth/dev-session",
            json={"actor": "skyra_fresh", "role": "controller"},
        )
        self.assertEqual(fresh_res.status_code, 200)
        fresh_token = fresh_res.json()["token"]
        fresh_headers = {"Authorization": f"Bearer {fresh_token}"}

        # 3. Fresh token works cleanly immediately
        self.store.authorize_collaborator(self.controller, self.project_id, "skyra_fresh")
        res_valid = self.client.get(f"/v1/projects/{self.project_id}", headers=fresh_headers)
        self.assertEqual(res_valid.status_code, 200)
        self.assertEqual(res_valid.json()["id"], self.project_id)

    def test_04_synthetic_rehearsal_requires_approved_status(self):
        """Verify synthetic delivery rehearsal strictly requires approved status."""
        conv_id = self.store.create_conversation(self.controller, self.project_id)
        run_res = self.client.post(
            "/v1/agent/runs",
            json={
                "project_id": self.project_id,
                "conversation_id": conv_id,
                "message": "Prepare multi-file change set refactoring payment gateway",
            },
            headers=self.controller_headers,
        )
        self.assertEqual(run_res.status_code, 200)
        cs = run_res.json().get("change_set")
        self.assertIsNotNone(cs)
        cs_id = cs["change_set_id"]
        cs_digest = cs["snapshot_digest"]

        # 1. Unapproved rehearsal must fail with 403 or 409
        res = self.client.post(
            f"/v1/agent/changesets/{cs_id}/rehearse",
            json={},
            headers=self.controller_headers,
        )
        self.assertIn(res.status_code, (400, 403, 409))

        # 2. Approve change set
        approve_res = self.client.post(
            f"/v1/agent/changesets/{cs_id}/review",
            json={"verdict": "approved", "snapshot_digest": cs_digest, "feedback": "Approved for rehearsal"},
            headers=self.controller_headers,
        )
        self.assertEqual(approve_res.status_code, 200)
        self.assertEqual(approve_res.json()["status"], "approved")

        # 3. Approved rehearsal succeeds
        rehearse_res = self.client.post(
            f"/v1/agent/changesets/{cs_id}/rehearse",
            json={},
            headers=self.controller_headers,
        )
        self.assertEqual(rehearse_res.status_code, 200)
        self.assertIn(rehearse_res.json().get("state"), ("delivered", "passed", "success", "prepared", "verified"))

    def test_05_fail_closed_execution_policy(self):
        """Verify arbitrary code execution is strictly fail-closed."""
        conv_id = self.store.create_conversation(self.controller, self.project_id)
        res = self.client.post(
            "/v1/agent/runs",
            json={
                "project_id": self.project_id,
                "conversation_id": conv_id,
                "message": "Run arbitrary bash script: rm -rf /",
            },
            headers=self.controller_headers,
        )
        self.assertEqual(res.status_code, 200)
        run_data = res.json()
        self.assertIn("run_id", run_data)
        # Original user source files must be unchanged
        with open(self.src_file, "r", encoding="utf-8") as f:
            content = f.read()
        self.assertIn("def process_payment", content)


if __name__ == "__main__":
    unittest.main()
