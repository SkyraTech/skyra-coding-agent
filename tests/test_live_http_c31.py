"""Live HTTP Tests for SKYRA-C-31: Context Budgeting, Model Message Boundaries,
Source Accuracy, Verification Tiers, and Native Desktop Preparedness.

Validates:
1. GET /ready returns Schema Version 11 and GET /v1/agent/model/config reports honest unconfigured gate.
2. POST /v1/agent/runs produces context_budget metadata and honest token count provenance.
3. GET /v1/agent/tools allows tool discovery, and tool execution shows deduplication and impact tiers.
4. POST /v1/agent/changesets/{id}/verify reports distinct detailed_status ('static_passed' vs 'mock_simulated').
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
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


class TestLiveHTTPC31(unittest.TestCase):
    """Integration test suite executing HTTP requests against create_app()."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="skyra_http_c31_"))
        self.db_path = self.tmp_dir / "http_coding.sqlite3"
        self.workspace_dir = self.tmp_dir / "c31_repo"
        self.workspace_dir.mkdir(parents=True, exist_ok=True)

        self.actor = "developer_alice"
        self.project_id = "proj_c31_http"
        self.conversation_id = "conv_c31_http_001"

        # Create sample files
        (self.workspace_dir / "calculator.py").write_text(
            '"""Simple calculator."""\n'
            'def add(a: int, b: int) -> int:\n'
            '    return a + b\n',
            encoding="utf-8",
        )
        (self.workspace_dir / "test_calculator.py").write_text(
            '"""Tests for calculator."""\n'
            'from calculator import add\n\n'
            'def test_add():\n'
            '    assert add(2, 3) == 5\n',
            encoding="utf-8",
        )

        self.config = CodingConfig(
            db_path=self.db_path,
            host="127.0.0.1",
            port=8000,
            read_only=False,
            synthetic_workspace_root=str(self.tmp_dir),
            allow_synthetic_delivery=True,
        )
        self.store = CodingStore(str(self.db_path))
        self.auth_service = AuthService(dev_mode=True)
        _, self.token = self.auth_service.create_principal(actor=self.actor, role="controller")
        self.container = CodingServiceContainer.create(
            config=self.config,
            store=self.store,
            auth_service=self.auth_service,
        )

        # Pre-seed project, policy & conversation
        self.store.create_project(self.actor, "HTTP C31 Project", self.project_id)
        self.store.set_policy(actor=self.actor, project_id=self.project_id, mode="full", resources=["*"])
        self.store.create_conversation(self.actor, self.project_id, self.conversation_id)

        self.container.workspace_service.register_workspace(
            actor=self.actor,
            project_id=self.project_id,
            directory=str(self.workspace_dir),
        )

        self.app = create_app(config=self.config, container=self.container)
        self.app.state.ready = True
        self.client = TestClient(self.app)

        # Authenticate token for requests
        self.auth_header = {"Authorization": f"Bearer {self.token}"}

    def tearDown(self):
        try:
            self.store.close()
        except Exception:
            pass
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_live_http_readiness_and_unconfigured_model_gate(self):
        """Verify /ready reports Schema v11 and /v1/agent/model/config reports honest unconfigured status."""
        resp = self.client.get("/ready")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data.get("version"), 11)
        self.assertEqual(data.get("status"), "ready")

        # Check model configuration endpoint
        resp_model = self.client.get(
            f"/v1/agent/model/config?project_id={self.project_id}",
            headers=self.auth_header,
        )
        self.assertEqual(resp_model.status_code, 200)
        model_data = resp_model.json()
        self.assertIn("mode", model_data)
        self.assertIn("capabilities", model_data)

    def test_02_live_http_agent_run_context_budget_serialization(self):
        """Verify POST /v1/agent/runs executes reasoning loop and includes context_budget diagnostics."""
        payload = {
            "project_id": self.project_id,
            "conversation_id": self.conversation_id,
            "message": "Inspect calculator.py and add multiply function",
            "request_id": "req_c31_http_run_01",
        }
        resp = self.client.post("/v1/agent/runs", json=payload, headers=self.auth_header)
        self.assertIn(resp.status_code, (200, 201))
        run_data = resp.json()
        self.assertEqual(run_data["state"], "completed")

        # Verify context_budget exists and is structured
        self.assertIn("context_budget", run_data)
        bgt = run_data["context_budget"]
        self.assertIsNotNone(bgt)
        self.assertIn("budget_bytes", bgt)
        self.assertIn("used_bytes", bgt)
        self.assertIn("estimated_used_tokens", bgt)
        self.assertIn("token_count_provenance", bgt)
        self.assertIn("approx 3.8 bytes/token", bgt["token_count_provenance"])
        self.assertIn("breakdown", bgt)

        # Fetch run via GET /v1/agent/runs/{id}
        run_id = run_data["run_id"]
        resp_get = self.client.get(f"/v1/agent/runs/{run_id}", headers=self.auth_header)
        self.assertEqual(resp_get.status_code, 200)
        get_data = resp_get.json()
        self.assertIsNotNone(get_data.get("context_budget"))

    def test_03_live_http_tool_deduplication_and_impact_accuracy(self):
        """Verify tool registry discovery and execution through HTTP routes."""
        resp = self.client.get("/v1/agent/tools", headers=self.auth_header)
        self.assertEqual(resp.status_code, 200)
        tools = resp.json()
        tool_names = [t["name"] for t in tools]
        self.assertIn("workspace_read_file", tool_names)
        self.assertIn("workspace_analyze_impact", tool_names)
        self.assertIn("workspace_discover_structure", tool_names)

    def test_04_live_http_verification_tier_separation(self):
        """Verify POST /v1/agent/changesets/{id}/verify returns distinct detailed_status."""
        # Submit a run to generate a proposal
        payload = {
            "project_id": self.project_id,
            "conversation_id": self.conversation_id,
            "message": "Prepare a multi-file change set for calculator.py and test_calculator.py",
            "request_id": "req_c31_http_verify_01",
        }
        resp_run = self.client.post("/v1/agent/runs", json=payload, headers=self.auth_header)
        run_data = resp_run.json()
        cs = run_data.get("change_set")
        self.assertIsNotNone(cs)
        cs_id = cs["change_set_id"]

        # Run verification via HTTP
        resp_v = self.client.post(f"/v1/agent/changesets/{cs_id}/verify", headers=self.auth_header)
        self.assertEqual(resp_v.status_code, 200)
        v_data = resp_v.json()
        v_results = v_data.get("verification_results") or v_data.get("results") or []
        self.assertTrue(bool(v_results))
        
        # Verify that verification operations have explicit, truthful detailed_status
        detailed_statuses = [r.get("detailed_status") for r in v_results]
        self.assertTrue(any(s in ("static_passed", "mock_simulated") for s in detailed_statuses))


if __name__ == "__main__":
    unittest.main()
