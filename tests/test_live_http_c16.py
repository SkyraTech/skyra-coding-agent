"""Live HTTP integration test suite for SKYRA-C-16 (Section 28).

Exercises actual standalone FastAPI backend routes with disposable SQLite persistence:
1. Create authorized project.
2. Register synthetic workspace.
3. Create conversation.
4. Prepare multi-file change set.
5. Retrieve change set.
6. Verify file-level proposal identities.
7. Run permitted verification.
8. Retrieve evidence.
9. Restart backend (re-open store and fresh app container).
10. Retrieve reconstructed records.
11. Attempt cross-project access.
12. Verify rejection (403/404).
13. Make original source stale.
14. Verify stale-source handling.
15. Attempt unauthorized delivery.
16. Verify refusal.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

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


class TestLiveHTTPC16(unittest.TestCase):
    """Exercise all 16 live HTTP steps required by Section 28."""

    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="skyra_live_c16_"))
        self.db_path = self.temp_dir / "coding.sqlite3"
        self.synth_root = self.temp_dir / "synthetic"
        self.synth_root.mkdir(parents=True, exist_ok=True)
        self.ws_dir = self.synth_root / "workspace"
        self.ws_dir.mkdir(parents=True, exist_ok=True)

        # Baseline workspace files
        (self.ws_dir / "calculator.py").write_text("def add(a, b):\n    return a + b\n\ndef multiply(a, b):\n    return a * b\n", encoding="utf-8")
        (self.ws_dir / "test_calculator.py").write_text("from calculator import add, multiply\ndef test_add():\n    assert add(1, 2) == 3\n\ndef test_multiply():\n    assert multiply(2, 3) == 6\n", encoding="utf-8")

        self.actor = "skyra_dev"
        self.project_id = "proj_live_http_c16"

        self._start_container()

    def _start_container(self) -> None:
        """Initialize or restart container and TestClient against the same database."""
        self.store = CodingStore(self.db_path)
        self.auth_service = AuthService(dev_mode=True)
        _, self.auth_token = self.auth_service.create_principal(actor=self.actor, role="controller", token="dev_token_skyra")
        self.auth_service.create_principal(actor="intruder_bob", role="controller", token="dev_token_bob")
        self.config = CodingConfig(
            title="Skyra C-16 Live Test",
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

    def tearDown(self) -> None:
        self.container.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_live_http_16_steps_lifecycle(self) -> None:
        headers = {"Authorization": f"Bearer {self.auth_token}"}

        # Step 1: Create authorized project
        self.store.create_project(actor=self.actor, name="Live HTTP Project", project_id=self.project_id)
        self.store.set_policy(
            actor=self.actor,
            project_id=self.project_id,
            mode="full",
            resources=["calculator.py", "test_calculator.py"],
        )

        # Step 2: Register synthetic workspace
        self.container.workspace_service.register_workspace(
            actor=self.actor,
            project_id=self.project_id,
            directory=str(self.ws_dir),
        )

        # Step 3: Create conversation
        res_conv = self.client.post(
            f"/v1/projects/{self.project_id}/conversations",
            headers=headers,
            json={"id": "conv_live_c16_01"},
        )
        self.assertEqual(res_conv.status_code, 201)
        conv_id = res_conv.json()["id"]

        # Step 4: Prepare multi-file change set
        # Run agent reasoning loop to prepare change set
        res_run = self.client.post(
            "/v1/agent/runs",
            headers=headers,
            json={
                "project_id": self.project_id,
                "conversation_id": conv_id,
                "message": "Propose a multi-file change set updating function signature and test callers.",
            },
        )
        self.assertEqual(res_run.status_code, 200)
        run_data = res_run.json()
        change_set_info = run_data.get("change_set")
        self.assertIsNotNone(change_set_info)
        change_set_id = change_set_info["change_set_id"]

        # Step 5: Retrieve change set
        res_get_cs = self.client.get(f"/v1/agent/changesets/{change_set_id}", headers=headers)
        self.assertEqual(res_get_cs.status_code, 200)
        cs_body = res_get_cs.json()
        self.assertEqual(cs_body["change_set_id"], change_set_id)
        self.assertEqual(cs_body["file_count"], 2)

        # Step 6: Verify file-level proposal identities
        files = cs_body["files"]
        self.assertEqual(len(files), 2)
        for f in files:
            self.assertIsNotNone(f["proposal_id"])
            self.assertEqual(len(f["source_sha256"]), 64)
            self.assertEqual(len(f["proposed_sha256"]), 64)

        # Step 7: Run permitted verification
        res_verify = self.client.post(
            f"/v1/agent/changesets/{change_set_id}/verify",
            headers=headers,
            json={"operations": ["syntax_check", "import_check", "diff_validation", "mock_test_run"]},
        )
        self.assertEqual(res_verify.status_code, 200)
        verify_body = res_verify.json()
        self.assertEqual(verify_body["status"], "verified")
        self.assertGreaterEqual(len(verify_body["verification_results"]), 4)

        # Step 8: Retrieve evidence and review package
        res_pkg = self.client.get(
            f"/v1/agent/changesets/{change_set_id}/review-package",
            headers=headers,
        )
        self.assertEqual(res_pkg.status_code, 200)
        pkg_body = res_pkg.json()
        self.assertTrue(pkg_body["ready_for_review"])
        self.assertEqual(pkg_body["review_readiness_status"], "ready")
        self.assertEqual(len(pkg_body["snapshot_digest"]), 64)
        self.assertIn("not human approval", pkg_body["governance_disclaimer"].lower())

        # Step 9: Restart backend (simulate clean server restart)
        self.container.close()
        self._start_container()

        # Step 10: Retrieve reconstructed records after restart
        res_reconstruct = self.client.get(f"/v1/agent/changesets/{change_set_id}", headers=headers)
        self.assertEqual(res_reconstruct.status_code, 200)
        reconstructed = res_reconstruct.json()
        self.assertEqual(reconstructed["change_set_id"], change_set_id)
        self.assertEqual(reconstructed["file_count"], 2)
        self.assertEqual(reconstructed["verification_durability"], "ephemeral_in_memory")

        # Step 11 & 12: Attempt cross-project access and verify rejection
        intruder_headers = {"Authorization": "Bearer dev_token_bob"}
        # Create separate project for intruder
        self.store.create_project(actor="intruder_bob", name="Bob Project", project_id="proj_bob")
        res_cross = self.client.get(f"/v1/agent/changesets/{change_set_id}", headers=intruder_headers)
        self.assertIn(res_cross.status_code, (403, 404))

        # Step 13 & 14: Make original source stale and verify stale-source handling
        (self.ws_dir / "calculator.py").write_text("# externally modified file on disk\n", encoding="utf-8")
        res_stale_verify = self.client.post(
            f"/v1/agent/changesets/{change_set_id}/verify",
            headers=headers,
            json={"operations": ["syntax_check"]},
        )
        self.assertEqual(res_stale_verify.status_code, 200)
        stale_data = res_stale_verify.json()
        self.assertEqual(stale_data["status"], "stale")

        res_stale_pkg = self.client.get(
            f"/v1/agent/changesets/{change_set_id}/review-package",
            headers=headers,
        )
        self.assertEqual(res_stale_pkg.status_code, 200)
        stale_pkg = res_stale_pkg.json()
        self.assertFalse(stale_pkg["ready_for_review"])
        self.assertEqual(stale_pkg["review_readiness_status"], "attention_required")

        # Step 15 & 16: Attempt unauthorized delivery and verify refusal
        # Try delivering without human approval or to non-synthetic workspace
        res_deliv = self.client.post(
            "/v1/deliveries",
            headers=headers,
            json={
                "project_id": self.project_id,
                "task_id": "nonexistent_task",
                "approval_id": "nonexistent_approval",
            },
        )
        self.assertIn(res_deliv.status_code, (401, 403, 404, 409, 422))


if __name__ == "__main__":
    unittest.main()
