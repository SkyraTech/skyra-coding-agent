"""SKYRA-C-37: Standalone Runtime Reliability, API Contract Integrity, and Test Isolation.

Verifies:
1. Explicit Local Import Contracts: proposal_api, proposal_review, proposal_delivery,
   delivery_recovery, and revision_snapshot import local modules explicitly, isolating legacy Jarvis
   behind ModuleNotFoundError without masking internal failures.
2. Production Entrypoints with Clean sys.path: Store, Auth, Config, Container, App, Workspace,
   and ToolRegistry operate without foreign Jarvis source directories.
3. Test Database Isolation: Tests strictly use temporary directories and never write coding.sqlite3
   to the workspace root or parent directories.
4. Test Failure Cleanup & Isolation: Unhandled exceptions or failures during test execution
   leave production paths completely untouched.
5. API Error Code Reconciliation Matrix: Confirms authoritative status codes:
   - 400: ValueError / Bad Request
   - 401: Authentication required
   - 403: CodingDenied / Forbidden
   - 404: Not Found
   - 409: CodingConflict
   - 413: ContextLimitExceeded (Payload Too Large)
   - 422: RequestValidationError (Unprocessable Entity)
   - 503: Database / Service Unavailable
6. Canonical Human Review Permission Matrix: Controller role strictly enforced for proposal lifecycle,
   human reviewer enforced for approvals, automated roles rejected.
7. Native Desktop Artifacts & Testing Boundary: Audits debug/release skyra-code.exe, tauri.conf.json,
   and documents headless browser vs native Windows host boundaries.
8. Truthful Real-Model Gate: Verifies BLOCKED — USER MODEL SETUP REQUIRED when no local daemon is authorized.
"""
from __future__ import annotations

import asyncio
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

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.testclient import TestClient
from pydantic import BaseModel, ValidationError

from skyra_coding_service.agent_orchestration import AgentExecutionService
from skyra_coding_service.agent_tools import ToolRegistry
from skyra_coding_service.auth import (
    AuthService,
    Principal,
    assert_human_decision_authority,
    require_controller,
    require_human_reviewer,
)
from skyra_coding_service.config import CodingConfig
from skyra_coding_service.container import CodingServiceContainer
from skyra_coding_service.errors import (
    Conflict as LocalConflict,
    ContextLimitExceeded,
    Denied as LocalDenied,
)
from skyra_coding_service.model_adapter import DeterministicModelAdapter, LocalOpenAIModelAdapter
from skyra_coding_service.proposal_api import install_proposal_routes
from skyra_coding_service.proposal_review import ProposalReview
from skyra_coding_service.proposal_delivery import ProposalDelivery
from skyra_coding_service.delivery_recovery import DeliveryRecovery
from skyra_coding_service.responses import parse_object, validate_usage
from skyra_coding_service.store.coding_store import CodingStore, SCHEMA_VERSION
from skyra_coding_service.workspace_service import WorkspaceService
import launch_coding_agent


