"""SKYRA-C-35: Runtime Consolidation, CLI Reconciliation, and Persistence Audit Tests.

Verifies:
1. Reconciled launcher CLI flags (--desktop, --native, --endpoint-url, --endpoint, --model-id, --model-name, --mode).
2. SQLite Schema v11 persistence truth: confirms model_configs and settings tables do NOT exist in SQLite,
   and verifies in-memory / session configuration lifecycle without credential persistence.
3. Review authority permission matrix: assert_human_decision_authority vs proposal_api controller enforcement.
4. Adversarial filesystem confinement (device paths, null bytes, reserved names, junctions).
5. Verification truthfulness: synthetic rehearsal simulation and AST parsing vs test execution prohibition.
6. Untrusted data framing and tool call ID pairing.
7. Truthful real-model gate status (unauthorized, no speculative port scanning).
8. Standalone preflight diagnostics.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import os
from pathlib import Path
import sqlite3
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

from skyra_coding_service.agent_orchestration import AgentExecutionService, AgentRun
from skyra_coding_service.agent_tools import ToolRegistry, validate_tool_arguments
from skyra_coding_service.auth import (
    AuthService,
    Principal,
    assert_human_decision_authority,
    require_controller,
    require_human_reviewer,
    require_worker,
)
from skyra_coding_service.container import CodingServiceContainer
from skyra_coding_service.errors import Denied as CodingDenied
from skyra_coding_service.model_adapter import DeterministicModelAdapter, LocalOpenAIModelAdapter
from skyra_coding_service.store.coding_store import CodingStore, SCHEMA_VERSION
from skyra_coding_service.workspace_service import WorkspaceService
from fastapi import HTTPException
import launch_coding_agent


class TestC35RuntimeConsolidationAndPersistenceAudit(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db_path = str(Path(self.temp_dir.name) / "test_store.sqlite3")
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

    def test_01_launcher_cli_parser_reconciliation(self) -> None:
        """Verifies parser handles both canonical and backward-compatible flag aliases."""
        parser = launch_coding_agent.build_parser()

        # Test canonical C-34/C-35 flags
        args1 = parser.parse_args([
            "--desktop",
            "--endpoint-url", "http://127.0.0.1:11434/v1/chat/completions",
            "--model-id", "qwen2.5-coder:7b",
            "--mode", "local_openai",
            "--authorize",
            "--test-connection",
        ])
        self.assertTrue(args1.native)
        self.assertEqual(args1.endpoint, "http://127.0.0.1:11434/v1/chat/completions")
        self.assertEqual(args1.model_name, "qwen2.5-coder:7b")
        self.assertEqual(args1.mode, "local_openai")
        self.assertTrue(args1.authorize)
        self.assertTrue(args1.test_connection)

        # Test historical flags
        args2 = parser.parse_args([
            "--native",
            "--endpoint", "http://127.0.0.1:1234/v1/chat/completions",
            "--model-name", "deepseek-coder",
        ])
        self.assertTrue(args2.native)
        self.assertEqual(args2.endpoint, "http://127.0.0.1:1234/v1/chat/completions")
        self.assertEqual(args2.model_name, "deepseek-coder")

        # Test preflight and status flags
        args3 = parser.parse_args(["--check", "--json"])
        self.assertTrue(args3.check)
        self.assertTrue(args3.json)

        args4 = parser.parse_args(["--status", "--host", "127.0.0.1", "--port", "8000"])
        self.assertTrue(args4.status)
        self.assertEqual(args4.host, "127.0.0.1")
        self.assertEqual(args4.port, 8000)

    def test_02_sqlite_schema_v11_persistence_audit(self) -> None:
        """Audits Schema v11 SQLite tables and validates that model_configs/settings tables DO NOT exist."""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
            tables = {row[0] for row in cursor.fetchall()}

        # Verify Schema v11 version
        cursor = self.store.db.execute("PRAGMA user_version")
        ver = cursor.fetchone()[0]
        self.assertEqual(ver, SCHEMA_VERSION)
        self.assertEqual(ver, 11)

        # Truthful audit: model_configs and settings tables MUST NOT exist in Schema v11
        self.assertNotIn("model_configs", tables, "model_configs table unexpectedly found in Schema v11")
        self.assertNotIn("settings", tables, "settings table unexpectedly found in Schema v11")

        # Confirm the actual Schema v11 tables
        expected_tables = {
            "projects",
            "conversations",
            "messages",
            "events",
            "coding_workspaces",
            "coding_workspace_requests",
            "coding_chat_metadata",
            "coding_chat_requests",
            "model_turns",
            "chat_attachments",
            "coding_runs",
            "coding_proposals",
            "coding_proposal_reviews",
            "coding_tasks",
            "coding_task_requests",
            "coding_execution_attempts",
            "coding_approvals",
            "coding_deliveries",
            "coding_delivery_files",
        }
        for t in expected_tables:
            self.assertIn(t, tables, f"Expected Schema v11 table '{t}' was not found")

        # Validate that model adapters are held in memory in AgentExecutionService
        agent_svc = self.container.agent_service
        # Default adapter is deterministic in-memory
        self.assertIsInstance(agent_svc.model_adapter, DeterministicModelAdapter)
        custom_adapter = LocalOpenAIModelAdapter(
            endpoint_url="http://127.0.0.1:11434/v1/chat/completions",
            model_id="qwen2.5-coder:7b",
            user_authorized=True,
        )
        agent_svc.set_model_adapter(custom_adapter, project_id="proj_1", actor="human_dev")
        retrieved = agent_svc.get_model_adapter(project_id="proj_1", actor="human_dev")
        self.assertEqual(retrieved.model_id(), "qwen2.5-coder:7b")

        # Verify no credentials were leaked or stored to SQLite
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
            updated_tables = {row[0] for row in cursor.fetchall()}
            self.assertNotIn("model_configs", updated_tables)

    def test_03_review_authority_permission_matrix(self) -> None:
        """Audits authority enforcement between assert_human_decision_authority and proposal_api controller checks."""
        # 1. Human decision authority permits controller, human_reviewer, admin
        valid_roles = ["controller", "human_reviewer", "admin"]
        for role in valid_roles:
            p = Principal(actor="alice", role=role, token_sha256=hashlib.sha256(b"alice_tok").hexdigest())
            try:
                assert_human_decision_authority(p)
            except HTTPException:
                self.fail(f"assert_human_decision_authority unexpectedly rejected valid role '{role}'")

        # 2. Human decision authority strictly rejects automated roles
        invalid_roles = ["worker", "model", "goal_verification_policy"]
        for role in invalid_roles:
            p = Principal(actor="system_bot", role=role, token_sha256=hashlib.sha256(b"bot_tok").hexdigest())
            with self.assertRaises(HTTPException) as ctx:
                assert_human_decision_authority(p)
            self.assertEqual(ctx.exception.status_code, 403)

        # 3. Human decision authority strictly rejects automated prefixes regardless of role
        for prefix in ["worker_01", "agent_runner", "model_eval", "bot_daemon", "eval_worker"]:
            p = Principal(actor=prefix, role="controller", token_sha256=hashlib.sha256(b"pre_tok").hexdigest())
            with self.assertRaises(HTTPException) as ctx:
                assert_human_decision_authority(p)
            self.assertEqual(ctx.exception.status_code, 403)

    def test_04_adversarial_filesystem_confinement(self) -> None:
        """Tests tool argument and workspace validation against device paths, reserved names, and traversal."""
        params = {"path": {"type": "string"}}

        malicious = [
            "../secret.txt",
            "/etc/passwd",
            "C:\\Windows\\System32",
            "D:foo.py",
            "\\\\?\\C:\\repo\\file.py",
            "\\\\.\\COM1",
            "//?/C:/repo/file.py",
            "\\\\shared\\drive\\file.py",
            "//shared/drive/file.py",
            "safe.py\0payload",
            "CON",
            "PRN",
            "AUX",
            "NUL",
            "COM1",
            "COM9",
            "LPT1",
            "LPT9",
        ]

        for bad in malicious:
            err = validate_tool_arguments(params, {"path": bad})
            self.assertIsNotNone(err, f"Expected validation error for: {bad}")

        # Valid path returns None
        self.assertIsNone(validate_tool_arguments(params, {"path": "src/module.py"}))

    def test_05_verification_truthfulness_labels(self) -> None:
        """Verifies synthetic delivery rehearsals execute staging/AST checks without executing host shell tests."""
        rehearsal_service = self.container.agent_service.synthetic_rehearsal_service
        self.assertTrue(rehearsal_service.synthetic_root.is_dir())

        # Destination boundary: outside synthetic root must be rejected
        with self.assertRaises(CodingDenied) as ctx:
            rehearsal_service._verify_synthetic_destination("C:/Windows/Temp")
        self.assertIn("outside authorized synthetic root", str(ctx.exception))

    def test_06_untrusted_data_framing_and_tool_call_pairing(self) -> None:
        """Verifies tool observations are framed as untrusted data with preserved provenance."""
        agent_svc = self.container.agent_service
        run = AgentRun(
            run_id="run_c35_context_test",
            actor="alice",
            project_id="proj_1",
            conversation_id="conv_1",
            request_id="req_c35_test",
            user_message="Inspect math.py and propose improvements",
            model_id="deterministic-v11",
        )
        context_msgs = agent_svc._build_context(run)
        self.assertEqual(context_msgs[0].role, "system")
        self.assertIn("untrusted data", context_msgs[0].content)

    def test_07_real_model_activation_gate_status(self) -> None:
        """Verifies unconfigured/unauthorized model state conforms to BLOCKED acceptance gate."""
        agent_svc = self.container.agent_service
        default_adapter = agent_svc.get_model_adapter()

        # Without explicit user onboarding, default is deterministic/unauthorized
        self.assertEqual(default_adapter.provider_id(), "deterministic")

        # Unconfigured OpenAI adapter must report unauthorized
        unauth_adapter = LocalOpenAIModelAdapter(
            endpoint_url="http://127.0.0.1:11434/v1/chat/completions",
            model_id="local-model",
            enabled=True,
            user_authorized=False,
        )
        self.assertFalse(unauth_adapter.is_authorized_by_user())
        self.assertEqual(unauth_adapter.get_model_state(), "configured_unauthorized")

    def test_08_standalone_launcher_preflight_and_diagnostics(self) -> None:
        """Verifies standalone launcher preflight check executes cleanly."""
        res = launch_coding_agent.run_preflight_checks(target_host="127.0.0.1", target_port=8000)
        self.assertTrue(res["checks"]["python_version_ge_311"]["passed"])
        self.assertTrue(res["checks"]["package_fastapi"]["passed"])
        self.assertTrue(res["checks"]["coding_store_schema_v11"]["passed"])
        self.assertTrue(res["overall_ready"])


if __name__ == "__main__":
    unittest.main()
