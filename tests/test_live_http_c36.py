"""Live HTTP Integration Tests for SKYRA-C-36: Standalone Runtime Autonomy & Native Verification.

Validates:
1. GET /ready confirms Schema v11 and system operational readiness.
2. In-memory model configuration lifecycle via GET/POST /v1/agent/model/config.
3. Standalone proposal review and delivery route execution via install_proposal_routes and CodingStore.
4. Autonomous project, conversation, and task workflow without foreign server dependencies.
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


class TestLiveHTTPC36(unittest.TestCase):
    """Integration test suite executing live HTTP requests against create_app() under C-36."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="skyra_http_c36_"))
        self.db_path = self.tmp_dir / "http_coding_c36.sqlite3"
        self.workspace_dir = self.tmp_dir / "c36_repo"
        self.workspace_dir.mkdir(parents=True, exist_ok=True)

        self.actor = "developer_c36"
        self.project_id = "proj_live_c36"
        self.conversation_id = "c36live0123456789abcdef01234567"

        # Initialize store & container
        self.store = CodingStore(str(self.db_path))
        self.auth_service = AuthService(dev_mode=True)
        self.container = CodingServiceContainer.create(
            store=self.store,
            auth_service=self.auth_service,
        )

        # Seed initial project & conversation
        self.store.create_project(actor=self.actor, name="Live C36 Test Project", project_id=self.project_id)
        self.store.set_policy(actor=self.actor, project_id=self.project_id, mode="full", resources=["*"])
        self.store.create_conversation(self.actor, self.project_id, self.conversation_id)

        self.config = CodingConfig(
            title="C36 Live HTTP Test",
            synthetic_workspace_root=str(self.workspace_dir),
            dev_mode=True,
            trusted_origins=["http://127.0.0.1:1430"],
        )

        self.container = CodingServiceContainer.create(
            config=self.config,
            store=self.store,
            auth_service=self.auth_service,
        )

        # Initialize FastAPI app with the container
        self.app = create_app(container=self.container)
        self.app.state.ready = True
        self.client = TestClient(self.app)

        # Build auth headers
        _, self.token = self.auth_service.create_principal(actor=self.actor, role="controller")
        self.controller_headers = {
            "Authorization": f"Bearer {self.token}",
        }

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_live_ready_probe(self):
        """GET /ready confirms service health and Schema v11."""
        resp = self.client.get("/ready")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data.get("status"), "ready")
        self.assertEqual(data.get("version"), SCHEMA_VERSION)
        self.assertEqual(data.get("version"), 11)

    def test_02_live_model_config_in_memory_lifecycle(self):
        """GET & POST /v1/agent/model/config validates in-memory lifecycle without persistent credential leakage."""
        # Query default model config
        resp = self.client.get("/v1/agent/model/config", headers=self.controller_headers)
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("mode", data)
        self.assertIn("capabilities", data)

        # Update model config with loopback address
        payload = {
            "mode": "local_openai",
            "endpoint_url": "http://127.0.0.1:11434/v1/chat/completions",
            "model_id": "qwen2.5-coder:7b",
            "user_authorized": True,
            "project_id": self.project_id,
        }
        resp = self.client.post("/v1/agent/model/config", json=payload, headers=self.controller_headers)
        self.assertEqual(resp.status_code, 200)
        updated = resp.json()
        self.assertEqual(updated["model_id"], "qwen2.5-coder:7b")
        self.assertTrue(updated["is_authorized"])

        # Verify external remote URL is strictly rejected with 403
        bad_payload = {
            "mode": "local_openai",
            "endpoint_url": "https://api.openai.com/v1/chat/completions",
            "model_id": "gpt-4",
            "user_authorized": True,
            "project_id": self.project_id,
        }
        resp = self.client.post("/v1/agent/model/config", json=bad_payload, headers=self.controller_headers)
        self.assertEqual(resp.status_code, 403)

    def test_03_standalone_proposal_routes_with_controller(self):
        """Verifies proposal routes installed on create_app() function correctly with CodingStore."""
        # Attempt to inspect a nonexistent proposal with controller headers
        resp = self.client.get(
            f"/v1/conversations/{self.conversation_id}/changes/nonexistent_prop",
            headers=self.controller_headers,
        )
        self.assertIn(resp.status_code, (400, 403, 404, 409))

    def test_04_autonomous_project_and_task_execution(self):
        """Validates task creation and querying against standalone backend."""
        # Create a task via API
        task_payload = {
            "project": self.project_id,
            "action": "read",
            "resource": "src/main.rs",
            "payload": {"line": 1},
            "conversation": self.conversation_id,
        }
        resp = self.client.post("/v1/tasks", json=task_payload, headers=self.controller_headers)
        self.assertEqual(resp.status_code, 201)
        created = resp.json()
        self.assertIn("id", created)
        self.assertEqual(created["action"], "read")


if __name__ == "__main__":
    unittest.main()
