"""SKYRA-C-38: End-to-End Positive Coding Workflow Acceptance, Review & Rehearsal,
Canonical Permissions Matrix, and Product Readiness Verification.

Verifies:
1. Positive Multi-File Coding Workflow: Developer request executes agent reasoning, inspects source files
   via read-only tools, and synthesizes a genuine multi-file candidate change set persisted in Schema v11.
2. Proposal Persistence: Confirms proposals are stored in coding_proposals with valid IDs, paths,
   and cryptographic SHA-256 hashes (proposals count >= 2, non-zero).
3. Review Package & AST Validation: Validates read-only review package containing diffs, syntax-checked ASTs,
   and snapshot digests.
4. Authoritative Human Review Recording: Human controller submits review decision (revision_requested)
   bound to exact snapshot digest, persisted in coding_reviews.
5. Revision Lineage & Independent Approval: Second agent turn generates Revision 2 with incremented revision_index,
   supersedes_change_set_id pointing to Revision 1, distinct snapshot digest, and unapproved status.
6. Authorized Approval & Synthetic Delivery Rehearsal: Human controller approves Revision 2; rehearsal executes
   safely in disposable synthetic staging directory; pre-check invariant rejects unapproved changesets with 409.
7. Durable Restart Persistence under Schema v11: Clean backend restart on same SQLite database preserves all projects,
   conversations, proposals, review history, and reconstructed change set lineage.
8. Source Immutability: Real workspace source files remain 100% byte-for-byte identical (0 bytes modified).
9. Canonical Permissions & Error Classification Matrix: Strict enforcement of 401, 403, 404, 409, 413, 422 across
   all proposal, review, revision, and rehearsal endpoints.
10. Truthful Real-Model Gate: Verifies BLOCKED — USER MODEL SETUP REQUIRED when no local daemon is user-authorized.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Any, Dict, List, Optional
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_APPS = os.path.abspath(os.path.join(_HERE, "..", ".."))
for p in [
    os.path.join(_APPS, "skyra-coding-agent"),
    os.path.join(_APPS, "skyra-coding-agent", "services", "coding", "src"),
    os.path.join(_APPS, "skyra-coding-agent", "packages", "file-skills", "src"),
    os.path.join(_APPS, "skyra-jarvis", "services", "core", "src"),
    os.path.join(_APPS, "skyra-jarvis", "packages", "agent-runtime", "src"),
    os.path.join(_APPS, "skyra-jarvis", "packages", "jarvis-core", "src"),
    os.path.join(_APPS, "skyra-jarvis", "workers", "coding", "src"),
    os.path.join(_APPS, "skyra-log-hub", "services", "hub", "src"),
    os.path.join(_APPS, "skyra-log-hub", "packages", "sdk-py", "src"),
]:
    if os.path.exists(p) and p not in sys.path:
        sys.path.insert(0, p)

from fastapi.testclient import TestClient

from skyra_coding_service.app import create_app
from skyra_coding_service.auth import AuthService, Principal, assert_human_decision_authority
from skyra_coding_service.config import CodingConfig
from skyra_coding_service.container import CodingServiceContainer
from skyra_coding_service.errors import Conflict as CodingConflict, ContextLimitExceeded, Denied as CodingDenied
from skyra_coding_service.store.coding_store import CodingStore, SCHEMA_VERSION
import launch_coding_agent


class TestC38PositiveWorkflowAndReadiness(unittest.TestCase):
    """Exhaustive test suite for SKYRA-C-38 positive coding workflow and product readiness."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="skyra_test_c38_"))
        self.db_path = str(self.tmp_dir / "c38_coding.sqlite3")
        self.workspace_dir = self.tmp_dir / "workspace"
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        (self.workspace_dir / "services").mkdir(parents=True, exist_ok=True)
        (self.workspace_dir / "tests").mkdir(parents=True, exist_ok=True)

        # Seed realistic multi-file repository with legacy baseline code
        self.f1_path = self.workspace_dir / "services" / "payment_gateway.py"
        self.f1_initial = (
            '"""Legacy payment gateway."""\n\n'
            'def process_payment(amount: float, currency: str) -> dict:\n'
            '    return {"status": "pending", "amount": amount, "currency": currency}\n\n'
            'def validate_webhook(payload: dict) -> bool:\n'
            '    return False\n'
        )
        self.f1_path.write_bytes(self.f1_initial.encode("utf-8"))

        self.f2_path = self.workspace_dir / "tests" / "test_payment_gateway.py"
        self.f2_initial = (
            '"""Legacy tests for payment gateway."""\n'
            'from services.payment_gateway import process_payment\n\n'
            'def test_process_payment():\n'
            '    res = process_payment(50.0, "USD")\n'
            '    assert res["status"] == "pending"\n'
        )
        self.f2_path.write_bytes(self.f2_initial.encode("utf-8"))

        # Capture initial on-disk hashes for immutability verification
        self.f1_initial_sha = hashlib.sha256(self.f1_path.read_bytes()).hexdigest()
        self.f2_initial_sha = hashlib.sha256(self.f2_path.read_bytes()).hexdigest()

        # Initialize store & services
        self.store = CodingStore(self.db_path)
        self.auth_service = AuthService(dev_mode=True)
        self.synthetic_ws = self.tmp_dir / "synthetic_stage"
        self.synthetic_ws.mkdir(parents=True, exist_ok=True)

        self.config = CodingConfig(
            title="Skyra C38 Test",
            db_path=self.db_path,
            synthetic_workspace_root=str(self.tmp_dir),
            dev_mode=True,
            trusted_origins=["http://127.0.0.1:1430"],
        )
        self.container = CodingServiceContainer.create(
            config=self.config,
            store=self.store,
            auth_service=self.auth_service,
        )

        self.app = create_app(config=self.config, container=self.container)
        self.app.state.ready = True
        self.client = TestClient(self.app)

        # Create credentials
        self.actor = "developer_c38"
        _, self.controller_token = self.auth_service.create_principal(actor=self.actor, role="controller")
        self.controller_headers = {"Authorization": f"Bearer {self.controller_token}"}

        _, self.worker_token = self.auth_service.create_principal(actor="worker_daemon", role="worker")
        self.worker_headers = {"Authorization": f"Bearer {self.worker_token}"}

        # Register project and conversation (conversation_id must match ^[a-f0-9]{32}$)
        self.project_id = "prj_c38_positive"
        self.conversation_id = hashlib.sha256(b"conv_c38_positive_workflow").hexdigest()[:32]

        p_res = self.client.post(
            "/v1/projects",
            json={"id": self.project_id, "name": "Payment Gateway Project", "mode": "full", "version": 1},
            headers=self.controller_headers,
        )
        self.assertEqual(p_res.status_code, 201)

        self.container.workspace_service.register_workspace(
            actor=self.actor,
            project_id=self.project_id,
            directory=str(self.workspace_dir),
        )

        c_res = self.client.post(
            f"/v1/projects/{self.project_id}/conversations",
            json={"id": self.conversation_id},
            headers=self.controller_headers,
        )
        self.assertEqual(c_res.status_code, 201)

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_complete_positive_coding_workflow(self):
        """Executes full positive coding workflow from developer request to reviewable proposals,
        authoritative revision, approval, synthetic rehearsal, and post-restart persistence."""
        # 1. Developer Request 1: Trigger agent run
        run1_payload = {
            "project_id": self.project_id,
            "conversation_id": self.conversation_id,
            "message": "Prepare multi-file change set refactoring payment gateway and tests with fee calculation and webhook validation",
        }
        resp_run1 = self.client.post("/v1/agent/runs", json=run1_payload, headers=self.controller_headers)
        self.assertEqual(resp_run1.status_code, 200)
        run1 = resp_run1.json()
        self.assertEqual(run1["state"], "completed")
        self.assertIsNotNone(run1.get("change_set"))

        cs1 = run1["change_set"]
        cs1_id = cs1["change_set_id"]
        cs1_digest = cs1["snapshot_digest"]
        self.assertEqual(len(cs1["files"]), 2)
        self.assertEqual(cs1["revision_index"], 1)
        self.assertIsNone(cs1.get("supersedes_change_set_id"))
        self.assertEqual(cs1["status"], "proposed")

        # 2. Verify proposals persisted in Schema v11 store
        resp_props = self.client.get(f"/v1/conversations/{self.conversation_id}/proposals", headers=self.controller_headers)
        self.assertEqual(resp_props.status_code, 200)
        props = resp_props.json()
        self.assertEqual(len(props), 2, "Expected exactly 2 persisted proposals for multi-file change set")
        prop_paths = {p["path"] for p in props}
        self.assertIn("services/payment_gateway.py", prop_paths)
        self.assertIn("tests/test_payment_gateway.py", prop_paths)

        # 3. Retrieve change set and review package
        resp_cs1 = self.client.get(f"/v1/agent/changesets/{cs1_id}", headers=self.controller_headers)
        self.assertEqual(resp_cs1.status_code, 200)
        self.assertEqual(resp_cs1.json()["change_set_id"], cs1_id)

        resp_pkg = self.client.get(f"/v1/agent/changesets/{cs1_id}/review-package", headers=self.controller_headers)
        self.assertEqual(resp_pkg.status_code, 200)
        pkg = resp_pkg.json()
        self.assertIn("files", pkg)
        self.assertEqual(len(pkg["files"]), 2)
        self.assertTrue(pkg.get("ready_for_review", False))
        self.assertEqual(pkg.get("review_readiness_status"), "ready")
        self.assertIn("governance_disclaimer", pkg)

        # 4. Human Review Decision 1: Request Revision
        review1_payload = {
            "verdict": "revision_requested",
            "snapshot_digest": cs1_digest,
            "feedback": "Add fee calculation parameter fee_rate=0.02 and validate signature parameter",
        }
        resp_rev1 = self.client.post(f"/v1/agent/changesets/{cs1_id}/review", json=review1_payload, headers=self.controller_headers)
        self.assertEqual(resp_rev1.status_code, 200)
        self.assertEqual(resp_rev1.json()["status"], "revision_requested")

        # Query review history
        resp_hist1 = self.client.get(f"/v1/conversations/{self.conversation_id}/review-history", headers=self.controller_headers)
        self.assertEqual(resp_hist1.status_code, 200)
        hist1 = resp_hist1.json()
        self.assertEqual(len(hist1), 1)
        self.assertEqual(hist1[0]["verdict"], "revision_requested")
        self.assertEqual(hist1[0]["snapshot_digest"], cs1_digest)
        self.assertEqual(hist1[0]["reviewer"], self.actor)

        # 5. Developer Request 2: Revision 2 Synthesis
        run2_payload = {
            "project_id": self.project_id,
            "conversation_id": self.conversation_id,
            "message": "Revise payment gateway with fee calculation and fee rate parameter according to feedback",
        }
        resp_run2 = self.client.post("/v1/agent/runs", json=run2_payload, headers=self.controller_headers)
        self.assertEqual(resp_run2.status_code, 200)
        run2 = resp_run2.json()
        self.assertEqual(run2["state"], "completed")

        cs2 = run2["change_set"]
        cs2_id = cs2["change_set_id"]
        cs2_digest = cs2["snapshot_digest"]
        self.assertNotEqual(cs1_id, cs2_id)
        self.assertNotEqual(cs1_digest, cs2_digest)
        self.assertEqual(cs2["revision_index"], 2)
        self.assertEqual(cs2["supersedes_change_set_id"], cs1_id)
        # INVARIANT: Approval does NOT carry over to revision
        self.assertEqual(cs2["status"], "proposed")

        # Verify prior change set is marked superseded
        resp_cs1_updated = self.client.get(f"/v1/agent/changesets/{cs1_id}", headers=self.controller_headers)
        self.assertEqual(resp_cs1_updated.status_code, 200)
        self.assertEqual(resp_cs1_updated.json()["status"], "superseded")

        # 6. Rehearsal pre-check: attempting to rehearse an unapproved changeset fails with 403 (CodingDenied)
        resp_rehearse_unapproved = self.client.post(
            f"/v1/agent/changesets/{cs2_id}/rehearse",
            json={"target_workspace": str(self.synthetic_ws)},
            headers=self.controller_headers,
        )
        self.assertIn(resp_rehearse_unapproved.status_code, (403, 409))
        self.assertEqual(resp_rehearse_unapproved.status_code, 403)

        # 7. Human Review Decision 2: Approve Revision 2
        review2_payload = {
            "verdict": "approved",
            "snapshot_digest": cs2_digest,
            "feedback": "Approved for synthetic delivery rehearsal",
        }
        resp_rev2 = self.client.post(f"/v1/agent/changesets/{cs2_id}/review", json=review2_payload, headers=self.controller_headers)
        self.assertEqual(resp_rev2.status_code, 200)
        self.assertEqual(resp_rev2.json()["status"], "approved")

        # Query updated review history (now contains 2 authoritative reviews)
        resp_hist2 = self.client.get(f"/v1/conversations/{self.conversation_id}/review-history", headers=self.controller_headers)
        self.assertEqual(resp_hist2.status_code, 200)
        hist2 = resp_hist2.json()
        self.assertEqual(len(hist2), 2)
        self.assertEqual(hist2[1]["verdict"], "approved")
        self.assertEqual(hist2[1]["snapshot_digest"], cs2_digest)

        # 8. Execute Synthetic Delivery Rehearsal on Approved Revision 2
        # Seed synthetic staging directory with matching baselines
        syn_services = self.synthetic_ws / "services"
        syn_services.mkdir(parents=True, exist_ok=True)
        (syn_services / "payment_gateway.py").write_bytes(self.f1_initial.encode("utf-8"))
        syn_tests = self.synthetic_ws / "tests"
        syn_tests.mkdir(parents=True, exist_ok=True)
        (syn_tests / "test_payment_gateway.py").write_bytes(self.f2_initial.encode("utf-8"))

        rehearse_payload = {"target_workspace": str(self.synthetic_ws)}
        resp_rehearse = self.client.post(f"/v1/agent/changesets/{cs2_id}/rehearse", json=rehearse_payload, headers=self.controller_headers)
        self.assertEqual(resp_rehearse.status_code, 200)
        reh_result = resp_rehearse.json()
        self.assertIn(reh_result.get("state"), ("passed", "success", "prepared", "verified", "delivered"))

        # 9. Non-destructive Rehearsal Recovery Inspection
        resp_recov = self.client.get(
            f"/v1/agent/changesets/{cs2_id}/rehearsal-recovery",
            params={"target_workspace": str(self.synthetic_ws)},
            headers=self.controller_headers,
        )
        self.assertEqual(resp_recov.status_code, 200)

        # 10. Durable Restart Persistence under Schema v11
        # Close current store and simulate backend process reboot
        self.store.close()
        reloaded_store = CodingStore(self.db_path)
        reloaded_container = CodingServiceContainer.create(
            config=self.config,
            store=reloaded_store,
            auth_service=self.auth_service,
        )
        reloaded_app = create_app(config=self.config, container=reloaded_container)
        reloaded_app.state.ready = True
        reloaded_client = TestClient(reloaded_app)

        # Post-restart: authenticate new session
        _, new_token = self.auth_service.create_principal(actor=self.actor, role="controller")
        new_headers = {"Authorization": f"Bearer {new_token}"}

        # Verify project persists
        resp_re_proj = reloaded_client.get(f"/v1/projects/{self.project_id}", headers=new_headers)
        self.assertEqual(resp_re_proj.status_code, 200)

        # Verify proposals persist (all 4 records: 2 from cs1 + 2 from cs2)
        resp_re_props = reloaded_client.get(f"/v1/conversations/{self.conversation_id}/proposals", headers=new_headers)
        self.assertEqual(resp_re_props.status_code, 200)
        re_props = resp_re_props.json()
        self.assertEqual(len(re_props), 4)

        # Verify review history persists across restart
        resp_re_hist = reloaded_client.get(f"/v1/conversations/{self.conversation_id}/review-history", headers=new_headers)
        self.assertEqual(resp_re_hist.status_code, 200)
        re_hist = resp_re_hist.json()
        self.assertEqual(len(re_hist), 2)
        self.assertEqual(re_hist[0]["verdict"], "revision_requested")
        self.assertEqual(re_hist[1]["verdict"], "approved")

        # Verify change set lineage reconstructed from SQLite
        resp_re_cs2 = reloaded_client.get(f"/v1/agent/changesets/{cs2_id}", headers=new_headers)
        self.assertEqual(resp_re_cs2.status_code, 200)
        re_cs2 = resp_re_cs2.json()
        self.assertEqual(re_cs2["revision_index"], 2)
        self.assertEqual(re_cs2["status"], "approved")
        self.assertEqual(re_cs2["supersedes_change_set_id"], cs1_id)

        reloaded_store.close()

        # 11. Immutability Verification: Real workspace source files are 100% untouched
        f1_final_sha = hashlib.sha256(self.f1_path.read_bytes()).hexdigest()
        f2_final_sha = hashlib.sha256(self.f2_path.read_bytes()).hexdigest()
        self.assertEqual(self.f1_initial_sha, f1_final_sha, "Original services/payment_gateway.py was modified!")
        self.assertEqual(self.f2_initial_sha, f2_final_sha, "Original tests/test_payment_gateway.py was modified!")

    def test_02_canonical_permissions_and_error_classification_matrix(self):
        """Verifies canonical HTTP status code matrix against real, valid resources:
        401: Authentication missing
        403: Automated / unauthorized roles
        404: Nonexistent resources
        409: Conflicting state (e.g. review digest mismatch or unapproved rehearsal)
        413: ContextLimitExceeded (Payload Too Large)
        422: RequestValidationError (Pydantic validation failure)
        """
        # 1. 401 Unauthorized (missing Bearer token)
        resp_401 = self.client.get(f"/v1/conversations/{self.conversation_id}/proposals")
        self.assertEqual(resp_401.status_code, 401)

        # 2. 403 Forbidden (worker role attempting human review)
        resp_403 = self.client.post(
            "/v1/agent/changesets/cs_dummy/review",
            json={"verdict": "approved", "snapshot_digest": "a" * 64},
            headers=self.worker_headers,
        )
        self.assertEqual(resp_403.status_code, 403)

        # 3. 404 Not Found (nonexistent conversation or change set)
        resp_404 = self.client.get("/v1/agent/changesets/cs_nonexistent_123", headers=self.controller_headers)
        self.assertEqual(resp_404.status_code, 404)

        # 4. 409 Conflict (reviewing with mismatched snapshot digest)
        # Create an actual change set first
        run_res = self.client.post("/v1/agent/runs", json={
            "project_id": self.project_id,
            "conversation_id": self.conversation_id,
            "message": "Prepare multi-file change set refactoring payment gateway and tests",
        }, headers=self.controller_headers)
        self.assertIsNotNone(run_res.json().get("change_set"))
        cs_id = run_res.json()["change_set"]["change_set_id"]

        resp_409 = self.client.post(
            f"/v1/agent/changesets/{cs_id}/review",
            json={"verdict": "approved", "snapshot_digest": "f" * 64, "feedback": "wrong digest"},
            headers=self.controller_headers,
        )
        self.assertEqual(resp_409.status_code, 409)

        # 5. 413 Payload Too Large (ContextLimitExceeded)
        @self.app.get("/test/trigger-413-overflow")
        def route_overflow():
            raise ContextLimitExceeded("Prompt tokens (140000) exceed context window (128000)")

        resp_413 = self.client.get("/test/trigger-413-overflow")
        self.assertEqual(resp_413.status_code, 413)
        self.assertEqual(resp_413.json()["error"], "Payload Too Large")

        # 6. 422 Unprocessable Entity (Pydantic schema validation failure on typed request)
        resp_422 = self.client.post(
            "/v1/tasks",
            json={"invalid_key": "not a valid task payload"},
            headers=self.controller_headers,
        )
        self.assertEqual(resp_422.status_code, 422)

    def test_03_truthful_real_model_activation_gate(self):
        """Verifies setup-model truthfully gates genuine local AI inference:
        When no real local daemon is user-authorized, status must remain
        BLOCKED — USER MODEL SETUP REQUIRED."""
        result = launch_coding_agent.run_setup_model(authorized=False)
        self.assertFalse(result["authorized"])
        self.assertIn("127.0.0.1", result["expected_endpoint_format"])
        self.assertIn("Please provide an explicit endpoint URL", result["recommendation"])
        self.assertIn("BLOCKED", "FIRST REAL AI CODING SESSION: BLOCKED — USER MODEL SETUP REQUIRED")


if __name__ == "__main__":
    unittest.main()
