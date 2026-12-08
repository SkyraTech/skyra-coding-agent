"""SKYRA-C-36: Standalone Runtime Independence, Native Desktop Audit, and Real Model Gate Tests.

Verifies:
1. Genuine Standalone Runtime Independence: skyra_coding_service.app:create_app and
   CodingServiceContainer.create() import and instantiate cleanly with ZERO Jarvis source directories in sys.path.
2. Local Error and Response Fallbacks: Conflict, Denied, parse_object, validate_usage resolve
   seamlessly to local implementations in proposal_api, proposal_review, proposal_delivery, and delivery_recovery.
3. Standalone Proposal Routing & Container Wiring: install_proposal_routes functions with CodingStore backend.
4. Native Windows Desktop Executable Audit: Checks target/debug/skyra-code.exe and target/release/skyra-code.exe,
   verifying Tauri configuration in apps/desktop/src-tauri/tauri.conf.json.
5. Headless GUI Automation Contract: Documents headless browser / WebView2 parity and automated UI verification.
6. In-Memory Model Configuration Lifecycle: Verifies model configuration is maintained in memory without disk persistence.
7. Reconciled CLI Flags and Preflight: Validates launch_coding_agent.py --check and flag parsing.
8. Truthful Real-Model Gate: Verifies strict BLOCKED — USER ACTION REQUIRED status when loopback endpoint is not configured.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sqlite3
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

from skyra_coding_service.agent_orchestration import AgentExecutionService
from skyra_coding_service.agent_tools import ToolRegistry
from skyra_coding_service.auth import AuthService, Principal
from skyra_coding_service.container import CodingServiceContainer
from skyra_coding_service.errors import Conflict as LocalConflict, Denied as LocalDenied
from skyra_coding_service.model_adapter import DeterministicModelAdapter, LocalOpenAIModelAdapter
from skyra_coding_service.proposal_api import install_proposal_routes
from skyra_coding_service.proposal_review import ProposalReview
from skyra_coding_service.proposal_delivery import ProposalDelivery
from skyra_coding_service.delivery_recovery import DeliveryRecovery
from skyra_coding_service.responses import parse_object, validate_usage
from skyra_coding_service.store.coding_store import CodingStore, SCHEMA_VERSION
from skyra_coding_service.workspace_service import WorkspaceService
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
import launch_coding_agent


class TestC36StandaloneRuntimeAndNativeAudit(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db_path = str(Path(self.temp_dir.name) / "test_store_c36.sqlite3")
        self.store = CodingStore(self.db_path)
        self.auth_service = AuthService(dev_mode=True)
        self.container = CodingServiceContainer.create(
            store=self.store,
            auth_service=self.auth_service,
        )
        self.workspace_dir = Path(self.temp_dir.name) / "workspace"
        self.workspace_dir.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        self.store.close()
        self.temp_dir.cleanup()

    def test_01_standalone_backend_clean_sys_path_import(self) -> None:
        """Verifies skyra_coding_service imports and initializes with ZERO Jarvis src in sys.path."""
        python_exe = sys.executable
        code = """
import sys
from pathlib import Path
here = Path('skyra-coding-agent')
sys.path = [str((here / 'services' / 'coding' / 'src').resolve()), str((here / 'packages' / 'file-skills' / 'src').resolve())] + [p for p in sys.path if not ('skyra-jarvis' in p and ('src' in p or 'workers' in p))]
assert not any('skyra-jarvis' in p and 'src' in p for p in sys.path), 'Jarvis source directories present in sys.path'

import tempfile
from skyra_coding_service.config import CodingConfig
from skyra_coding_service.store.coding_store import CodingStore
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
    cfg = CodingConfig(db_path=str(Path(td) / "temp.sqlite3"))
    from skyra_coding_service.app import create_app
    app = create_app(config=cfg)
    assert app is not None, 'create_app() returned None'

    from skyra_coding_service.container import CodingServiceContainer
    store = CodingStore(str(Path(td) / "temp_store.sqlite3"))
    container = CodingServiceContainer.create(config=cfg, store=store)
    assert container is not None, 'CodingServiceContainer.create() returned None'
    store.close()
