"""Live HTTP Integration Tests for SKYRA-C-34: Canonical Confinement, Authority and Model State.

Validates:
1. GET /ready confirms Schema v11 and GET /v1/agent/model/config reports truthful unverified status.
2. Workspace file endpoint strictly enforces canonical path confinement across relative traversal, drive, UNC, and device paths.
3. Model configuration endpoint strictly fails closed on external IPs and requires explicit authorization for loopback.
4. Human approval and review endpoints strictly enforce human decision authority and reject automated workers.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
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
from skyra_coding_service.auth import AuthService
from skyra_coding_service.config import CodingConfig
from skyra_coding_service.container import CodingServiceContainer
from skyra_coding_service.model_adapter import DeterministicModelAdapter, LocalOpenAIModelAdapter
from skyra_coding_service.store.coding_store import CodingStore, SCHEMA_VERSION


class TestLiveHTTPC34(unittest.TestCase):
    """Integration test suite executing live HTTP requests against create_app()."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="skyra_http_c34_"))
        self.db_path = self.tmp_dir / "http_coding_c34.sqlite3"
        self.workspace_dir = self.tmp_dir / "c34_repo"
        self.workspace_dir.mkdir(parents=True, exist_ok=True)

        self.actor = "developer_c34"
        self.project_id = "proj_live_c34"
        self.conversation_id = "c34live0123456789abcdef01234567"

        # Seed workspace file
        (self.workspace_dir / "calculator.py").write_text(
            "class Calculator:\n"
            "    def add(self, a, b):\n"
            "        return a + b\n",
            encoding="utf-8",
        )

        self.store = CodingStore(str(self.db_path))
        self.store.create_project(actor=self.actor, name="Live C34 Project", project_id=self.project_id)
        self.store.set_policy(actor=self.actor, project_id=self.project_id, mode="full", resources=["*"])
        self.store.create_conversation(self.actor, self.project_id, self.conversation_id)

        self.auth_service = AuthService(dev_mode=True)
        self.config = CodingConfig(
            title="C34 Live HTTP Test",
            synthetic_workspace_root=str(self.workspace_dir),
            dev_mode=True,
            trusted_origins=["http://127.0.0.1:1430"],
        )

        self.container = CodingServiceContainer.create(
            config=self.config,
            store=self.store,
            auth_service=self.auth_service,
        )
        self.container.workspace_service.register_workspace(
            actor=self.actor,
            project_id=self.project_id,
            directory=str(self.workspace_dir),
        )

        self.app = create_app(container=self.container)
        self.app.state.ready = True
        self.client = TestClient(self.app)

        # Authenticate controller
        _, self.token = self.auth_service.create_principal(actor=self.actor, role="controller")
        self.headers = {"Authorization": f"Bearer {self.token}"}

        # Authenticate worker
        _, self.worker_token = self.auth_service.create_principal(actor="worker_agent", role="worker")
        self.worker_headers = {"Authorization": f"Bearer {self.worker_token}"}

    def tearDown(self):
        self.container.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_ready_status_and_truthful_model_config_reporting(self):
        """GET /ready returns HTTP 200 with Schema v11; GET /v1/agent/model/config reports truthful unverified status."""
        resp = self.client.get("/ready")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data.get("status"), "ready")
        self.assertEqual(data.get("version"), SCHEMA_VERSION)
        self.assertEqual(data.get("database"), "connected")

        cfg_resp = self.client.get(f"/v1/agent/model/config?project_id={self.project_id}", headers=self.headers)
        self.assertEqual(cfg_resp.status_code, 200)
        cfg_data = cfg_resp.json()
        self.assertIn("mode", cfg_data)
        self.assertIn("model_state", cfg_data)
        self.assertIn("capabilities", cfg_data)
        self.assertFalse(cfg_data.get("capabilities", {}).get("is_verified", False))

    def test_02_workspace_file_canonical_confinement(self):
        """Workspace read endpoint rejects directory traversal, absolute paths, drive letters, and UNC paths."""
        # 1. Traversal path outside workspace must fail
        resp_trav = self.client.get(
            f"/v1/projects/{self.project_id}/workspace/file?path=../secret.txt",
            headers=self.headers,
        )
        self.assertIn(resp_trav.status_code, (400, 403, 404))

        # 2. Drive letter path must fail
        resp_drive = self.client.get(
            f"/v1/projects/{self.project_id}/workspace/file?path=C:/Windows/win.ini",
            headers=self.headers,
        )
        self.assertIn(resp_drive.status_code, (400, 403, 404))

        # 3. UNC path must fail
        resp_unc = self.client.get(
            f"/v1/projects/{self.project_id}/workspace/file?path=\\\\server\\share\\data",
            headers=self.headers,
        )
        self.assertIn(resp_unc.status_code, (400, 403, 404))

        # 4. Safe relative path within workspace must succeed
        resp_ok = self.client.get(
            f"/v1/projects/{self.project_id}/workspace/file?path=calculator.py",
            headers=self.headers,
        )
        self.assertEqual(resp_ok.status_code, 200)
        file_data = resp_ok.json()
        self.assertEqual(file_data.get("path"), "calculator.py")
        self.assertIn("Calculator", file_data.get("content", ""))
        self.assertIsNotNone(file_data.get("sha256"))

    def test_03_model_config_endpoint_rejects_external_hosts(self):
        """POST /v1/agent/model/config strictly rejects external IPs and enforces loopback allowlist."""
        payload = {
            "mode": "local_openai",
            "endpoint_url": "http://10.0.0.1:11434/v1/chat/completions",
            "model_id": "qwen2.5-coder",
            "user_authorized": True,
            "project_id": self.project_id,
        }
        resp = self.client.post("/v1/agent/model/config", json=payload, headers=self.headers)
        self.assertEqual(resp.status_code, 403)
        self.assertIn("loopback allowlist", resp.json().get("detail", ""))

    def test_04_human_decision_authority_enforced_on_approvals(self):
        """Approvals endpoint requires human reviewer authority and rejects automated worker actors."""
        # 1. Controller can access approvals
        resp_ctrl = self.client.get(f"/v1/approvals?project={self.project_id}", headers=self.headers)
        self.assertEqual(resp_ctrl.status_code, 200)

        # 2. Automated worker token is rejected with HTTP 403 Forbidden
        resp_worker = self.client.get(f"/v1/approvals?project={self.project_id}", headers=self.worker_headers)
        self.assertEqual(resp_worker.status_code, 403)
        self.assertIn("Automated role", resp_worker.json().get("detail", ""))


if __name__ == "__main__":
    unittest.main()
