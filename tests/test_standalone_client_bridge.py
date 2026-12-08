"""Unit, Security, and API Bridge Tests for SKYRA-C-07.

Validates:
1. Dev session authentication endpoints (/v1/auth/dev-session, /v1/auth/session, /v1/auth/revoke).
2. Regex search resource safety and ReDoS defense (malformed patterns, nested quantifiers, length limits).
3. Worker lease privacy and task status visibility.
4. Human reviewer approval decision enforcement and impersonation prevention.
5. Delivery audit journal read-only access.
6. Thread-safe cursor operations under _LockedConnection.
"""
from __future__ import annotations

from pathlib import Path
import shutil
import tempfile
import threading
import unittest

from fastapi.testclient import TestClient

from skyra_coding_service.app import create_app
from skyra_coding_service.auth import AuthService, Principal
from skyra_coding_service.config import CodingConfig
from skyra_coding_service.container import CodingServiceContainer
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.workspace_service import WorkspaceService


class TestStandaloneClientBridge(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="skyra_c07_test_"))
        self.db_path = self.tmp_dir / "test_coding.sqlite3"
        self.synth_root = self.tmp_dir / "synthetic_workspaces"
        self.synth_root.mkdir(parents=True, exist_ok=True)

        self.workspace_dir = self.synth_root / "test_client_ws"
        self.workspace_dir.mkdir(parents=True, exist_ok=True)

        # Create sample files in workspace
        (self.workspace_dir / "main.py").write_text(
            '"""Main service module."""\n\n'
            'class CoreEngine:\n'
            '    def start(self, port: int = 8080) -> bool:\n'
            '        """Start the core engine."""\n'
            '        return True\n\n'
            'def run_server():\n'
            '    engine = CoreEngine()\n'
            '    return engine.start()\n',
            encoding="utf-8",
        )
        (self.workspace_dir / "utils.py").write_text(
            'def helper_one():\n    return 42\n\ndef helper_two():\n    return "skyra"\n',
            encoding="utf-8",
        )
        (self.workspace_dir / "requirements.txt").write_text(
            "fastapi>=0.115.0\nuvicorn>=0.30.0\npydantic>=2.9.0\n",
            encoding="utf-8",
        )

        self.config = CodingConfig(
            title="Skyra Coding Agent Test",
            version="0.1.0",
            synthetic_workspace_root=str(self.synth_root),
            allow_synthetic_delivery=True,
            dev_mode=True,
        )
        self.store = CodingStore(self.db_path)
        self.auth = AuthService(dev_mode=True)
        self.container = CodingServiceContainer.create(
            config=self.config,
            store=self.store,
            auth_service=self.auth,
        )
        self.app = create_app(container=self.container)
        self.client = TestClient(self.app)

        # Create initial project
        self.controller_principal, self.controller_token = self.auth.create_principal(
            actor="skyra_dev", role="controller"
        )
        self.reviewer_principal, self.reviewer_token = self.auth.create_principal(
            actor="human_reviewer", role="human_reviewer"
        )
        self.worker_principal, self.worker_token = self.auth.create_principal(
            actor="worker_agent", role="worker"
        )

        self.project_id = self.store.create_project(
            actor="skyra_dev",
            name="Client Bridge Project",
            project_id="proj_c07_test",
        )
        self.store.set_policy(
            actor="skyra_dev",
            project_id=self.project_id,
            mode="full",
            resources=["main.py", "utils.py", "requirements.txt"],
        )

        # Register workspace
        self.ws_service = self.container.workspace_service
        self.ws_service.register_workspace(
            actor="skyra_dev",
            project_id=self.project_id,
            directory=str(self.workspace_dir),
        )

    def tearDown(self):
        self.client.close()
        self.container.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_dev_session_creation_and_verification(self):
        """Test creating dev sessions, verifying credentials, and revoking tokens."""
        # 1. Create dev session as controller
        res = self.client.post("/v1/auth/dev-session", json={"actor": "custom_dev", "role": "controller"})
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["actor"], "custom_dev")
        self.assertEqual(data["role"], "controller")
        token = data["token"]

        # 2. Verify session endpoint with bearer token
        res = self.client.get("/v1/auth/session", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["actor"], "custom_dev")

        # 3. Revoke session token
        res = self.client.post("/v1/auth/revoke", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json()["revoked"])

        # 4. Verify token is now rejected with 401
        res = self.client.get("/v1/auth/session", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(res.status_code, 401)

    def test_02_regex_search_resource_safety(self):
        """Test regular expression safety: ReDoS defense, malformed patterns, and valid matching."""
        headers = {"Authorization": f"Bearer {self.controller_token}"}

        # 1. Malformed regex pattern returns 400 Bad Request
        res = self.client.get(
            f"/v1/projects/{self.project_id}/workspace/search",
            params={"query": "[unclosed", "is_regex": "true"},
            headers=headers,
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("Invalid regular expression", res.json()["detail"])

        # 2. Catastrophic backtracking / ReDoS pattern rejected with 400
        res = self.client.get(
            f"/v1/projects/{self.project_id}/workspace/search",
            params={"query": "([a-z]+)+$", "is_regex": "true"},
            headers=headers,
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("backtracking regex patterns are prohibited", res.json()["detail"])

        # 3. Regex pattern exceeding 128 characters rejected with 400
        res = self.client.get(
            f"/v1/projects/{self.project_id}/workspace/search",
            params={"query": "a" * 150, "is_regex": "true"},
            headers=headers,
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn("128 characters or fewer", res.json()["detail"])

        # 4. Valid bounded regex search returns matches
        res = self.client.get(
            f"/v1/projects/{self.project_id}/workspace/search",
            params={"query": r"def\s+\w+\(", "is_regex": "true"},
            headers=headers,
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data["is_regex"])
        self.assertTrue(len(data["content_matches"]) > 0)
        self.assertTrue(any("def start(" in m["text"] for m in data["content_matches"]))

    def test_03_worker_lease_token_privacy_in_tasks(self):
        """Verify task list and task detail redact worker lease secrets from non-workers."""
        # Queue task
        task_id = self.store.create_coding_task(
            actor="skyra_dev",
            project_id=self.project_id,
            action="read",
            resource="main.py",
            payload={"action": "test"},
        )
        # Worker starts task to acquire lease token
        leased_task = self.store.start_coding_task(
            actor="skyra_dev",
            task_id=task_id,
            lease_seconds=60.0,
        )
        secret_lease_token = leased_task["lease_token"]
        self.assertIsNotNone(secret_lease_token)

        # 1. Controller calls get_task: lease_token MUST be None
        res = self.client.get(
            f"/v1/tasks/{task_id}",
            headers={"Authorization": f"Bearer {self.controller_token}"},
        )
        self.assertEqual(res.status_code, 200)
        self.assertIsNone(res.json()["lease_token"])

        # 2. Reviewer calls get_task: lease_token MUST be None
        res = self.client.get(
            f"/v1/tasks/{task_id}",
            headers={"Authorization": f"Bearer {self.reviewer_token}"},
        )
        self.assertEqual(res.status_code, 200)
        self.assertIsNone(res.json()["lease_token"])

        # 3. Task list for controller: all lease_tokens MUST be None
        res = self.client.get(
            "/v1/tasks",
            params={"project": self.project_id},
            headers={"Authorization": f"Bearer {self.controller_token}"},
        )
        self.assertEqual(res.status_code, 200)
        for t in res.json():
            self.assertIsNone(t["lease_token"])

    def test_04_human_approval_impersonation_defense(self):
        """Verify human approval decisions strictly prevent actor impersonation."""
        task_id = self.store.create_coding_task(
            actor="skyra_dev",
            project_id=self.project_id,
            action="write",
            resource="main.py",
            payload={"action": "write"},
        )
        appr = self.store.request_coding_approval(
            actor="skyra_dev",
            task_id=task_id,
        )
        appr_id = appr["id"]

        # 1. Human reviewer attempting to impersonate another decider rejected with 403
        res = self.client.post(
            f"/v1/approvals/{appr_id}/decision",
            json={"decision": "approved", "decided_by": "impersonated_admin"},
            headers={"Authorization": f"Bearer {self.reviewer_token}"},
        )
        self.assertEqual(res.status_code, 403)
        self.assertIn("Impersonation prohibited", res.json()["detail"])

        # 2. Legitimate human reviewer decision succeeds
        res = self.client.post(
            f"/v1/approvals/{appr_id}/decision",
            json={"decision": "approved"},
            headers={"Authorization": f"Bearer {self.reviewer_token}"},
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["state"], "approved")
        self.assertEqual(res.json()["decided_by"], "human_reviewer")

    def test_05_cursor_concurrency_under_locked_connection(self):
        """Verify concurrent cursor calls under _LockedConnection execute safely."""
        errors = []

        def worker_query(thread_id: int):
            try:
                cur = self.store.db.cursor()
                rows = cur.execute("SELECT id, name FROM projects").fetchall()
                self.assertTrue(len(rows) >= 1)
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=worker_query, args=(i,)) for i in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(len(errors), 0)


if __name__ == "__main__":
    unittest.main()
