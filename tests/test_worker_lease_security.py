"""Tests verifying worker lease security, lease token isolation, and auth hardening."""
import os
from pathlib import Path
import sys
import tempfile
import unittest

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

from fastapi.testclient import TestClient

from skyra_coding_service.app import create_app
from skyra_coding_service.auth import AuthService, Principal
from skyra_coding_service.config import CodingConfig
from skyra_coding_service.container import CodingServiceContainer
from skyra_coding_service.store.coding_store import CodingStore


class WorkerLeaseSecurityTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_lease_sec.sqlite3"
        self.store = CodingStore(self.db_path)
        self.auth = AuthService()
        _, self.controller_tok = self.auth.create_principal("ctrl_1", "controller")
        _, self.reviewer_tok = self.auth.create_principal("rev_1", "human_reviewer")
        _, self.worker_a_tok = self.auth.create_principal("worker_a", "worker")
        _, self.worker_b_tok = self.auth.create_principal("worker_b", "worker")

        self.config = CodingConfig(db_path=self.db_path)
        self.container = CodingServiceContainer.create(config=self.config, store=self.store, auth_service=self.auth)
        self.app = create_app(container=self.container)
        self.client = TestClient(self.app)

        # Create project and task with policy='full' so lease transitions directly to running
        self.project_id = self.store.create_project("ctrl_1", "sec_proj")
        self.store.set_policy("ctrl_1", self.project_id, "full", resources=["sec_file.txt"])
        self.task_id = self.store.create_coding_task(
            actor="ctrl_1",
            project_id=self.project_id,
            action="write",
            resource="sec_file.txt",
            payload={"action": "test"},
            request_id="req_sec_01",
        )

    def tearDown(self):
        self.container.close()
        if hasattr(self, "store") and self.store:
            self.store.close()
        self.temp_dir.cleanup()

    def test_controller_and_reviewer_cannot_see_lease_token(self):
        """Controller and Human Reviewer must never see lease_token when fetching task."""
        # First lease task by worker_a
        lease_resp = self.client.post(
            f"/v1/tasks/{self.task_id}/lease",
            headers={"Authorization": f"Bearer {self.worker_a_tok}"},
            json={"ttl_seconds": 60},
        )
        self.assertEqual(lease_resp.status_code, 200)
        actual_lease_token = lease_resp.json()["lease_token"]
        self.assertTrue(actual_lease_token)

        # Controller queries task
        ctrl_resp = self.client.get(
            f"/v1/tasks/{self.task_id}",
            headers={"Authorization": f"Bearer {self.controller_tok}"},
        )
        self.assertEqual(ctrl_resp.status_code, 200)
        self.assertIsNone(ctrl_resp.json().get("lease_token"))

        # Reviewer queries task
        rev_resp = self.client.get(
            f"/v1/tasks/{self.task_id}",
            headers={"Authorization": f"Bearer {self.reviewer_tok}"},
        )
        self.assertEqual(rev_resp.status_code, 200)
        self.assertIsNone(rev_resp.json().get("lease_token"))

    def test_worker_lease_token_isolation(self):
        """Only worker presenting matching X-Worker-Lease-Token can see lease_token in task response."""
        lease_resp = self.client.post(
            f"/v1/tasks/{self.task_id}/lease",
            headers={"Authorization": f"Bearer {self.worker_a_tok}"},
            json={"ttl_seconds": 60},
        )
        self.assertEqual(lease_resp.status_code, 200)
        actual_token = lease_resp.json()["lease_token"]

        # Worker A queries without presenting token -> None
        resp_a_no_tok = self.client.get(
            f"/v1/tasks/{self.task_id}",
            headers={"Authorization": f"Bearer {self.worker_a_tok}"},
        )
        self.assertEqual(resp_a_no_tok.status_code, 200)
        self.assertIsNone(resp_a_no_tok.json().get("lease_token"))

        # Worker A queries WITH matching header -> sees token
        resp_a_with_tok = self.client.get(
            f"/v1/tasks/{self.task_id}",
            headers={"Authorization": f"Bearer {self.worker_a_tok}", "X-Worker-Lease-Token": actual_token},
        )
        self.assertEqual(resp_a_with_tok.status_code, 200)
        self.assertEqual(resp_a_with_tok.json().get("lease_token"), actual_token)

        # Worker B queries with wrong token -> None
        resp_b_wrong = self.client.get(
            f"/v1/tasks/{self.task_id}",
            headers={"Authorization": f"Bearer {self.worker_b_tok}", "X-Worker-Lease-Token": "bogus_token"},
        )
        self.assertEqual(resp_b_wrong.status_code, 200)
        self.assertIsNone(resp_b_wrong.json().get("lease_token"))

    def test_lease_hijack_prevention(self):
        """Worker B cannot lease a task already actively leased by Worker A."""
        self.client.post(
            f"/v1/tasks/{self.task_id}/lease",
            headers={"Authorization": f"Bearer {self.worker_a_tok}"},
            json={"ttl_seconds": 60},
        )
        # Worker B tries to lease
        resp = self.client.post(
            f"/v1/tasks/{self.task_id}/lease",
            headers={"Authorization": f"Bearer {self.worker_b_tok}"},
            json={"ttl_seconds": 60},
        )
        self.assertEqual(resp.status_code, 409)

    def test_dual_header_ambiguity_rejection(self):
        """Supplying conflicting Authorization and X-Skyra-Token headers must return HTTP 400."""
        resp = self.client.get(
            "/v1/projects",
            headers={
                "Authorization": f"Bearer {self.controller_tok}",
                "X-Skyra-Token": "different_tok",
            },
        )
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Ambiguous authentication headers", resp.json()["detail"])

        # Matching headers should succeed
        resp_ok = self.client.get(
            "/v1/projects",
            headers={
                "Authorization": f"Bearer {self.controller_tok}",
                "X-Skyra-Token": self.controller_tok,
            },
        )
        self.assertEqual(resp_ok.status_code, 200)

    def test_token_revocation(self):
        """Revoked tokens must immediately be rejected with HTTP 401."""
        _, temp_token = self.auth.create_principal("temp_worker", "worker")
        resp1 = self.client.get("/v1/projects", headers={"Authorization": f"Bearer {temp_token}"})
        self.assertEqual(resp1.status_code, 200)

        revoked = self.auth.revoke_token(temp_token)
        self.assertTrue(revoked)

        resp2 = self.client.get("/v1/projects", headers={"Authorization": f"Bearer {temp_token}"})
        self.assertEqual(resp2.status_code, 401)


if __name__ == "__main__":
    unittest.main()
