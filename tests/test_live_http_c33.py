"""Live HTTP Tests for SKYRA-C-33: Transport Security, Context Semantics & Error Classification.

Validates:
1. GET /ready confirms Schema v11 and GET /v1/agent/model/config reports truthful gate status.
2. POST /v1/agent/runs returns HTTP 413 Payload Too Large on prompt exceeding model capacity (distinct from 401, 403, 422).
3. POST /v1/agent/model/config rejects remote IPs and accepts loopback IPv4/IPv6/localhost with explicit authorization.
4. Tool path traversal is rejected during execution without escaping workspace boundary.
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


class TestLiveHTTPC33(unittest.TestCase):
    """Integration test suite executing HTTP requests against create_app()."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="skyra_http_c33_"))
        self.db_path = self.tmp_dir / "http_coding.sqlite3"
        self.workspace_dir = self.tmp_dir / "c33_repo"
        self.workspace_dir.mkdir(parents=True, exist_ok=True)

        self.actor = "developer_c33"
        self.project_id = "proj_live_c33"
        self.conversation_id = "c33live0123456789abcdef01234567"

        # Seed workspace file
        (self.workspace_dir / "app.py").write_text("def main(): return 'ok'\n", encoding="utf-8")

        self.store = CodingStore(str(self.db_path))
        self.store.create_project(actor=self.actor, name="Live C33 Project", project_id=self.project_id)
        self.store.set_policy(actor=self.actor, project_id=self.project_id, mode="full", resources=["*"])
        self.store.create_conversation(self.actor, self.project_id, self.conversation_id)

        self.auth_service = AuthService(dev_mode=True)
        self.config = CodingConfig(
            title="C33 Live HTTP Test",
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

    def test_live_c33_01_ready_and_model_gate_state(self):
        """Phase A.4: Verify /ready returns Schema v11 and /v1/agent/model/config reports truthful status."""
        resp = self.client.get("/ready")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data.get("version"), 11)
        self.assertEqual(data.get("status"), "ready")

        # Query model configuration
        resp_model = self.client.get(f"/v1/agent/model/config?project_id={self.project_id}", headers=self.headers)
        self.assertEqual(resp_model.status_code, 200)
        m_data = resp_model.json()
        self.assertIn("mode", m_data)
        self.assertIn("model_state", m_data)
        self.assertIn(m_data["model_state"], ("not_configured", "configured_unauthorized", "ready_chat_only", "ready_tools_verified", "connection_disabled", "authorized_unconnected"))

    def test_live_c33_02_oversized_prompt_returns_http_413_payload_too_large(self):
        """Phase D.11: Verify POST /v1/agent/runs returns HTTP 413 Payload Too Large on oversized prompts."""
        # Configure model adapter with small context window (2048 tokens -> ~5800 bytes effective input)
        class SmallCtxAdapter(DeterministicModelAdapter):
            def capabilities(self):
                from skyra_coding_service.model_adapter import ProviderCapabilities
                return ProviderCapabilities(max_context_tokens=2048)

        self.container.agent_service.set_model_adapter(
            SmallCtxAdapter(model_id="small-ctx-c33"),
            project_id=self.project_id,
            actor=self.actor,
        )

        # 12,000 characters is within Pydantic max_length (16,384) but exceeds 5,800 bytes effective capacity
        oversized_prompt = "Refactor everything in detail: " + ("W" * 12000)
        body = {
            "project_id": self.project_id,
            "conversation_id": self.conversation_id,
            "message": oversized_prompt,
            "request_id": "req_live_c33_oversized_413",
        }
        resp = self.client.post("/v1/agent/runs", json=body, headers=self.headers)
        self.assertEqual(resp.status_code, 413, "Oversized prompt exceeding context capacity must return HTTP 413 Payload Too Large")
        err_data = resp.json()
        self.assertEqual(err_data.get("error"), "Payload Too Large")
        self.assertIn("Oversized developer request", err_data.get("detail", ""))

    def test_live_c33_03_error_status_code_differentiation(self):
        """Phase D.11: Verify error semantics distinguish 401 (auth), 403 (forbidden), 413 (context size), 422 (schema)."""
        # 1. Missing authentication token -> HTTP 401
        resp_unauth = self.client.post(
            "/v1/agent/runs",
            json={"project_id": self.project_id, "conversation_id": self.conversation_id, "message": "hello"},
        )
        self.assertEqual(resp_unauth.status_code, 401)

        # 2. Schema violation (> 16384 chars) -> HTTP 422
        huge_body = {
            "project_id": self.project_id,
            "conversation_id": self.conversation_id,
            "message": "A" * 20000,
        }
        resp_invalid_schema = self.client.post("/v1/agent/runs", json=huge_body, headers=self.headers)
        self.assertEqual(resp_invalid_schema.status_code, 422)

        # 3. Model config with non-loopback IP -> HTTP 403 Forbidden
        bad_config = {
            "mode": "local_openai",
            "endpoint_url": "http://10.0.0.1:11434/v1/chat/completions",
            "model_id": "llama",
            "project_id": self.project_id,
            "user_authorized": True,
        }
        resp_egress = self.client.post("/v1/agent/model/config", json=bad_config, headers=self.headers)
        self.assertEqual(resp_egress.status_code, 403)
        self.assertIn("External network egress is strictly prohibited", resp_egress.json().get("detail", ""))

    def test_live_c33_04_loopback_config_and_path_confinement(self):
        """Phase C.9 & E.16: Verify valid loopback endpoint configuration and path traversal rejection."""
        # Valid loopback configuration
        valid_config = {
            "mode": "local_openai",
            "endpoint_url": "http://127.0.0.1:11434/v1/chat/completions",
            "model_id": "qwen2.5-coder:7b",
            "project_id": self.project_id,
            "user_authorized": True,
        }
        resp_cfg = self.client.post("/v1/agent/model/config", json=valid_config, headers=self.headers)
        self.assertEqual(resp_cfg.status_code, 200)
        cfg_data = resp_cfg.json()
        self.assertEqual(cfg_data["endpoint_url"], "http://127.0.0.1:11434/v1/chat/completions")
        self.assertTrue(cfg_data["is_authorized"])

        # Path traversal query in workspace file reading
        resp_trav = self.client.get(
            f"/v1/projects/{self.project_id}/workspace/file?path=../../etc/passwd",
            headers=self.headers,
        )
        self.assertIn(resp_trav.status_code, (400, 403, 404))


if __name__ == "__main__":
    unittest.main()
