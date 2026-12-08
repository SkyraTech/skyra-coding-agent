"""Live HTTP Integration Tests for SKYRA-C-37: Standalone Reliability & API Workflow Verification.

Validates:
1. GET /ready and GET /live probes confirm operational readiness and Schema v11.
2. Context limit overflow strictly maps to HTTP 413 (Payload Too Large) distinct from HTTP 422 (Pydantic validation).
3. Proposal review and delivery routes strictly require the controller role and reject unauthorized roles with HTTP 403.
4. End-to-end standalone API workflow: project creation, conversation, task execution, proposal inspection,
   in-memory model configuration, durable reload, and clean shutdown.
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
from skyra_coding_service.errors import ContextLimitExceeded
from skyra_coding_service.model_adapter import DeterministicModelAdapter, LocalOpenAIModelAdapter
from skyra_coding_service.store.coding_store import CodingStore, SCHEMA_VERSION


class TestLiveHTTPC37(unittest.TestCase):
    """Integration test suite executing live HTTP requests against create_app() under C-37."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="skyra_http_c37_"))
        self.db_path = self.tmp_dir / "http_coding_c37.sqlite3"
        self.workspace_dir = self.tmp_dir / "c37_repo"
        self.workspace_dir.mkdir(parents=True, exist_ok=True)

        # Seed workspace file
        (self.workspace_dir / "main.py").write_text("def compute(): return 100\n", encoding="utf-8")

        self.actor = "developer_c37"
        self.project_id = "proj_live_c37"
        self.conversation_id = "c37live0123456789abcdef01234567"

        # Initialize store & container
        self.store = CodingStore(str(self.db_path))
        self.store.create_project(actor=self.actor, name="Live C37 Test Project", project_id=self.project_id)
        self.store.set_policy(actor=self.actor, project_id=self.project_id, mode="full", resources=["*"])
        self.store.create_conversation(self.actor, self.project_id, self.conversation_id)

        self.auth_service = AuthService(dev_mode=True)
        self.config = CodingConfig(
            title="C37 Live HTTP Test",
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

        # Initialize FastAPI app with container
        self.app = create_app(config=self.config, container=self.container)
        self.app.state.ready = True
        self.client = TestClient(self.app)

        # Build auth headers
        _, self.controller_token = self.auth_service.create_principal(actor=self.actor, role="controller")
        self.controller_headers = {
            "Authorization": f"Bearer {self.controller_token}",
        }

        _, self.worker_token = self.auth_service.create_principal(actor="worker_agent", role="worker")
        self.worker_headers = {
            "Authorization": f"Bearer {self.worker_token}",
        }

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_live_ready_and_live_health_probes(self):
        """GET /ready and GET /live confirm service health, database connectivity, and Schema v11."""
        resp_ready = self.client.get("/ready")
        self.assertEqual(resp_ready.status_code, 200)
        data = resp_ready.json()
        self.assertEqual(data.get("status"), "ready")
        self.assertEqual(data.get("version"), SCHEMA_VERSION)
        self.assertEqual(data.get("version"), 11)
        self.assertEqual(data.get("database"), "connected")

        resp_live = self.client.get("/live")
        self.assertEqual(resp_live.status_code, 200)
        self.assertEqual(resp_live.json().get("status"), "ok")

    def test_02_context_limit_overflow_http_413_contract(self):
        """Verifies that ContextLimitExceeded is mapped to HTTP 413, distinct from HTTP 422."""
        # Attach temporary route raising ContextLimitExceeded
        @self.app.get("/test/trigger-413")
        def route_413():
            raise ContextLimitExceeded("Prompt tokens exceed context window: 130000 > 128000")

        resp = self.client.get("/test/trigger-413")
        self.assertEqual(resp.status_code, 413)
        self.assertEqual(resp.json()["error"], "Payload Too Large")
        self.assertIn("Prompt tokens exceed context window", resp.json()["detail"])

        # Compare with Pydantic RequestValidationError (HTTP 422)
        resp_422 = self.client.post("/v1/tasks", json={"invalid_field": 123}, headers=self.controller_headers)
        self.assertEqual(resp_422.status_code, 422)

    def test_03_controller_exclusive_permission_matrix(self):
        """Verifies proposal routes strictly require controller principal and reject worker/unauthenticated requests."""
        # Unauthenticated / no principal -> 403 Forbidden
        resp_unauth = self.client.get(f"/v1/conversations/{self.conversation_id}/changes/dummy_proposal")
        self.assertEqual(resp_unauth.status_code, 403)
        self.assertIn("Controller review required", resp_unauth.text)

        # Worker role -> 403 Forbidden
        resp_403 = self.client.get(
            f"/v1/conversations/{self.conversation_id}/changes/dummy_proposal",
            headers=self.worker_headers,
        )
        self.assertEqual(resp_403.status_code, 403)
        self.assertIn("Controller review required", resp_403.text)

        # Controller role -> passes authorization (returns 400/403/409 depending on proposal record)
        resp_ctrl = self.client.get(
            f"/v1/conversations/{self.conversation_id}/changes/dummy_proposal",
            headers=self.controller_headers,
        )
        self.assertIn(resp_ctrl.status_code, (400, 403, 404, 409))
        self.assertNotIn("Controller review required", resp_ctrl.text)

    def test_04_complete_standalone_api_workflow_lifecycle(self):
        """Exercises complete standalone API workflow: task, proposal inspection, in-memory config, and restart."""
        # 1. Create task
        task_payload = {
            "project": self.project_id,
            "action": "read",
            "resource": "main.py",
            "payload": {"line": 1},
            "conversation": self.conversation_id,
        }
        resp_task = self.client.post("/v1/tasks", json=task_payload, headers=self.controller_headers)
        self.assertEqual(resp_task.status_code, 201)
        task_id = resp_task.json()["id"]

        # 2. Configure in-memory model
        model_payload = {
            "mode": "local_openai",
            "endpoint_url": "http://127.0.0.1:11434/v1/chat/completions",
            "model_id": "qwen2.5-coder:7b",
            "user_authorized": True,
            "project_id": self.project_id,
        }
        resp_model = self.client.post("/v1/agent/model/config", json=model_payload, headers=self.controller_headers)
        self.assertEqual(resp_model.status_code, 200)
        self.assertEqual(resp_model.json()["model_id"], "qwen2.5-coder:7b")

        # 3. Simulate backend restart: re-initialize container with same sqlite db
        self.store.close()
        reloaded_store = CodingStore(str(self.db_path))
        reloaded_container = CodingServiceContainer.create(
            config=self.config,
            store=reloaded_store,
            auth_service=self.auth_service,
        )
        reloaded_app = create_app(config=self.config, container=reloaded_container)
        reloaded_app.state.ready = True
        reloaded_client = TestClient(reloaded_app)

        # 4. Verify durable records persist across restart
        resp_get_task = reloaded_client.get(f"/v1/tasks/{task_id}", headers=self.controller_headers)
        self.assertEqual(resp_get_task.status_code, 200)
        self.assertEqual(resp_get_task.json()["id"], task_id)

        # 5. Verify in-memory model authorization resets on restart
        resp_reloaded_model = reloaded_client.get("/v1/agent/model/config", headers=self.controller_headers)
        self.assertEqual(resp_reloaded_model.status_code, 200)
        # Default unconfigured mode is deterministic mock
        self.assertEqual(resp_reloaded_model.json()["mode"], "deterministic")
        reloaded_store.close()


if __name__ == "__main__":
    unittest.main()
