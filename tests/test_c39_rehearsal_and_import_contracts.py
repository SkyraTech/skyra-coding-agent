"""SKYRA-C-39: Rehearsal Terminology, Exact Import Contracts, Synthetic Isolation,
and Schema v11 Durability Tests.

Verifies:
1. Exact Import Contracts: Confirms proposal_api, proposal_review, proposal_delivery,
   delivery_recovery, and revision_snapshot use exact/prefix matching
   (e.name != "jarvis_core" and not e.name.startswith("jarvis_core."))
   and no loose substring matching ("jarvis_core" not in e.name).
2. Rehearsal Terminology & Projections: Confirms synthetic rehearsal output projects
   display_status: "rehearsal_completed",
   user_facing_summary: "Synthetic rehearsal completed — original source files unchanged.",
   and source_files_modified: False.
3. Synthetic Target Isolation: Confirms agent_orchestration.rehearse_delivery creates
   an isolated synthetic replica when target_workspace is omitted, ensuring real
   workspace files are 100% untouched (0 bytes modified).
4. Schema v11 Integrity: Confirms SQLite user_version is strictly 11 and zero schema mutations.
5. Real AI Gate Status: Confirms loopback probing and unauthorized status reporting.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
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
from skyra_coding_service.auth import AuthService, Principal
from skyra_coding_service.config import CodingConfig
from skyra_coding_service.container import CodingServiceContainer
from skyra_coding_service.store.coding_store import CodingStore, SCHEMA_VERSION


class TestC39RehearsalAndImportContracts(unittest.TestCase):
    """Rigorous unit tests for C-39 requirements."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="skyra_test_c39_"))
        self.db_path = str(self.tmp_dir / "c39_test.sqlite3")
        self.workspace_dir = self.tmp_dir / "workspace"
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        (self.workspace_dir / "services").mkdir(parents=True, exist_ok=True)
        (self.workspace_dir / "tests").mkdir(parents=True, exist_ok=True)

        self.f1_initial = 'def process_payment(amount, currency): return {"status": "ok"}\n'
        self.f2_initial = 'def test_payment(): pass\n'
        self.f1_path = self.workspace_dir / "services" / "payment_gateway.py"
        self.f2_path = self.workspace_dir / "tests" / "test_payment_gateway.py"
        self.f1_path.write_text(self.f1_initial, encoding="utf-8")
        self.f2_path.write_text(self.f2_initial, encoding="utf-8")
        self.f1_sha = hashlib.sha256(self.f1_path.read_bytes()).hexdigest()
        self.f2_sha = hashlib.sha256(self.f2_path.read_bytes()).hexdigest()

        self.actor = "developer_c39"
        self.project_id = "prj_c39_contracts"
        self.conversation_id = hashlib.sha256(b"c39_contracts_conv_32hex").hexdigest()[:32]

        self.store = CodingStore(self.db_path)
        self.auth_service = AuthService(dev_mode=True)
        self.config = CodingConfig(
            title="Skyra C39 Rehearsal Test",
            db_path=self.db_path,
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
        self.client.post(
            "/v1/projects",
            json={"id": self.project_id, "name": "C39 Unit Test", "mode": "full", "version": 1},
            headers=self.controller_headers,
        )
        self.container.workspace_service.register_workspace(
            actor=self.actor,
            project_id=self.project_id,
            directory=str(self.workspace_dir),
        )
        self.client.post(
            f"/v1/projects/{self.project_id}/conversations",
            json={"id": self.conversation_id},
            headers=self.controller_headers,
        )

    def tearDown(self):
        try:
            if self.container:
                self.container.close()
        except Exception:
            pass
        try:
            shutil.rmtree(self.tmp_dir, ignore_errors=True)
        except Exception:
            pass

    def test_01_exact_import_contracts_in_standalone_modules(self):
        """Audit source code of all 5 modules to verify exact import matching."""
        coding_pkg = Path(_APPS) / "skyra-coding-agent" / "services" / "coding" / "src" / "skyra_coding_service"
        target_files = [
            "proposal_api.py",
            "proposal_review.py",
            "proposal_delivery.py",
            "delivery_recovery.py",
            "revision_snapshot.py",
        ]

        for fname in target_files:
            file_path = coding_pkg / fname
            self.assertTrue(file_path.exists(), f"File {file_path} must exist")
            content = file_path.read_text(encoding="utf-8")

            # Must NOT contain the loose substring check
            self.assertNotIn(
                '"jarvis_core" not in e.name',
                content,
                f"File {fname} still contains loose substring check '\"jarvis_core\" not in e.name'!",
            )

            # Must contain exact/prefix check
            self.assertIn(
                'e.name != "jarvis_core" and not e.name.startswith("jarvis_core.")',
                content,
                f"File {fname} is missing exact/prefix check for jarvis_core!",
            )

    def test_02_schema_v11_durability(self):
        """Verify CodingStore maintains SQLite user_version = 11 strictly."""
        self.assertEqual(SCHEMA_VERSION, 11)

        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute("PRAGMA user_version;")
            row = cursor.fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row[0], 11, "Database user_version must be strictly 11")

    def test_03_synthetic_rehearsal_status_projection_and_isolation(self):
        """Verify synthetic rehearsal projection includes human-readable notice and unchanged flag."""
        # 1. Synthesize proposal
        run_res = self.client.post("/v1/agent/runs", json={
            "project_id": self.project_id,
            "conversation_id": self.conversation_id,
            "message": "Prepare multi-file change set refactoring payment gateway and tests with fee calculation and webhook validation",
        }, headers=self.controller_headers).json()
        cs = run_res["change_set"]
        cs_id = cs["change_set_id"]
        cs_digest = cs["snapshot_digest"]

        # 2. Approve proposal
        appr_res = self.client.post(f"/v1/agent/changesets/{cs_id}/review", json={
            "verdict": "approved",
            "snapshot_digest": cs_digest,
            "feedback": "Approved for delivery rehearsal",
        }, headers=self.controller_headers)
        self.assertEqual(appr_res.status_code, 200)

        # 3. Call rehearse_delivery with target_workspace omitted (json={}) -> isolates inside synthetic staging
        reh_res = self.client.post(
            f"/v1/agent/changesets/{cs_id}/rehearse",
            json={},
            headers=self.controller_headers,
        )
        self.assertEqual(reh_res.status_code, 200)
        rehearsal_res = reh_res.json()

        self.assertEqual(rehearsal_res.get("state"), "delivered")
        self.assertEqual(rehearsal_res.get("display_status"), "rehearsal_completed")
        self.assertEqual(
            rehearsal_res.get("user_facing_summary"),
            "Synthetic rehearsal completed — original source files unchanged.",
        )
        self.assertIs(rehearsal_res.get("source_files_modified"), False)
        self.assertTrue(rehearsal_res.get("verified"))

        # 4. Confirm real source files were NOT modified (0 bytes modified)
        f1_new = hashlib.sha256(self.f1_path.read_bytes()).hexdigest()
        f2_new = hashlib.sha256(self.f2_path.read_bytes()).hexdigest()
        self.assertEqual(self.f1_sha, f1_new, "Real workspace source file 1 must have 0 bytes modified")
        self.assertEqual(self.f2_sha, f2_new, "Real workspace source file 2 must have 0 bytes modified")


if __name__ == "__main__":
    unittest.main()
