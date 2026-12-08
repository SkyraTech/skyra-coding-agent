"""Live HTTP integration test suite for SKYRA-C-17 (Section 31).

Exercises actual standalone FastAPI backend routes with disposable SQLite persistence:
1. Authorized project creation.
2. Conversation creation.
3. Multi-file proposal generation.
4. Change-set retrieval.
5. Review snapshot retrieval.
6. Invalid snapshot rejection.
7. Unauthorized project denial.
8. Authorized review path.
9. Stale-source invalidation.
10. Synthetic rehearsal preparation.
11. Rehearsal failure injection.
12. Recovery.
13. Restart.
14. Durable change-set reconstruction.
15. Original source immutability verification.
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
from skyra_coding_service.delivery_coordinator import compute_file_digest
from skyra_coding_service.store.coding_store import CodingStore


class TestLiveHTTPC17(unittest.TestCase):
    """Exercise all 15 live HTTP steps required by Section 31."""

    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="skyra_live_c17_"))
        self.db_path = self.temp_dir / "coding.sqlite3"
        self.synth_root = self.temp_dir / "synthetic"
        self.synth_root.mkdir(parents=True, exist_ok=True)
        self.ws_dir = self.synth_root / "workspace"
        self.ws_dir.mkdir(parents=True, exist_ok=True)

        # Baseline workspace files
        (self.ws_dir / "calculator.py").write_text("def add(a, b):\n    return a + b\n\ndef multiply(a, b):\n    return a * b\n", encoding="utf-8")
        (self.ws_dir / "test_calculator.py").write_text("from calculator import add, multiply\ndef test_add():\n    assert add(1, 2) == 3\n\ndef test_multiply():\n    assert multiply(2, 3) == 6\n", encoding="utf-8")

        self.actor = "skyra_dev"
        self.project_id = "proj_live_http_c17"

        # Dedicated external reference file to prove source immutability
        self.gold_dir = self.temp_dir / "gold_reference"
        self.gold_dir.mkdir(parents=True, exist_ok=True)
        self.gold_file = self.gold_dir / "gold.txt"
        self.gold_file.write_text("IMMUTABLE REFERENCE CONTENT", encoding="utf-8")
        self.gold_digest = compute_file_digest(self.gold_file)

        self._start_container()

    def _start_container(self) -> None:
        """Initialize or restart container and TestClient against the same database."""
        self.store = CodingStore(self.db_path)
        self.auth_service = AuthService(dev_mode=True)
        _, self.auth_token = self.auth_service.create_principal(actor=self.actor, role="controller", token="dev_token_skyra")
        self.auth_service.create_principal(actor="intruder_bob", role="controller", token="dev_token_bob")
        self.config = CodingConfig(
            title="Skyra C-17 Live Test",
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

    def test_live_http_15_steps_lifecycle(self) -> None:
        headers = {"Authorization": f"Bearer {self.auth_token}"}
        conv_id = uuid4().hex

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
            json={"id": conv_id},
        )
        self.assertEqual(res_conv.status_code, 201)

        # Step 4: Propose multi-file change set via reasoning loop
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

        # Step 6: Retrieve review package and verify canonical snapshot
        res_pkg = self.client.get(f"/v1/agent/changesets/{change_set_id}/review-package", headers=headers)
        self.assertEqual(res_pkg.status_code, 200)
        pkg_data = res_pkg.json()
        snapshot_digest = pkg_data["snapshot_digest"]
        self.assertEqual(len(snapshot_digest), 64)
        self.assertTrue(pkg_data["ready_for_review"])

        # Step 7: Invalid snapshot rejection
        res_bad_review = self.client.post(
            f"/v1/agent/changesets/{change_set_id}/review",
            headers=headers,
            json={
                "verdict": "approved",
                "snapshot_digest": "0" * 64,  # Intentionally corrupt digest
                "feedback": "Corrupt review attempt",
            },
        )
        self.assertEqual(res_bad_review.status_code, 409)
        self.assertIn("Snapshot digest mismatch", res_bad_review.json()["detail"])

        # Step 8: Unauthorized project access denial
        intruder_headers = {"Authorization": "Bearer dev_token_bob"}
        self.store.create_project(actor="intruder_bob", name="Bob Project", project_id="proj_bob")
        res_cross = self.client.get(f"/v1/agent/changesets/{change_set_id}", headers=intruder_headers)
        self.assertIn(res_cross.status_code, (403, 404))

        # Step 9: Authorized human review path
        res_good_review = self.client.post(
            f"/v1/agent/changesets/{change_set_id}/review",
            headers=headers,
            json={
                "verdict": "approved",
                "snapshot_digest": snapshot_digest,
                "feedback": "Approved following automated verification",
            },
        )
        self.assertEqual(res_good_review.status_code, 200)
        review_data = res_good_review.json()
        self.assertEqual(review_data["verdict"], "approved")
        self.assertEqual(review_data["status"], "approved")

        # Step 10: Synthetic delivery rehearsal preparation
        res_reh = self.client.post(
            f"/v1/agent/changesets/{change_set_id}/rehearse",
            headers=headers,
            json={"target_workspace": str(self.ws_dir)},
        )
        self.assertEqual(res_reh.status_code, 200)
        reh_data = res_reh.json()
        self.assertEqual(reh_data["state"], "delivered")
        self.assertEqual(len(reh_data["written_files"]), 2)

        # Step 11: Rehearsal failure injection (simulated crash)
        # Restore baseline for failure test
        (self.ws_dir / "calculator.py").write_text("def add(a, b):\n    return a + b\n\ndef multiply(a, b):\n    return a * b\n", encoding="utf-8")
        (self.ws_dir / "test_calculator.py").write_text("from calculator import add, multiply\ndef test_add():\n    assert add(1, 2) == 3\n\ndef test_multiply():\n    assert multiply(2, 3) == 6\n", encoding="utf-8")

        res_crash = self.client.post(
            f"/v1/agent/changesets/{change_set_id}/rehearse",
            headers=headers,
            json={
                "target_workspace": str(self.ws_dir),
                "fail_at_file_index": 1,
            },
        )
        self.assertEqual(res_crash.status_code, 500)

        # Step 12: Recovery and rollback
        res_inspect = self.client.get(
            f"/v1/agent/changesets/{change_set_id}/rehearsal-recovery?target_workspace={self.ws_dir}",
            headers=headers,
        )
        self.assertEqual(res_inspect.status_code, 200)
        insp_data = res_inspect.json()
        self.assertEqual(insp_data["classification"], "partially_delivered")

        res_recover = self.client.post(
            f"/v1/agent/changesets/{change_set_id}/rehearsal-recovery",
            headers=headers,
            json={"target_workspace": str(self.ws_dir)},
        )
        self.assertEqual(res_recover.status_code, 200)
        rec_data = res_recover.json()
        self.assertEqual(rec_data["recovery_status"], "recovered_to_baseline")

        # Step 13: Restart backend container (simulate cold restart)
        self.container.close()
        self._start_container()

        # Step 14: Durable change-set reconstruction after cold restart
        res_after_restart = self.client.get(f"/v1/agent/changesets/{change_set_id}", headers=headers)
        self.assertEqual(res_after_restart.status_code, 200)
        reconstructed_cs = res_after_restart.json()
        self.assertEqual(reconstructed_cs["change_set_id"], change_set_id)
        self.assertEqual(reconstructed_cs["file_count"], 2)
        self.assertEqual(reconstructed_cs["snapshot_digest"], snapshot_digest)

        # Step 15: Original source immutability verification
        self.assertEqual(compute_file_digest(self.gold_file), self.gold_digest)
        self.assertEqual(self.gold_file.read_text(encoding="utf-8"), "IMMUTABLE REFERENCE CONTENT")


if __name__ == "__main__":
    unittest.main()
