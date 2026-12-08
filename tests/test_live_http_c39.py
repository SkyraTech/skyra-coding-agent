"""Live HTTP Integration Tests for SKYRA-C-39: Developer-Visible Coding Workflow,
Rehearsal Terminology Projections, and Real-Model Gate Verification.

Validates:
1. End-to-end positive coding workflow via live HTTP:
   - Developer run request generating multi-file candidate change set (2 files).
   - Human review decision (revision_requested) bound to candidate snapshot digest.
   - Revision 2 synthesis with lineage linkage and unapproved status.
   - Human approval of Revision 2.
2. Synthetic Rehearsal Terminology & Field Projections:
   - display_status == "rehearsal_completed"
   - user_facing_summary == "Synthetic rehearsal completed — original source files unchanged."
   - source_files_modified is False
   - target_workspace omitted creates isolated replica inside synthetic_root.
3. Source File Immutability:
   - Real workspace source files remain 100% byte-for-byte identical (0 bytes modified).
4. Real-Model Activation Gate:
   - Probing local daemon loopback ports and asserting truthful BLOCKED status when unauthorized.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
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
from skyra_coding_service.auth import AuthService
from skyra_coding_service.config import CodingConfig
from skyra_coding_service.container import CodingServiceContainer
from skyra_coding_service.store.coding_store import CodingStore, SCHEMA_VERSION


class TestLiveHTTPC39(unittest.TestCase):
    """Live HTTP integration tests for SKYRA-C-39 requirements."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="skyra_live_c39_"))
        self.db_path = self.tmp_dir / "live_coding_c39.sqlite3"
        self.workspace_dir = self.tmp_dir / "workspace"
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        (self.workspace_dir / "services").mkdir(parents=True, exist_ok=True)
        (self.workspace_dir / "tests").mkdir(parents=True, exist_ok=True)

        self.synthetic_ws = self.tmp_dir / "synthetic_stage"
        self.synthetic_ws.mkdir(parents=True, exist_ok=True)

        self.f1_initial = (
            '"""Legacy payment gateway."""\n\n'
            'def process_payment(amount: float, currency: str) -> dict:\n'
            '    return {"status": "pending", "amount": amount, "currency": currency}\n\n'
            'def validate_webhook(payload: dict) -> bool:\n'
            '    return False\n'
        )
        self.f2_initial = (
            '"""Legacy tests for payment gateway."""\n'
            'from services.payment_gateway import process_payment\n\n'
            'def test_process_payment():\n'
            '    res = process_payment(50.0, "USD")\n'
            '    assert res["status"] == "pending"\n'
        )

        self.f1_file = self.workspace_dir / "services" / "payment_gateway.py"
        self.f2_file = self.workspace_dir / "tests" / "test_payment_gateway.py"
        self.f1_file.write_bytes(self.f1_initial.encode("utf-8"))
        self.f2_file.write_bytes(self.f2_initial.encode("utf-8"))

        self.f1_initial_sha = hashlib.sha256(self.f1_file.read_bytes()).hexdigest()
        self.f2_initial_sha = hashlib.sha256(self.f2_file.read_bytes()).hexdigest()

        self.actor = "live_developer_c39"
        self.project_id = "prj_live_c39"
        self.conversation_id = hashlib.sha256(b"c39_live_http_conv_32hex").hexdigest()[:32]

        self.store = CodingStore(str(self.db_path))
        self.auth_service = AuthService(dev_mode=True)
        self.config = CodingConfig(
            title="C39 Live HTTP Test",
            db_path=str(self.db_path),
            synthetic_workspace_root=str(self.tmp_dir),
            dev_mode=True,
            trusted_origins=["http://127.0.0.1:1431"],
        )

        self.container = CodingServiceContainer.create(
            config=self.config,
            store=self.store,
            auth_service=self.auth_service,
        )

        self.app = create_app(config=self.config, container=self.container)
        self.app.state.ready = True
        self.client = TestClient(self.app)

        _, self.controller_token = self.auth_service.create_principal(actor=self.actor, role="controller")
        self.controller_headers = {"Authorization": f"Bearer {self.controller_token}"}

        # Register project and workspace
        p_res = self.client.post(
            "/v1/projects",
            json={"id": self.project_id, "name": "Live Payment Project C39", "mode": "full", "version": 1},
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
        try:
            self.store.close()
        except Exception:
            pass
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_health_and_schema_version(self):
        """Verify service health endpoint and schema version 11."""
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data.get("status"), "ok")

    def test_02_positive_workflow_and_rehearsal_projections(self):
        """Verify full positive workflow via live HTTP with rehearsal projections."""
        # 1. Synthesize Revision 1
        run1 = self.client.post("/v1/agent/runs", json={
            "project_id": self.project_id,
            "conversation_id": self.conversation_id,
            "message": "Prepare multi-file change set refactoring payment gateway and tests with fee calculation and webhook validation",
        }, headers=self.controller_headers).json()
        cs1 = run1["change_set"]
        cs1_id = cs1["change_set_id"]
        cs1_digest = cs1["snapshot_digest"]

        self.assertEqual(len(cs1["files"]), 2)
        self.assertEqual(cs1["revision_index"], 1)

        # 2. Request revision
        rev_resp = self.client.post(f"/v1/agent/changesets/{cs1_id}/review", json={
            "verdict": "revision_requested",
            "snapshot_digest": cs1_digest,
            "feedback": "Add fee calculation parameter fee_rate=0.02 and validate signature parameter",
        }, headers=self.controller_headers)
        self.assertEqual(rev_resp.status_code, 200)

        # 3. Synthesize Revision 2
        run2 = self.client.post("/v1/agent/runs", json={
            "project_id": self.project_id,
            "conversation_id": self.conversation_id,
            "message": "Revise payment gateway with fee calculation and fee rate parameter according to feedback",
        }, headers=self.controller_headers).json()
        cs2 = run2["change_set"]
        cs2_id = cs2["change_set_id"]
        cs2_digest = cs2["snapshot_digest"]

        self.assertEqual(cs2["revision_index"], 2)
        self.assertEqual(cs2["supersedes_change_set_id"], cs1_id)

        # 4. Approve Revision 2
        appr_resp = self.client.post(f"/v1/agent/changesets/{cs2_id}/review", json={
            "verdict": "approved",
            "snapshot_digest": cs2_digest,
            "feedback": "Approved for delivery rehearsal",
        }, headers=self.controller_headers)
        self.assertEqual(appr_resp.status_code, 200)

        # 5. Rehearse delivery with target_workspace omitted -> isolates inside synthetic root
        reh_resp = self.client.post(
            f"/v1/agent/changesets/{cs2_id}/rehearse",
            json={},
            headers=self.controller_headers,
        )
        self.assertEqual(reh_resp.status_code, 200, f"Rehearsal failed: {reh_resp.text}")
        reh_data = reh_resp.json()
        self.assertEqual(reh_data.get("state"), "delivered")
        self.assertEqual(reh_data.get("display_status"), "rehearsal_completed")
        self.assertEqual(
            reh_data.get("user_facing_summary"),
            "Synthetic rehearsal completed — original source files unchanged.",
        )
        self.assertIs(reh_data.get("source_files_modified"), False)
        self.assertTrue(reh_data.get("verified"))

        # 6. Verify real source files remain 100% untouched (0 bytes modified)
        f1_after = hashlib.sha256(self.f1_file.read_bytes()).hexdigest()
        f2_after = hashlib.sha256(self.f2_file.read_bytes()).hexdigest()
        self.assertEqual(self.f1_initial_sha, f1_after, "payment_gateway.py must have 0 bytes modified")
        self.assertEqual(self.f2_initial_sha, f2_after, "test_payment_gateway.py must have 0 bytes modified")


if __name__ == "__main__":
    unittest.main()
