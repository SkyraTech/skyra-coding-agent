"""Live HTTP Integration Tests for SKYRA-C-35: Runtime Consolidation, Authority Reconciliation and Persistence Audit.

Validates:
1. GET /ready confirms Schema v11 and GET /v1/agent/model/config returns truthful model configuration without credentials on disk.
2. Model config updates configure in-memory adapter and reject remote/external IP hosts with HTTP 403 CodingDenied.
3. Proposal review endpoints under /v1/conversations/{chat}/changes/{proposal} strictly require controller role.
4. Approvals endpoints require human decision authority and reject automated principals.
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


class TestLiveHTTPC35(unittest.TestCase):
    """Integration test suite executing live HTTP requests against create_app() under C-35."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="skyra_http_c35_"))
        self.db_path = self.tmp_dir / "http_coding_c35.sqlite3"
        self.workspace_dir = self.tmp_dir / "c35_repo"
        self.workspace_dir.mkdir(parents=True, exist_ok=True)

        self.actor = "developer_c35"
        self.project_id = "proj_live_c35"
        self.conversation_id = "c35live0123456789abcdef01234567"

        # Seed workspace file
        (self.workspace_dir / "processor.py").write_text(
            "class Processor:\n"
            "    def process(self, data):\n"
            "        return data.strip()\n",
            encoding="utf-8",
        )

        self.store = CodingStore(str(self.db_path))
        self.store.create_project(actor=self.actor, name="Live C35 Project", project_id=self.project_id)
        self.store.set_policy(actor=self.actor, project_id=self.project_id, mode="full", resources=["*"])
        self.store.create_conversation(self.actor, self.project_id, self.conversation_id)

        self.auth_service = AuthService(dev_mode=True)
        self.config = CodingConfig(
            title="C35 Live HTTP Test",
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

    def tearDown(self):
        self.store.close()
        shutil.rmtree(str(self.tmp_dir), ignore_errors=True)

    def test_01_ready_and_model_config_invariants(self):
        """Verifies /ready endpoint reports status and /v1/agent/model/config reports truthful status."""
        resp = self.client.get("/ready")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data.get("status"), "ready")
        self.assertEqual(data.get("version"), SCHEMA_VERSION)
        self.assertEqual(data.get("database"), "connected")

        # Verify model config
        resp_model = self.client.get("/v1/agent/model/config", headers=self.headers)
        self.assertEqual(resp_model.status_code, 200)
        model_data = resp_model.json()
        self.assertIn("mode", model_data)
        self.assertIn("model_state", model_data)
        self.assertIn("capabilities", model_data)
        self.assertTrue(model_data["capabilities"]["supports_tools"])

    def test_02_model_config_endpoint_rejects_external_hosts(self):
        """Verifies /v1/agent/model/config strictly rejects external or non-loopback endpoints."""
        external_payload = {
            "mode": "local_openai",
            "endpoint_url": "http://192.168.1.100:11434/v1/chat/completions",
            "model_id": "qwen2.5-coder",
            "user_authorized": True,
            "project_id": self.project_id,
        }
        resp = self.client.post("/v1/agent/model/config", json=external_payload, headers=self.headers)
        self.assertEqual(resp.status_code, 403)

        # Verify loopback succeeds
        valid_loopback = {
            "mode": "local_openai",
            "endpoint_url": "http://127.0.0.1:11434/v1/chat/completions",
            "model_id": "qwen2.5-coder:7b",
            "user_authorized": True,
            "project_id": self.project_id,
        }
        resp_ok = self.client.post("/v1/agent/model/config", json=valid_loopback, headers=self.headers)
        self.assertEqual(resp_ok.status_code, 200)
        data = resp_ok.json()
        self.assertEqual(data["model_id"], "qwen2.5-coder:7b")
        self.assertTrue(data["is_authorized"])

    def test_03_proposal_endpoint_requires_controller_role(self):
        """Verifies proposal control and review routes strictly require controller principal."""
        # Authenticate a worker principal
        _, worker_token = self.auth_service.create_principal(actor="worker_daemon", role="worker")
        worker_headers = {"Authorization": f"Bearer {worker_token}"}

        # Attempt to access proposal reviews as worker -> 403 Forbidden
        resp = self.client.get(
            f"/v1/conversations/{self.conversation_id}/changes/prop_test_01",
            headers=worker_headers,
        )
        self.assertEqual(resp.status_code, 403)

    def test_04_approvals_endpoint_requires_human_reviewer(self):
        """Verifies approvals decision endpoint strictly rejects automated roles."""
        _, model_token = self.auth_service.create_principal(actor="model_agent", role="model")
        model_headers = {"Authorization": f"Bearer {model_token}"}

        resp = self.client.get("/v1/approvals", headers=model_headers)
        self.assertEqual(resp.status_code, 403)


if __name__ == "__main__":
    unittest.main()