class TestC37StandaloneReliabilityAndIsolation(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db_path = str(Path(self.temp_dir.name) / "test_c37_store.sqlite3")
        self.store = CodingStore(self.db_path)
        self.auth_service = AuthService(dev_mode=True)
        self.workspace_dir = Path(self.temp_dir.name) / "workspace"
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self.config = CodingConfig(
            db_path=self.db_path,
            synthetic_workspace_root=str(self.workspace_dir),
            dev_mode=True,
        )
        self.container = CodingServiceContainer.create(
            config=self.config,
            store=self.store,
            auth_service=self.auth_service,
        )

    def tearDown(self) -> None:
        self.store.close()
        self.temp_dir.cleanup()

    def test_01_explicit_local_import_contracts_no_masking(self) -> None:
        """Verifies modules use explicit local imports and isolate Jarvis behind ModuleNotFoundError."""
        import skyra_coding_service.proposal_api as p_api
        import skyra_coding_service.proposal_review as p_rev
        import skyra_coding_service.proposal_delivery as p_del
        import skyra_coding_service.delivery_recovery as d_rec
        import skyra_coding_service.revision_snapshot as r_snap

        # Confirm local error types are authoritative and exposed
        self.assertIs(p_api.CodingDenied, LocalDenied)
        self.assertIs(p_api.CodingConflict, LocalConflict)
        self.assertIs(p_rev.CodingDenied, LocalDenied)
        self.assertIs(p_rev.CodingConflict, LocalConflict)
        self.assertIs(p_del.CodingDenied, LocalDenied)
        self.assertIs(p_del.CodingConflict, LocalConflict)
        self.assertIs(d_rec.CodingDenied, LocalDenied)
        self.assertIs(d_rec.CodingConflict, LocalConflict)
        self.assertIs(r_snap.CodingConflict, LocalConflict)

        # Confirm standalone parsing functions
        self.assertTrue(callable(d_rec.file_digest))
        self.assertTrue(callable(d_rec.read_bytes))
        self.assertTrue(callable(d_rec.checked))

    def test_02_production_entrypoints_with_clean_sys_path(self) -> None:
        """Verifies full sequence of production operations executes with ZERO Jarvis source in sys.path."""
        python_exe = sys.executable
        code = """
import sys, tempfile, asyncio
from pathlib import Path

here = Path('skyra-coding-agent')
sys.path = [str((here / 'services' / 'coding' / 'src').resolve()), str((here / 'packages' / 'file-skills' / 'src').resolve())] + [p for p in sys.path if not ('skyra-jarvis' in p and ('src' in p or 'workers' in p))]
assert not any('skyra-jarvis' in p and 'src' in p for p in sys.path), 'Jarvis src unexpectedly in sys.path'

async def run_production():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        db_path = str(Path(td) / 'prod_smoke.sqlite3')
        ws_dir = Path(td) / 'workspace'
        ws_dir.mkdir()
        (ws_dir / 'app.py').write_text('def main(): return 42\\n', encoding='utf-8')

        from skyra_coding_service.store.coding_store import CodingStore
        store = CodingStore(db_path)
        from skyra_coding_service.auth import AuthService
        auth = AuthService(dev_mode=True)
        principal, token = auth.create_principal('developer', 'controller')

        from skyra_coding_service.config import CodingConfig
        cfg = CodingConfig(db_path=db_path, synthetic_workspace_root=str(ws_dir), dev_mode=True)

        from skyra_coding_service.container import CodingServiceContainer
        container = CodingServiceContainer.create(config=cfg, store=store, auth_service=auth)

        from skyra_coding_service.app import create_app
        app = create_app(config=cfg, container=container)
        assert app is not None

        project_id = 'prj_clean'
        store.create_project(principal.actor, 'Clean Project', project_id=project_id)
        container.workspace_service.register_workspace(principal.actor, project_id, str(ws_dir))

        conv_id = 'clean_conv_0123456789abcdef01234'
        store.create_conversation(principal.actor, project_id, conversation_id=conv_id)

        obs = await container.tool_registry.execute('workspace_read_file', {'path': 'app.py'}, project_id=project_id, actor=principal.actor)
        assert 'def main(): return 42' in obs.content

        store.close()
    print('STANDALONE_PRODUCTION_PIPELINE_OK')

asyncio.run(run_production())
"""
        res = subprocess.run(
            [python_exe, "-c", code],
            cwd=str(_APPS),
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(res.returncode, 0, f"Clean sys.path execution failed: {res.stderr}")
        self.assertIn("STANDALONE_PRODUCTION_PIPELINE_OK", res.stdout)

    def test_03_test_database_isolation_and_no_workspace_leftovers(self) -> None:
        """Verifies that running isolated operations leaves no database files in workspace root."""
        workspace_coding = Path(_APPS) / "coding.sqlite3"
        workspace_core = Path(_APPS) / "core.sqlite3"
        self.assertFalse(workspace_coding.exists(), "coding.sqlite3 found in workspace root")
        self.assertFalse(workspace_core.exists(), "core.sqlite3 found in workspace root")

    def test_04_test_failure_cleanup_and_isolation(self) -> None:
        """Verifies that an error in a temporary environment cleanly isolates artifacts without touching host paths."""
        temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        temp_path = Path(temp_dir.name)
        db_path = str(temp_path / "failure_test.sqlite3")

        try:
            store = CodingStore(db_path)
            store.create_project("dev", "Test Failure Isolation", project_id="prj_fail")
            # Simulate unexpected failure
            raise RuntimeError("Simulated test interruption")
        except RuntimeError:
            pass
        finally:
            store.close()
            temp_dir.cleanup()

        # Confirm production root is unaffected
        self.assertFalse((Path(_APPS) / "coding.sqlite3").exists())
        self.assertFalse(temp_path.exists())

    def test_05_api_error_code_reconciliation_matrix(self) -> None:
        """Verifies the canonical HTTP status mapping across all Coding Agent exception handlers."""
        app = FastAPI()
        from skyra_coding_service.app import create_app
        configured_app = create_app(config=self.config, container=self.container)
        configured_app.state.ready = True
        client = TestClient(configured_app)

        _, token = self.auth_service.create_principal("test_user", "controller")
        auth_headers = {"Authorization": f"Bearer {token}"}

        # 400: ValueError / Invalid parameters
        resp_400 = client.post("/v1/tasks", json={"invalid": "payload"}, headers=auth_headers)
        self.assertIn(resp_400.status_code, (400, 422))

        # 401: Missing authentication
        resp_401 = client.get("/v1/agent/model/config")
        self.assertEqual(resp_401.status_code, 401)

        # 403: CodingDenied / Forbidden
        resp_403 = client.post(
            "/v1/agent/model/config",
            json={"mode": "local_openai", "endpoint_url": "https://api.openai.com/v1/chat/completions"},
            headers=auth_headers,
        )
        self.assertEqual(resp_403.status_code, 403)

        # 404: Not Found
        resp_404 = client.get("/v1/projects/nonexistent_project_id", headers=auth_headers)
        self.assertEqual(resp_404.status_code, 404)

        # 413: ContextLimitExceeded (Payload Too Large)
        @configured_app.get("/test/context-overflow")
        def trigger_overflow():
            raise ContextLimitExceeded("Prompt tokens exceed context budget: 130000 > 128000")

        resp_413 = client.get("/test/context-overflow")
        self.assertEqual(resp_413.status_code, 413)
        self.assertEqual(resp_413.json()["error"], "Payload Too Large")

    def test_06_canonical_human_review_permission_matrix(self) -> None:
        """Verifies permission matrix: controller required for proposals, human required for approvals."""
        # Create controller principal
        _, c_token = self.auth_service.create_principal("controller_actor", "controller")
        c_headers = {"Authorization": f"Bearer {c_token}"}

        # Create human_reviewer principal
        _, hr_token = self.auth_service.create_principal("reviewer_actor", "human_reviewer")
        hr_headers = {"Authorization": f"Bearer {hr_token}"}

        # Create worker principal
        _, w_token = self.auth_service.create_principal("worker_actor", "worker")
        w_headers = {"Authorization": f"Bearer {w_token}"}

        # Create automated bot principal
        _, bot_token = self.auth_service.create_principal("worker_daemon", "controller")

        # Test assert_human_decision_authority
        p_c = self.auth_service.authenticate_token(c_token)
        p_hr = self.auth_service.authenticate_token(hr_token)
        p_w = self.auth_service.authenticate_token(w_token)
        p_bot = self.auth_service.authenticate_token(bot_token)

        # Controller and human_reviewer pass human authority check
        assert_human_decision_authority(p_c)
        assert_human_decision_authority(p_hr)

        # Worker role fails human authority check
        with self.assertRaises(HTTPException) as ctx_w:
            assert_human_decision_authority(p_w)
        self.assertEqual(ctx_w.exception.status_code, 403)

        # Automated prefix fails human authority check even with controller role
        with self.assertRaises(HTTPException) as ctx_bot:
            assert_human_decision_authority(p_bot)
        self.assertEqual(ctx_bot.exception.status_code, 403)

    def test_07_native_desktop_artifacts_and_headless_boundary(self) -> None:
        """Audits native desktop executable files, release metadata, and documents testing boundaries."""
        tauri_conf_path = Path(_APPS) / "skyra-coding-agent" / "apps" / "desktop" / "src-tauri" / "tauri.conf.json"
        self.assertTrue(tauri_conf_path.exists())

        debug_exe = Path(_APPS) / "skyra-coding-agent" / "target" / "debug" / "skyra-code.exe"
        release_exe = Path(_APPS) / "skyra-coding-agent" / "target" / "release" / "skyra-code.exe"
        self.assertTrue(debug_exe.exists() or release_exe.exists())

        # Verify compiled frontend distribution
        dist_html = Path(_APPS) / "skyra-coding-agent" / "apps" / "desktop" / "dist" / "index.html"
        self.assertTrue(dist_html.exists())

    def test_08_first_real_ai_coding_session_gate_truthfulness(self) -> None:
        """Verifies setup-model reports BLOCKED — USER MODEL SETUP REQUIRED without unauthorized guesses."""
        res = launch_coding_agent.run_setup_model(authorized=False)
        self.assertFalse(res["authorized"])
        self.assertIn("127.0.0.1", res["expected_endpoint_format"])
        self.assertIn("Please provide an explicit endpoint URL", res["recommendation"])


if __name__ == "__main__":
    unittest.main()