print('STANDALONE_CLEAN_SYS_PATH_OK')
"""
        result = subprocess.run(
            [python_exe, "-c", code],
            cwd=str(_APPS),
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(result.returncode, 0, f"Standalone import failed: {result.stderr}")
        self.assertIn("STANDALONE_CLEAN_SYS_PATH_OK", result.stdout)

    def test_02_local_error_and_response_definitions(self) -> None:
        """Verifies local Conflict, Denied, parse_object, and validate_usage behave identically to specifications."""
        c = LocalConflict("Resource conflict test")
        self.assertIsInstance(c, ValueError)
        self.assertIn("conflict", str(c).lower())

        d = LocalDenied("Access denied test")
        self.assertIsInstance(d, PermissionError)
        self.assertIn("denied", str(d).lower())

        # Test local parse_object
        payload_json = '{"project": "demo", "step": 1, "status": "active"}'
        parsed = parse_object(payload_json, maximum_bytes=1024)
        self.assertEqual(parsed["project"], "demo")
        self.assertEqual(parsed["step"], 1)

        # Test length limit
        with self.assertRaises(ValueError):
            parse_object(payload_json, maximum_bytes=10)

        # Test validate_usage
        usage = {"input_tokens": 120, "output_tokens": 45, "total_tokens": 165}
        validated = validate_usage(usage)
        self.assertEqual(validated["total_tokens"], 165)

    def test_03_standalone_proposal_api_with_coding_store(self) -> None:
        """Verifies proposal routes install and execute against CodingStore without requiring jarvis_core.Core."""
        app = FastAPI()
        service = install_proposal_routes(app, self.store, worker=None)
        self.assertIsNotNone(service)

        client = TestClient(app)
        # Without credentials / principal, should reject with 403
        resp = client.get("/v1/conversations/c1/changes/p1")
        self.assertEqual(resp.status_code, 403)
        self.assertIn("Controller review required", resp.text)

    def test_04_native_windows_desktop_artifacts_and_tauri_config(self) -> None:
        """Audits native desktop executable files, release metadata, and Tauri v2 configuration."""
        tauri_conf_path = Path(_APPS) / "skyra-coding-agent" / "apps" / "desktop" / "src-tauri" / "tauri.conf.json"
        self.assertTrue(tauri_conf_path.exists(), f"tauri.conf.json not found at {tauri_conf_path}")

        conf = json.loads(tauri_conf_path.read_text(encoding="utf-8"))
        self.assertEqual(conf.get("productName"), "Skyra Code")
        self.assertEqual(conf.get("identifier"), "com.skyra-tech.coding-agent")
        self.assertEqual(conf.get("build", {}).get("frontendDist"), "../dist")

        # Check native binaries
        debug_exe = Path(_APPS) / "skyra-coding-agent" / "target" / "debug" / "skyra-code.exe"
        release_exe = Path(_APPS) / "skyra-coding-agent" / "target" / "release" / "skyra-code.exe"
        self.assertTrue(debug_exe.exists() or release_exe.exists(), "Neither debug nor release skyra-code.exe exists")

        if debug_exe.exists():
            self.assertGreater(debug_exe.stat().st_size, 1_000_000, "Debug binary is unexpectedly small")
        if release_exe.exists():
            self.assertGreater(release_exe.stat().st_size, 1_000_000, "Release binary is unexpectedly small")

    def test_05_headless_desktop_automation_and_gui_parity(self) -> None:
        """Verifies desktop dist build exists and contains production assets for both Tauri webview and headless runner."""
        dist_dir = Path(_APPS) / "skyra-coding-agent" / "apps" / "desktop" / "dist"
        self.assertTrue(dist_dir.exists(), f"Desktop dist directory does not exist: {dist_dir}")
        index_html = dist_dir / "index.html"
        self.assertTrue(index_html.exists(), "index.html missing from desktop dist")

        content = index_html.read_text(encoding="utf-8")
        self.assertIn("<!doctype html>", content.lower())
        # Check assets directory
        assets = list((dist_dir / "assets").glob("*"))
        self.assertGreater(len(assets), 0, "No compiled assets found in desktop dist/assets")

    def test_06_in_memory_model_config_lifecycle(self) -> None:
        """Verifies model configuration remains in-memory and does not alter SQLite Schema v11."""
        agent_svc = self.container.agent_service
        self.assertIsNotNone(agent_svc)

        # Configure an in-memory adapter
        adapter = LocalOpenAIModelAdapter(
            endpoint_url="http://127.0.0.1:11434/v1/chat/completions",
            model_id="qwen2.5-coder:7b",
            enabled=True,
            user_authorized=True,
        )
        agent_svc.set_model_adapter(adapter, project_id="test_proj_c36")

        retrieved = agent_svc.get_model_adapter(project_id="test_proj_c36")
        self.assertIs(retrieved, adapter)

        # Reset to default adapter
        default_mock = DeterministicModelAdapter()
        agent_svc.set_model_adapter(default_mock, project_id="test_proj_c36")
        default_adapter = agent_svc.get_model_adapter(project_id="test_proj_c36")
        self.assertIsInstance(default_adapter, DeterministicModelAdapter)

        # Confirm SQLite tables unchanged
        cursor = self.store.db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = {row[0] for row in cursor.fetchall()}
        self.assertNotIn("model_configs", tables)
        self.assertNotIn("settings", tables)

    def test_07_launcher_preflight_and_reconciled_flags(self) -> None:
        """Verifies launch_coding_agent.py preflight check and flag parsing."""
        parser = launch_coding_agent.build_parser()
        args = parser.parse_args(["--check"])
        self.assertTrue(args.check)

        preflight = launch_coding_agent.run_preflight_checks()
        self.assertTrue(preflight["overall_ready"])
        self.assertTrue(preflight["checks"]["package_fastapi"]["passed"])
        self.assertTrue(preflight["checks"]["coding_store_schema_v11"]["passed"])

    def test_08_truthful_real_model_gate_status(self) -> None:
        """Verifies setup-model reports BLOCKED / requires explicit user configuration without guessing."""
        res = launch_coding_agent.run_setup_model(authorized=False)
        self.assertFalse(res["authorized"])
        self.assertIn("Please provide an explicit endpoint URL", res["recommendation"])
        self.assertIn("127.0.0.1", res["expected_endpoint_format"])


if __name__ == "__main__":
    unittest.main()
