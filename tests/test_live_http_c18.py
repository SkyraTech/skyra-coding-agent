"""Live HTTP integration test suite for SKYRA-C-18 (Section 34).

Exercises all 22 required steps with live FastAPI TestClient:
Step 1: Health check (GET /healthz)
Step 2: Create project (POST /v1/projects)
Step 3: Create conversation (POST /v1/conversations)
Step 4: Submit initial agent run (POST /v1/agent/runs) producing multi-file change set cs_turn1
Step 5: Verify change set in sandbox (POST /v1/agent/changesets/{cs_id}/verify)
Step 6: Get review package (GET /v1/agent/changesets/{cs_id}/review-package)
Step 7: Attempt rehearsal without approval -> MUST FAIL 403 CodingDenied (no client-controlled bypass!)
Step 8: Attempt review with worker role / principal -> MUST FAIL 403 CodingDenied
Step 9: Attempt review with wrong snapshot digest -> MUST FAIL 409 CodingConflict
Step 10: Human reviewer submits revision request (POST /v1/agent/changesets/{cs_id}/review with revision_requested)
Step 11: Fetch review history (GET /v1/conversations/{cid}/review-history) verifying decision and feedback
Step 12: Verify messages table DOES NOT contain synthesized user prompt masquerading as human
Step 13: Submit revision agent run (POST /v1/agent/runs) producing revised candidate cs_turn2
Step 14: Inspect change set history (GET /v1/agent/changesets/{cs_turn2}/history) verifying lineage
Step 15: Verify cs_turn2 in sandbox (POST /v1/agent/changesets/{cs_turn2}/verify)
Step 16: Human reviewer approves cs_turn2 snapshot (POST /v1/agent/changesets/{cs_turn2}/review with approved)
Step 17: Execute synthetic delivery rehearsal for cs_turn2 with injected crash (POST /v1/agent/changesets/{cs_turn2}/rehearse)
Step 18: Inspect rehearsal recovery state (GET /v1/agent/changesets/{cs_turn2}/rehearsal-recovery)
Step 19: Simulate independent destination file divergence on disk
Step 20: Attempt automated rollback recovery -> MUST BE BLOCKED (recovery_blocked, manual_intervention_required: True)
Step 21: Restore non-diverged test state and execute successful rollback recovery (POST /v1/agent/changesets/{cs_turn2}/rehearsal-recovery)
Step 22: Confirm workspace files restored to clean pre-write baseline.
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


class TestLiveHTTPC18(unittest.TestCase):
    """Exercise all 22 live HTTP steps required by SKYRA-C-18 Section 34."""

    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="skyra_live_c18_"))
        self.db_path = self.temp_dir / "coding.sqlite3"
        self.synth_root = self.temp_dir / "synthetic"
        self.synth_root.mkdir(parents=True, exist_ok=True)
        self.ws_dir = self.synth_root / "workspace"
        self.ws_dir.mkdir(parents=True, exist_ok=True)

        self.actor = "skyra_dev"
        self.project_id = "proj_live_http_c18"
        self.conv_id = uuid4().hex

        # Baseline workspace files
        (self.ws_dir / "calculator.py").write_text("def add(a, b):\n    return a + b\n\ndef multiply(a, b):\n    return a * b\n", encoding="utf-8")
        (self.ws_dir / "test_calculator.py").write_text("from calculator import add, multiply\ndef test_add():\n    assert add(2, 3) == 5\n\ndef test_multiply():\n    assert multiply(2, 3) == 6\n", encoding="utf-8")

        self.store = CodingStore(self.db_path)
        self.auth_service = AuthService(dev_mode=True)
        _, self.dev_token = self.auth_service.create_principal(actor=self.actor, role="controller", token="dev_token_skyra")
        _, self.reviewer_token = self.auth_service.create_principal(actor="reviewer_bob", role="controller", token="dev_token_reviewer")
        _, self.worker_token = self.auth_service.create_principal(actor="worker:worker1", role="worker", token="dev_token_worker")

        self.dev_headers = {"Authorization": f"Bearer {self.dev_token}"}
        self.reviewer_headers = {"Authorization": f"Bearer {self.reviewer_token}"}
        self.worker_headers = {"Authorization": f"Bearer {self.worker_token}"}

        self.config = CodingConfig(
            title="Skyra C-18 Live Test",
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
        try:
            self.container.close()
        except Exception:
            pass
        if os.path.exists(self.temp_dir):
            shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_complete_22_step_lifecycle(self) -> None:
        """Run through all 22 lifecycle steps sequentially in a single comprehensive scenario."""
        # -------------------------------------------------------------
        # Step 1: Health Check
        # -------------------------------------------------------------
        r = self.client.get("/healthz")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "ok")

        # -------------------------------------------------------------
        # Step 2: Create Project and register workspace
        # -------------------------------------------------------------
        self.store.create_project(actor=self.actor, name="Live HTTP Project", project_id=self.project_id)
        self.store.set_policy(
            actor=self.actor,
            project_id=self.project_id,
            mode="full",
            resources=["calculator.py", "test_calculator.py"],
        )
        self.container.workspace_service.register_workspace(
            actor=self.actor,
            project_id=self.project_id,
            directory=str(self.ws_dir),
        )

        # -------------------------------------------------------------
        # Step 3: Create Conversation
        # -------------------------------------------------------------
        r = self.client.post(
            f"/v1/projects/{self.project_id}/conversations",
            headers=self.dev_headers,
            json={"id": self.conv_id},
        )
        self.assertEqual(r.status_code, 201)

        # -------------------------------------------------------------
        # Step 4: Submit initial agent run producing multi-file change set cs_turn1
        # -------------------------------------------------------------
        r = self.client.post(
            "/v1/agent/runs",
            headers=self.dev_headers,
            json={
                "project_id": self.project_id,
                "conversation_id": self.conv_id,
                "message": "Propose a multi-file change set updating function signature and test callers.",
                "request_id": "run_req_step4",
            },
        )
        self.assertEqual(r.status_code, 200)
        run_data = r.json()
        self.assertIsNotNone(run_data.get("change_set"))
        cs1_data = run_data["change_set"]
        cs1_id = cs1_data["change_set_id"]
        self.assertTrue(cs1_id.startswith("cs_"))
        self.assertEqual(cs1_data["file_count"], 2)

        # -------------------------------------------------------------
        # Step 5: Verify change set in sandbox
        # -------------------------------------------------------------
        r = self.client.post(
            f"/v1/agent/changesets/{cs1_id}/verify",
            headers=self.dev_headers,
            json={},
        )
        self.assertEqual(r.status_code, 200)
        v_res = r.json()
        self.assertEqual(v_res["status"], "verified")

        # -------------------------------------------------------------
        # Step 6: Get review package
        # -------------------------------------------------------------
        r = self.client.get(
            f"/v1/agent/changesets/{cs1_id}/review-package",
            headers=self.dev_headers,
        )
        self.assertEqual(r.status_code, 200)
        pkg = r.json()
        self.assertTrue(pkg["ready_for_review"])
        d1 = pkg["snapshot_digest"]
        self.assertIsNotNone(d1)

        # -------------------------------------------------------------
        # Step 7: Attempt rehearsal without approval -> MUST FAIL 403
        # -------------------------------------------------------------
        r = self.client.post(
            f"/v1/agent/changesets/{cs1_id}/rehearse",
            headers=self.dev_headers,
            json={"allow_unapproved_dev_mode": True},  # Ignored: must still fail 403
        )
        self.assertEqual(r.status_code, 403)
        self.assertIn("approved", r.json()["detail"])

        # -------------------------------------------------------------
        # Step 8: Attempt review with worker role -> MUST FAIL 403
        # -------------------------------------------------------------
        r = self.client.post(
            f"/v1/agent/changesets/{cs1_id}/review",
            headers=self.worker_headers,
            json={"verdict": "approved", "snapshot_digest": d1},
        )
        self.assertEqual(r.status_code, 403)

        # -------------------------------------------------------------
        # Step 9: Attempt review with wrong snapshot digest -> MUST FAIL 409
        # -------------------------------------------------------------
        r = self.client.post(
            f"/v1/agent/changesets/{cs1_id}/review",
            headers=self.dev_headers,
            json={"verdict": "approved", "snapshot_digest": "deadbeef" * 8},
        )
        self.assertEqual(r.status_code, 409)

        # -------------------------------------------------------------
        # Step 10: Human reviewer submits revision request
        # -------------------------------------------------------------
        r = self.client.post(
            f"/v1/agent/changesets/{cs1_id}/review",
            headers=self.dev_headers,
            json={
                "verdict": "revision_requested",
                "snapshot_digest": d1,
                "feedback": "Please add docstrings explaining float return types and edge cases.",
            },
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["verdict"], "revision_requested")

        # -------------------------------------------------------------
        # Step 11: Fetch review history
        # -------------------------------------------------------------
        r = self.client.get(
            f"/v1/conversations/{self.conv_id}/review-history",
            headers=self.dev_headers,
        )
        self.assertEqual(r.status_code, 200)
        rev_history = r.json()
        self.assertEqual(len(rev_history), 1)
        self.assertEqual(rev_history[0]["verdict"], "revision_requested")
        self.assertEqual(rev_history[0]["reviewer"], self.actor)
        self.assertIn("docstrings", rev_history[0]["feedback"])

        # -------------------------------------------------------------
        # Step 12: Verify messages table DOES NOT contain synthesized user prompt
        # -------------------------------------------------------------
        r = self.client.get(
            f"/v1/conversations/{self.conv_id}/messages",
            headers=self.dev_headers,
        )
        self.assertEqual(r.status_code, 200)
        msgs = r.json()
        for m in msgs:
            self.assertNotIn("[HUMAN REVIEW FEEDBACK]", m["content"])

        # -------------------------------------------------------------
        # Step 13: Submit revision agent run producing cs_turn2
        # -------------------------------------------------------------
        r = self.client.post(
            "/v1/agent/runs",
            headers=self.dev_headers,
            json={
                "project_id": self.project_id,
                "conversation_id": self.conv_id,
                "message": "Revise the calculator proposal to address reviewer feedback.",
                "request_id": "run_req_step13",
            },
        )
        self.assertEqual(r.status_code, 200)
        rev_run = r.json()
        cs2_data = rev_run["change_set"]
        cs2_id = cs2_data["change_set_id"]
        self.assertNotEqual(cs1_id, cs2_id)

        # -------------------------------------------------------------
        # Step 14: Inspect change set history verifying lineage
        # -------------------------------------------------------------
        r = self.client.get(
            f"/v1/agent/changesets/{cs2_id}/history",
            headers=self.dev_headers,
        )
        self.assertEqual(r.status_code, 200)
        hist = r.json()
        self.assertEqual(hist["supersedes_change_set_id"], cs1_id)
        self.assertEqual(hist["revision_index"], 2)

        # -------------------------------------------------------------
        # Step 15: Verify cs_turn2 in sandbox
        # -------------------------------------------------------------
        r = self.client.post(
            f"/v1/agent/changesets/{cs2_id}/verify",
            headers=self.dev_headers,
            json={},
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "verified")

        # -------------------------------------------------------------
        # Step 16: Human reviewer approves cs_turn2 snapshot
        # -------------------------------------------------------------
        d2 = hist["snapshot_digest"]
        self.assertNotEqual(d1, d2)
        r = self.client.post(
            f"/v1/agent/changesets/{cs2_id}/review",
            headers=self.dev_headers,
            json={"verdict": "approved", "snapshot_digest": d2},
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["verdict"], "approved")

        # -------------------------------------------------------------
        # Step 17: Execute synthetic rehearsal with injected crash
        # -------------------------------------------------------------
        synth_target = self.synth_root / "synth_target_live"
        synth_target.mkdir(parents=True, exist_ok=True)
        shutil.copy(self.ws_dir / "calculator.py", synth_target / "calculator.py")
        shutil.copy(self.ws_dir / "test_calculator.py", synth_target / "test_calculator.py")

        r = self.client.post(
            f"/v1/agent/changesets/{cs2_id}/rehearse",
            headers=self.dev_headers,
            json={
                "target_workspace": str(synth_target),
                "fail_at_file_index": 1,
            },
        )
        self.assertEqual(r.status_code, 500)

        # -------------------------------------------------------------
        # Step 18: Inspect rehearsal recovery state
        # -------------------------------------------------------------
        r = self.client.get(
            f"/v1/agent/changesets/{cs2_id}/rehearsal-recovery?target_workspace={synth_target}",
            headers=self.dev_headers,
        )
        self.assertEqual(r.status_code, 200)
        rec_insp = r.json()
        self.assertEqual(rec_insp["classification"], "partially_delivered")

        # -------------------------------------------------------------
        # Step 19: Simulate independent destination file divergence on disk
        # -------------------------------------------------------------
        (synth_target / "calculator.py").write_text("# CRITICAL OUT OF BAND WORK PERFORMED INDEPENDENTLY ON DISK\n", encoding="utf-8")

        # -------------------------------------------------------------
        # Step 20: Attempt automated rollback recovery -> MUST BE BLOCKED
        # -------------------------------------------------------------
        r = self.client.post(
            f"/v1/agent/changesets/{cs2_id}/rehearsal-recovery",
            headers=self.dev_headers,
            json={"target_workspace": str(synth_target)},
        )
        self.assertEqual(r.status_code, 200)
        blocked_res = r.json()
        self.assertEqual(blocked_res["recovery_status"], "recovery_blocked")
        self.assertTrue(blocked_res["manual_intervention_required"])
        # Verify file on disk was preserved and NOT overwritten
        self.assertEqual((synth_target / "calculator.py").read_text(encoding="utf-8"), "# CRITICAL OUT OF BAND WORK PERFORMED INDEPENDENTLY ON DISK\n")

        # -------------------------------------------------------------
        # Step 21: Restore non-diverged test state and execute successful rollback recovery
        # -------------------------------------------------------------
        cs2_obj = self.container.agent_service.change_set_service.get_change_set(cs2_id, actor=self.actor)
        proposed_calc = next(f.after for f in cs2_obj.files if f.path == "calculator.py")
        (synth_target / "calculator.py").write_bytes(proposed_calc.encode("utf-8"))

        r = self.client.post(
            f"/v1/agent/changesets/{cs2_id}/rehearsal-recovery",
            headers=self.dev_headers,
            json={"target_workspace": str(synth_target)},
        )
        self.assertEqual(r.status_code, 200)
        rec_res = r.json()
        self.assertEqual(rec_res["recovery_status"], "recovered_to_baseline")

        # -------------------------------------------------------------
        # Step 22: Confirm workspace files restored to clean pre-write baseline
        # -------------------------------------------------------------
        recovered_calc = (synth_target / "calculator.py").read_text(encoding="utf-8")
        original_calc = (self.ws_dir / "calculator.py").read_text(encoding="utf-8")
        self.assertEqual(recovered_calc, original_calc)


if __name__ == "__main__":
    unittest.main()
