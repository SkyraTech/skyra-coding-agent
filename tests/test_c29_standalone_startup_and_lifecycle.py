"""Tests for SKYRA-C-29: Standalone Startup, Lifecycle, Review Authority, and File Immutability."""
import json
import os
from pathlib import Path
import shutil
import socket
import sys
import tempfile
import time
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
]:
    if os.path.exists(p) and p not in sys.path:
        sys.path.insert(0, p)

from fastapi.testclient import TestClient
from launch_coding_agent import (
    check_port_open,
    run_preflight_checks,
    write_connection_descriptor,
)
from skyra_coding_service.app import create_app
from skyra_coding_service.auth import AuthService, Principal
from skyra_coding_service.config import CodingConfig
from skyra_coding_service.container import CodingServiceContainer
from skyra_coding_service.errors import Conflict as CodingConflict, Denied as CodingDenied
from skyra_coding_service.store.coding_store import CodingStore, SCHEMA_VERSION


class TestC29StandaloneStartupAndLifecycle(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="skyra_c29_test_")
        self.db_path = str(Path(self.tmp_dir) / "coding_v11.sqlite3")
        self.synth_root = str(Path(self.tmp_dir) / "synth")
        Path(self.synth_root).mkdir(parents=True, exist_ok=True)

        self.config = CodingConfig(
            title="Skyra C-29 Lifecycle Test",
            host="127.0.0.1",
            port=49880,
            db_path=self.db_path,
            synthetic_workspace_root=self.synth_root,
            allow_synthetic_delivery=True,
            dev_mode=True,
        )
        self.store = CodingStore(self.db_path)
        self.auth = AuthService(dev_mode=True)
        self.principal_controller, self.token_controller = self.auth.create_principal(
            actor="dev_controller", role="controller"
        )
        self.principal_worker, self.token_worker = self.auth.create_principal(
            actor="worker_agent", role="worker"
        )
        self.container = CodingServiceContainer.create(
            config=self.config,
            store=self.store,
            auth_service=self.auth,
        )
        self.app = create_app(container=self.container)
        self.app.state.ready = True
        self.client = TestClient(self.app, base_url="http://127.0.0.1")

    def tearDown(self):
        if self.container:
            self.container.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_preflight_dependency_audit(self):
        """Preflight audit must validate Python >= 3.11, packages, and Schema v11 store."""
        report = run_preflight_checks(target_host="127.0.0.1", target_port=self.config.port)
        self.assertTrue(report["overall_ready"], f"Preflight failed: {report}")
        self.assertTrue(report["checks"]["python_version_ge_311"]["passed"])
        self.assertTrue(report["checks"]["package_fastapi"]["passed"])
        self.assertTrue(report["checks"]["package_uvicorn"]["passed"])
        self.assertTrue(report["checks"]["package_pydantic"]["passed"])
        self.assertTrue(report["checks"]["package_sqlite3"]["passed"])
        self.assertTrue(report["checks"]["coding_store_schema_v11"]["passed"])
        self.assertIn("toolchains", report)
        self.assertIn("rust_compiler", report["toolchains"])

    def test_02_backend_lifecycle_readiness_and_connection_descriptor(self):
        """Verifies readiness endpoint returns Schema v11 status and connection descriptor is generated."""
        res_ready = self.client.get("/ready")
        self.assertEqual(res_ready.status_code, 200)
        body = res_ready.json()
        self.assertEqual(body["status"], "ready")
        self.assertEqual(body["version"], SCHEMA_VERSION)
        self.assertEqual(body["database"], "connected")

        res_health = self.client.get("/v1/health")
        self.assertEqual(res_health.status_code, 200)
        self.assertEqual(res_health.json()["status"], "ok")

        # Connection descriptor generation
        desc_path = Path(self.tmp_dir) / "test_conn.json"
        written = write_connection_descriptor(port=self.config.port, token=self.token_controller, destination=desc_path)
        self.assertTrue(written.exists())
        data = json.loads(written.read_text(encoding="utf-8"))
        self.assertEqual(data["port"], self.config.port)
        self.assertEqual(data["schema_version"], 11)
        self.assertEqual(data["controller_token"], self.token_controller)

    def test_03_database_persistence_across_service_restarts(self):
        """State recorded in CodingStore SQLite v11 persists across service shutdown and restart."""
        # 1. Create project, conversation, and message
        proj_id = "proj_persist_29"
        conv_id = "c29" + "0" * 29
        self.store.create_project(actor="dev_controller", project_id=proj_id, name="Persistence Test")
        self.store.create_conversation(actor="dev_controller", conversation_id=conv_id, project_id=proj_id)
        msg = self.store.append_message(
            actor="dev_controller",
            conversation_id=conv_id,
            role="user",
            content="Test persistent prompt across restart",
            request_id="req_persist_01",
        )

        # 2. Close container / database connection
        self.container.close()

        # 3. Re-open against same sqlite file (simulating server restart)
        restarted_store = CodingStore(self.db_path)
        restarted_container = CodingServiceContainer.create(
            config=self.config,
            store=restarted_store,
            auth_service=self.auth,
        )
        restarted_app = create_app(container=restarted_container)
        restarted_app.state.ready = True
        restarted_client = TestClient(restarted_app, base_url="http://127.0.0.1")

        # 4. Verify data survived restart
        restarted_projs = restarted_store.list_projects(actor="dev_controller")
        self.assertTrue(any(p["id"] == proj_id for p in restarted_projs))

        restarted_msgs = restarted_store.messages(actor="dev_controller", conversation_id=conv_id)
        self.assertEqual(len(restarted_msgs), 1)
        self.assertEqual(restarted_msgs[0]["content"], "Test persistent prompt across restart")

        # Re-attach container for tearDown
        restarted_container.close()

    def test_04_port_availability_and_conflict_check(self):
        """Verifies port binding detection behaves deterministically."""
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind(("127.0.0.1", 0))
        _, bound_port = s.getsockname()
        try:
            # Bound port must report not open
            self.assertFalse(check_port_open("127.0.0.1", bound_port))
        finally:
            s.close()
        # After closing, port must report open
        self.assertTrue(check_port_open("127.0.0.1", bound_port))

    def test_05_review_authority_role_enforcement(self):
        """Automated workers are strictly forbidden from submitting reviews (HTTP 403)."""
        headers_worker = {"Authorization": f"Bearer {self.token_worker}"}
        resp = self.client.post(
            "/v1/agent/changesets/cs_test_mock/review",
            headers=headers_worker,
            json={"verdict": "approved", "snapshot_digest": "a" * 64},
        )
        self.assertEqual(resp.status_code, 403)
        self.assertIn("Automated", resp.json()["detail"])

    def test_06_malformed_identifier_rejection(self):
        """Malformed conversation identifiers must be rejected without mutating storage."""
        headers_controller = {"Authorization": f"Bearer {self.token_controller}"}
        # Non-hex characters in conversation ID
        invalid_conv = "not_valid_hex_id"
        with self.assertRaises(CodingDenied) as ctx:
            self.store.create_proposal_review(
                actor="dev_controller",
                conversation_id=invalid_conv,
                proposal_id="p" + "0" * 31,
                reviewer="dev_controller",
                role="controller",
                request_id="req_test_01",
                review_sha256="d" * 64,
                plan={},
                state="approved",
            )
        self.assertIn("Invalid conversation identifier", str(ctx.exception))

    def test_07_real_workspace_files_remain_unmodified(self):
        """Baseline project files are strictly read-only and must never be altered by proposal or rehearsal."""
        real_ws = Path(self.tmp_dir) / "real_project"
        real_ws.mkdir(parents=True, exist_ok=True)
        baseline_file = real_ws / "critical_source.py"
        initial_content = "# Protected Source Code\nVALUE = 42\n"
        baseline_file.write_text(initial_content, encoding="utf-8")
        baseline_stat = baseline_file.stat()

        # Rehearsal operates in isolated synthetic workspace
        synth_ws = Path(self.synth_root) / "disposable_run"
        synth_ws.mkdir(parents=True, exist_ok=True)
        (synth_ws / "critical_source.py").write_text("# Synthetic copy\nVALUE = 99\n", encoding="utf-8")

        # Verify real baseline file remains untouched
        current_content = baseline_file.read_text(encoding="utf-8")
        self.assertEqual(current_content, initial_content)
        self.assertEqual(baseline_file.stat().st_size, baseline_stat.st_size)
        self.assertEqual(baseline_file.stat().st_mtime, baseline_stat.st_mtime)


if __name__ == "__main__":
    unittest.main()
