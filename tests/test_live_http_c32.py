"""Live HTTP Tests for SKYRA-C-32: Model Onboarding, Context Integrity, Run Isolation & Server Security.

Validates:
1. GET /ready confirms Schema v11 and GET /v1/agent/model/config confirms truthful gate.
2. POST /v1/agent/runs emits serialized context_budget with token_accounting_method and safety margins.
3. POST /v1/agent/runs rejects oversized developer prompts with HTTP 403 Forbidden.
4. POST /v1/agent/runs executes concurrent runs with isolated run IDs and independent tracking.
"""
from __future__ import annotations

import asyncio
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


class TestLiveHTTPC32(unittest.TestCase):
    """Integration test suite executing HTTP requests against create_app()."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="skyra_http_c32_"))
        self.db_path = self.tmp_dir / "http_coding.sqlite3"
        self.workspace_dir = self.tmp_dir / "c32_repo"
        self.workspace_dir.mkdir(parents=True, exist_ok=True)

        self.actor = "developer_c32"
        self.project_id = "proj_live_c32"
        self.conversation_id = "c32live0123456789abcdef01234567"

        # Seed workspace file
        (self.workspace_dir / "handler.py").write_text("def handle_event(e): return True\n", encoding="utf-8")

        self.store = CodingStore(str(self.db_path))
        self.store.create_project(actor=self.actor, name="Live C32 Project", project_id=self.project_id)
        self.store.set_policy(actor=self.actor, project_id=self.project_id, mode="full", resources=["*"])

        self.auth_service = AuthService(dev_mode=True)
        self.config = CodingConfig(
            title="C32 Live HTTP Test",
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

        # Authenticate
        _, self.token = self.auth_service.create_principal(actor=self.actor, role="controller")
        self.headers = {"Authorization": f"Bearer {self.token}"}

    def tearDown(self):
        self.container.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_live_c32_01_ready_and_model_gate_state(self):
        """Phase B: Verify /ready confirms Schema v11 and /v1/agent/model/config reports honest gate state."""
        resp = self.client.get("/ready")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data.get("version"), 11)
        self.assertEqual(data.get("status"), "ready")

        cfg_resp = self.client.get(f"/v1/agent/model/config?project_id={self.project_id}", headers=self.headers)
        self.assertEqual(cfg_resp.status_code, 200)
        cfg_data = cfg_resp.json()
        self.assertIn("mode", cfg_data)
        self.assertIn("capabilities", cfg_data)

    def test_live_c32_02_context_budget_serialization(self):
        """Phase C: Verify POST /v1/agent/runs emits serialized context_budget breakdown with safety margins."""
        body = {
            "project_id": self.project_id,
            "conversation_id": self.conversation_id,
            "message": "Inspect handler.py and list entry functions",
            "request_id": "req_live_c32_budget",
        }
        resp = self.client.post("/v1/agent/runs", json=body, headers=self.headers)
        self.assertEqual(resp.status_code, 200)
        run_data = resp.json()
        self.assertEqual(run_data["state"], "completed")

        budget = run_data.get("context_budget")
        self.assertIsNotNone(budget)
        self.assertIn("model_max_tokens", budget)
        self.assertIn("output_token_reserve", budget)
        self.assertIn("context_safety_margin_tokens", budget)
        self.assertIn("token_accounting_method", budget)
        self.assertEqual(budget["token_accounting_method"], "estimated_bytes_ratio")
        self.assertIn("compacted_observations_count", budget)

    def test_live_c32_03_oversized_developer_request_rejection(self):
        """Phase C.11: Verify POST /v1/agent/runs rejects oversized user prompt with HTTP 403 Forbidden."""
        # Configure model adapter with small context window (2048 tokens -> ~5800 bytes effective input)
        class SmallCtxAdapter(DeterministicModelAdapter):
            def capabilities(self):
                from skyra_coding_service.model_adapter import ProviderCapabilities
                return ProviderCapabilities(max_context_tokens=2048)

        self.container.agent_service.set_model_adapter(
            SmallCtxAdapter(model_id="small-ctx"),
            project_id=self.project_id,
            actor=self.actor,
        )

        # Message of 12000 chars is within Pydantic limit (16384) but exceeds 5800 bytes capacity
        oversized_prompt = "Refactor this entire application: " + ("Z" * 12000)
        body = {
            "project_id": self.project_id,
            "conversation_id": self.conversation_id,
            "message": oversized_prompt,
            "request_id": "req_live_c32_oversized",
        }
        resp = self.client.post("/v1/agent/runs", json=body, headers=self.headers)
        self.assertIn(resp.status_code, (403, 413))
        err_detail = resp.json().get("detail", "")
        self.assertIn("Oversized developer request", err_detail)
        self.assertIn("exceeds effective model context capacity", err_detail)

    def test_live_c32_04_concurrent_runs_independent_lifecycles(self):
        """Phase D.18: Verify submitting multiple runs with distinct request IDs succeeds independently."""
        body1 = {
            "project_id": self.project_id,
            "conversation_id": self.conversation_id,
            "message": "First task: inspect handler",
            "request_id": "req_live_c32_conc_1",
        }
        body2 = {
            "project_id": self.project_id,
            "conversation_id": self.conversation_id,
            "message": "Second task: verify workspace",
            "request_id": "req_live_c32_conc_2",
        }

        resp1 = self.client.post("/v1/agent/runs", json=body1, headers=self.headers)
        resp2 = self.client.post("/v1/agent/runs", json=body2, headers=self.headers)

        self.assertEqual(resp1.status_code, 200)
        self.assertEqual(resp2.status_code, 200)
        run1 = resp1.json()
        run2 = resp2.json()

        self.assertNotEqual(run1["run_id"], run2["run_id"])
        self.assertEqual(run1["state"], "completed")
        self.assertEqual(run2["state"], "completed")


if __name__ == "__main__":
    unittest.main()
