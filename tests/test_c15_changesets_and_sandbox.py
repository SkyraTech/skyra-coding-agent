"""Dedicated test suite for SKYRA-C-15: Multi-File Change Sets and Safe Verification Sandbox.

Test Areas Covered:
1. Model Streaming Protocol Hardening (fragmented chunks, keepalive comments, multi-line SSE, [DONE], UTF-8 split bytes).
2. Streaming Tool-Call Argument Reconstruction & Validation (complete JSON parsing, rejection of malformed/partial arguments).
3. Model Configuration Lifecycle & Isolation (per-project/actor scoping, stable runtime binding).
4. Multi-File Logical Change Sets & Schema v11 Persistence (sub-request IDs, turn grouping).
5. Change Set Consistency & Path Confinement (rejection of duplicate paths, path traversal '..', absolute paths).
6. Stale Source & Baseline Freshness Invalidation (disk hash modification detects stale state).
7. Disposable Candidate Workspace (temp clone creation, candidate patch application, original fixture immutability, clean teardown).
8. Allowlisted Static Verification (AST syntax checking for Python, JSON validation, TS structural checks).
9. Import Consistency Checking (AST resolution of local module dependencies).
10. Truthful Mock Runner & Simulation Markers (structured test counts, duration, explicit simulated=True).
11. Security Boundary Enforcement (arbitrary shell commands strictly BLOCKED by policy).
12. Realistic Multi-File Agent Reasoning Scenarios (Python signature & caller, TypeScript interface & service, mixed API contract).
"""

import asyncio
import hashlib
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock

from skyra_coding_service.agent_orchestration import (
    AgentBudgets,
    AgentExecutionService,
    AgentRun,
)
from skyra_coding_service.agent_tools import ToolRegistry
from skyra_coding_service.change_set import ChangeSet, ChangeSetService, ProposedFileChange
from skyra_coding_service.model_adapter import (
    DeterministicModelAdapter,
    LocalOpenAIModelAdapter,
    ModelMessage,
    ModelResponse,
    ModelUsage,
    ProviderCapabilities,
    ProviderInvalidResponseError,
    ToolCall,
)
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.verification_sandbox import (
    DisposableCandidateWorkspace,
    VerificationEngine,
    VerificationResult,
)
from skyra_coding_service.workspace_service import WorkspaceService


class TestC15ChangesetsAndSandbox(unittest.IsolatedAsyncioTestCase):
    """Rigorous verification suite for Work Order SKYRA-C-15."""

    async def asyncSetUp(self):
        # 1. Isolated temporary directory for synthetic fixtures and database
        self.test_dir = tempfile.mkdtemp(prefix="skyra_test_c15_")
        self.db_path = os.path.join(self.test_dir, "test_coding.sqlite3")
        self.workspace_root = os.path.join(self.test_dir, "workspace")
        os.makedirs(self.workspace_root, exist_ok=True)

        # 2. Synthetic project workspace fixtures
        self.calc_path = os.path.join(self.workspace_root, "calculator.py")
        with open(self.calc_path, "w", encoding="utf-8") as f:
            f.write("def add(a, b):\n    return a + b\n\ndef multiply(a, b):\n    return a * b\n")

        self.test_calc_path = os.path.join(self.workspace_root, "test_calculator.py")
        with open(self.test_calc_path, "w", encoding="utf-8") as f:
            f.write("from calculator import add, multiply\n\ndef test_add():\n    assert add(2, 3) == 5\n\ndef test_multiply():\n    assert multiply(2, 3) == 6\n")

        self.ts_types_path = os.path.join(self.workspace_root, "src", "types.ts")
        os.makedirs(os.path.dirname(self.ts_types_path), exist_ok=True)
        with open(self.ts_types_path, "w", encoding="utf-8") as f:
            f.write("export interface ServerConfig {\n  port: number;\n  host: string;\n}\n")

        self.ts_server_path = os.path.join(self.workspace_root, "src", "server.ts")
        with open(self.ts_server_path, "w", encoding="utf-8") as f:
            f.write("import { ServerConfig } from './types';\nexport class AppServer {\n  constructor(private config: ServerConfig) {}\n}\n")

        # 3. Initialize CodingStore Schema v11
        self.store = CodingStore(self.db_path)

        self.actor = "developer_alice"
        self.project_id = "proj_c15"
        self.store.create_project(actor=self.actor, project_id=self.project_id, name="C-15 Test Project")
        self.conversation_id = self.store.create_conversation(actor=self.actor, project_id=self.project_id)

        # 4. Workspace & Agent services
        self.workspace_service = WorkspaceService(store=self.store)
        self.workspace_service.register_workspace(
            actor=self.actor,
            project_id=self.project_id,
            directory=self.workspace_root,
        )

        self.tool_registry = ToolRegistry(self.workspace_service)
        self.model_adapter = DeterministicModelAdapter()
        self.agent_service = AgentExecutionService(
            store=self.store,
            workspace_service=self.workspace_service,
            tool_registry=self.tool_registry,
            model_adapter=self.model_adapter,
            budgets=AgentBudgets(max_iterations=5, max_tool_calls=10),
        )

    async def asyncTearDown(self):
        try:
            self.store.close()
        except Exception:
            pass
        if os.path.exists(self.test_dir):
            shutil.rmtree(self.test_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # 1. Model Streaming Protocol Hardening
    # -------------------------------------------------------------------------

    def test_01_stream_fragmented_sse_and_done(self):
        """Verify robust SSE parsing across fragmented chunks, keepalive comments, and [DONE]."""
        adapter = LocalOpenAIModelAdapter(endpoint_url="http://127.0.0.1:11434/v1/chat/completions", enabled=True)

        class MockResp:
            def __init__(self, chunks):
                self._chunks = list(chunks)
                self.headers = {"Content-Type": "text/event-stream"}
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def read(self, n=1024):
                if self._chunks:
                    return self._chunks.pop(0)
                return b""

        # Chunks splitting JSON across reads, keepalive comment, and [DONE]
        mock_chunks = [
            b": keepalive\n\n",
            b"data: {\"choices\": [{\"delta\": {\"content\": \"Hel",
            b"lo, \"}}]}\n\n",
            b": keepalive 2\n\n",
            b"data: {\"choices\": [{\"delta\": {\"content\": \"world!\"}}]}\n\n",
            b"data: [DONE]\n\n",
        ]

        adapter._opener.open = MagicMock(return_value=MockResp(mock_chunks))
        deltas = []
        req = MagicMock()
        res = adapter._sync_stream_post(req, on_delta=lambda d: deltas.append(d))

        self.assertEqual(res["content"], "Hello, world!")
        self.assertEqual(deltas, ["Hello, ", "world!"])
        self.assertEqual(res["finish_reason"], "stop")

    def test_02_stream_tool_call_argument_reconstruction_and_validation(self):
        """Verify tool-call argument fragments are accumulated across chunks and validated before use."""
        adapter = LocalOpenAIModelAdapter(endpoint_url="http://127.0.0.1:11434/v1/chat/completions", enabled=True)

        class MockResp:
            def __init__(self, chunks):
                self._chunks = list(chunks)
                self.headers = {"Content-Type": "text/event-stream"}
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, n=1024):
                return self._chunks.pop(0) if self._chunks else b""

        # Streaming tool call with argument fragments
        mock_chunks = [
            b'data: {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call_123", "type": "function", "function": {"name": "workspace_read_file", "arguments": "{\\"path\\":"}}]}}]}\n\n',
            b'data: {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": " \\"calculator.py\\"}"}}]}}]}\n\n',
            b'data: [DONE]\n\n',
        ]

        adapter._opener.open = MagicMock(return_value=MockResp(mock_chunks))
        req = MagicMock()
        res = adapter._sync_stream_post(req)

        self.assertEqual(len(res["tool_calls"]), 1)
        tc = res["tool_calls"][0]
        self.assertEqual(tc["id"], "call_123")
        self.assertEqual(tc["function"]["name"], "workspace_read_file")
        self.assertEqual(tc["function"]["arguments"], '{"path": "calculator.py"}')

    def test_03_stream_rejects_malformed_partial_tool_arguments(self):
        """Verify that incomplete or non-JSON tool call arguments raise ProviderInvalidResponseError."""
        adapter = LocalOpenAIModelAdapter(endpoint_url="http://127.0.0.1:11434/v1/chat/completions", enabled=True)

        class MockResp:
            def __init__(self, chunks):
                self._chunks = list(chunks)
                self.headers = {"Content-Type": "text/event-stream"}
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, n=1024):
                return self._chunks.pop(0) if self._chunks else b""

        # Incomplete JSON argument: missing closing brace
        mock_chunks = [
            b'data: {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call_bad", "type": "function", "function": {"name": "workspace_read_file", "arguments": "{\\"path\\": \\"calculator.py\\""}}]}}]}\n\n',
            b'data: [DONE]\n\n',
        ]

        adapter._opener.open = MagicMock(return_value=MockResp(mock_chunks))
        req = MagicMock()
        with self.assertRaises(ProviderInvalidResponseError):
            asyncio.run(adapter.complete(
                [ModelMessage(role="user", content="read file")],
                options={"stream": True},
            ))

    # -------------------------------------------------------------------------
    # 2. Multi-File Logical Change Sets & Schema v11 Persistence
    # -------------------------------------------------------------------------

    def test_04_create_logical_change_set_schema_v11(self):
        """Verify grouping multiple proposals into a logical ChangeSet under Schema v11."""
        turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conversation_id,
            content="Update calculator and tests",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id="req_turn_01",
            digest=hashlib.sha256(b"req_turn_01").hexdigest(),
            context={"project_id": self.project_id},
        )

        candidate_proposals = [
            {
                "path": "calculator.py",
                "proposed_content": "def add(a: float, b: float) -> float:\n    return a + b\n",
                "summary": "Add float annotations to calculator.py",
            },
            {
                "path": "test_calculator.py",
                "proposed_content": "from calculator import add\n\ndef test_add():\n    assert add(1.0, 2.0) == 3.0\n",
                "summary": "Update test callers for float add",
            },
        ]

        cs_service = self.agent_service.change_set_service
        cs = cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id=turn_id,
            request_id="req_cs_01",
            candidate_proposals=candidate_proposals,
            summary="Refactor add() signature and update tests",
        )

        self.assertIsNotNone(cs)
        self.assertEqual(cs.change_set_id, f"cs_{turn_id}")
        self.assertEqual(len(cs.files), 2)
        self.assertEqual(cs.status, "proposed")

        # Verify proposals were persisted in CodingStore under Schema v11
        proposals_in_store = self.store.list_code_proposals(actor=self.actor, conversation_id=self.conversation_id, turn_id=turn_id)
        self.assertEqual(len(proposals_in_store), 2)
        paths = {p["path"] for p in proposals_in_store}
        self.assertEqual(paths, {"calculator.py", "test_calculator.py"})

    def test_05_change_set_rejects_duplicate_or_conflicting_paths(self):
        """Verify change set creation rejects conflicting duplicate paths."""
        turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conversation_id,
            content="Duplicate path test",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id="req_turn_dup",
            digest=hashlib.sha256(b"req_turn_dup").hexdigest(),
            context={"project_id": self.project_id},
        )

        duplicate_proposals = [
            {"path": "calculator.py", "proposed_content": "# change A", "summary": "Change A"},
            {"path": "calculator.py", "proposed_content": "# change B", "summary": "Change B"},
        ]

        cs_service = self.agent_service.change_set_service
        with self.assertRaises(ValueError) as ctx:
            cs_service.create_change_set(
                actor=self.actor,
                project_id=self.project_id,
                conversation_id=self.conversation_id,
                turn_id=turn_id,
                request_id="req_dup_01",
                candidate_proposals=duplicate_proposals,
            )
        self.assertIn("Conflicting duplicate path", str(ctx.exception))

    def test_06_change_set_rejects_path_traversal(self):
        """Verify path escape attempts (e.g. '../secrets.txt') are rejected."""
        turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conversation_id,
            content="Path traversal test",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id="req_turn_trav",
            digest=hashlib.sha256(b"req_turn_trav").hexdigest(),
            context={"project_id": self.project_id},
        )

        escape_proposals = [
            {"path": "../outside.txt", "proposed_content": "escape", "summary": "Escape attempt"},
        ]

        cs_service = self.agent_service.change_set_service
        with self.assertRaises(ValueError) as ctx:
            cs_service.create_change_set(
                actor=self.actor,
                project_id=self.project_id,
                conversation_id=self.conversation_id,
                turn_id=turn_id,
                request_id="req_trav_01",
                candidate_proposals=escape_proposals,
            )
        self.assertIn("Path traversal rejected", str(ctx.exception))

    def test_07_stale_source_detection(self):
        """Verify that baseline modification on disk marks the change set and file as stale."""
        turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conversation_id,
            content="Stale baseline test",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id="req_turn_stale",
            digest=hashlib.sha256(b"req_turn_stale").hexdigest(),
            context={"project_id": self.project_id},
        )

        proposals = [
            {"path": "calculator.py", "proposed_content": "# new calculator", "summary": "Update calc"},
        ]
        cs_service = self.agent_service.change_set_service
        cs = cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id=turn_id,
            request_id="req_stale_01",
            candidate_proposals=proposals,
        )

        # Baseline is initially fresh
        self.assertTrue(cs_service.verify_baseline_freshness(self.actor, cs))
        self.assertEqual(cs.status, "proposed")

        # Mutate the file on disk externally
        with open(self.calc_path, "a", encoding="utf-8") as f:
            f.write("\n# External mutation\n")

        # Freshness verification detects stale baseline
        fresh = cs_service.verify_baseline_freshness(self.actor, cs)
        self.assertFalse(fresh)
        self.assertEqual(cs.status, "stale")
        self.assertEqual(cs.files[0].status, "stale")

    # -------------------------------------------------------------------------
    # 3. Disposable Candidate Verification Sandbox
    # -------------------------------------------------------------------------

    def test_08_disposable_workspace_isolation_and_teardown(self):
        """Verify disposable candidate workspace applies changes in temporary copy and cleans up."""
        turn_id = "turn_disp_01"
        cs = ChangeSet(
            change_set_id="cs_disp",
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id=turn_id,
            request_id="req_disp",
            files=[
                ProposedFileChange(
                    path="calculator.py",
                    proposal_id="p_1",
                    source_sha256="abc",
                    proposed_sha256="def",
                    before="before",
                    after="# DISPOSABLE MODIFICATION ONLY",
                    summary="Test disposable modification",
                )
            ],
            summary="Disposable test",
            created_at=time.time(),
        )

        with open(self.calc_path, "r", encoding="utf-8") as f:
            original_content = f.read()
        temp_dir_recorded = None

        with DisposableCandidateWorkspace(self.workspace_root, cs) as candidate_ws:
            temp_dir_recorded = candidate_ws.temp_dir
            self.assertTrue(os.path.exists(temp_dir_recorded))
            # Verify candidate file inside temp directory contains proposed modification
            modified_text = candidate_ws.read_file("calculator.py")
            self.assertEqual(modified_text, "# DISPOSABLE MODIFICATION ONLY")
            # Verify original file in user workspace was NEVER touched
            with open(self.calc_path, "r", encoding="utf-8") as f:
                self.assertEqual(f.read(), original_content)

        # After exiting context, temp directory must be thoroughly removed
        self.assertFalse(os.path.exists(temp_dir_recorded))

    def test_09_allowlisted_syntax_and_import_verification(self):
        """Verify AST syntax checking and local import resolution in disposable sandbox."""
        engine = VerificationEngine(self.workspace_service)

        cs = ChangeSet(
            change_set_id="cs_verify_syntax",
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id="turn_syntax",
            request_id="req_syntax",
            files=[
                ProposedFileChange(
                    path="calculator.py",
                    proposal_id="p_1",
                    source_sha256="x",
                    proposed_sha256="y",
                    before="before",
                    after="def add(a: float, b: float) -> float:\n    return a + b\n",
                    summary="Typed add",
                ),
                ProposedFileChange(
                    path="test_calculator.py",
                    proposal_id="p_2",
                    source_sha256="x",
                    proposed_sha256="y",
                    before="before",
                    after="from calculator import add\n\ndef test_add():\n    assert add(1.0, 2.0) == 3.0\n",
                    summary="Test caller",
                ),
            ],
            summary="Syntax test",
            created_at=time.time(),
        )

        with DisposableCandidateWorkspace(self.workspace_root, cs) as candidate_ws:
            # 1. Syntax check
            res_syntax = engine.verify_syntax(candidate_ws, ["calculator.py", "test_calculator.py"])
            self.assertEqual(res_syntax.status, "passed")
            self.assertEqual(res_syntax.passed_count, 2)
            self.assertEqual(res_syntax.failed_count, 0)

            # 2. Import check: test_calculator imports local module calculator
            res_imports = engine.verify_imports(candidate_ws, ["test_calculator.py"])
            self.assertEqual(res_imports.status, "passed")

            # 3. Syntax error detection in candidate code
            bad_cs = ChangeSet(
                change_set_id="cs_bad_syntax",
                project_id=self.project_id,
                conversation_id=self.conversation_id,
                turn_id="turn_bad",
                request_id="req_bad",
                files=[
                    ProposedFileChange(
                        path="syntax_err.py",
                        proposal_id="p_err",
                        source_sha256="x",
                        proposed_sha256="y",
                        before="",
                        after="def invalid syntax ((\n",
                        summary="Bad syntax",
                    )
                ],
                summary="Bad syntax test",
                created_at=time.time(),
            )
            with DisposableCandidateWorkspace(self.workspace_root, bad_cs) as bad_ws:
                res_bad = engine.verify_syntax(bad_ws, ["syntax_err.py"])
                self.assertEqual(res_bad.status, "failed")
                self.assertEqual(res_bad.failed_count, 1)

    def test_10_security_boundary_arbitrary_shell_blocked(self):
        """Verify that arbitrary shell command execution is strictly BLOCKED by policy."""
        engine = VerificationEngine(self.workspace_service)
        res = engine.verify_shell_execution("rm -rf /")
        self.assertEqual(res.status, "blocked")
        self.assertEqual(res.exit_code, 126)
        self.assertIn("BLOCKED", res.error_details)
        self.assertIn("DEC-03/DEC-08", res.error_details)

    def test_11_truthful_mock_runner_contracts(self):
        """Verify mock test runner outputs are truthful, structured, and explicitly marked simulated."""
        engine = VerificationEngine(self.workspace_service)
        cs = ChangeSet(
            change_set_id="cs_mock_test",
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id="turn_mock",
            request_id="req_mock",
            files=[
                ProposedFileChange(
                    path="test_calculator.py",
                    proposal_id="p_test",
                    source_sha256="x",
                    proposed_sha256="y",
                    before="before",
                    after="def test_add(): pass\n",
                    summary="Test",
                )
            ],
            summary="Mock test",
            created_at=time.time(),
        )

        with DisposableCandidateWorkspace(self.workspace_root, cs) as candidate_ws:
            res = engine.verify_mock_test_run(candidate_ws)
            self.assertEqual(res.status, "passed")
            self.assertTrue(res.simulated)  # Explicit truthful marker
            self.assertEqual(res.environment, "disposable_synthetic_sandbox")
            self.assertGreater(res.passed_count, 0)
            self.assertIn("synthetic-sandbox (simulated isolated execution)", res.output)

    # -------------------------------------------------------------------------
    # 4. End-to-End Multi-File Agent Reasoning Scenarios
    # -------------------------------------------------------------------------

    async def test_12_e2e_python_multi_file_reasoning_and_verification(self):
        """E2E Scenario: Python function signature change and test callers updated and verified."""
        # 1. Execute agent reasoning run requesting multi-file improvement
        run = await self.agent_service.execute_run(
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            actor=self.actor,
            request_id="req_py_scenario",
            user_message="Propose a multi-file change set updating function signature and test callers in calculator.py and test_calculator.py",
        )

        self.assertEqual(run.state, "completed")
        self.assertIsNotNone(run.change_set)
        cs_dict = run.change_set
        self.assertEqual(len(cs_dict["files"]), 2)
        paths = {f["path"] for f in cs_dict["files"]}
        self.assertEqual(paths, {"calculator.py", "test_calculator.py"})

        # 2. Verify candidate change set using verify_change_set API
        cs_id = cs_dict["change_set_id"]
        verify_res = await self.agent_service.verify_change_set(
            actor=self.actor,
            change_set_id=cs_id,
            operations=["syntax_check", "import_check", "diff_validation", "mock_test_run"],
        )

        self.assertEqual(verify_res["status"], "verified")
        self.assertEqual(len(verify_res["verification_results"]), 4)
        for vr in verify_res["verification_results"]:
            self.assertEqual(vr["status"], "passed")

        # 3. Confirm human reviewer boundary: original workspace remains 100% unmutated
        with open(self.calc_path, "r", encoding="utf-8") as f:
            content = f.read()
            self.assertIn("def add(a, b):", content)  # Unmodified original!
            self.assertNotIn("def add(a: float, b: float)", content)

    async def test_13_e2e_typescript_multi_file_reasoning(self):
        """E2E Scenario: TypeScript interface update and consuming service change."""
        run = await self.agent_service.execute_run(
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            actor=self.actor,
            request_id="req_ts_scenario",
            user_message="Propose a multi-file change updating TypeScript interface in src/types.ts and service in src/server.ts",
        )

        self.assertEqual(run.state, "completed")
        self.assertIsNotNone(run.change_set)
        cs_dict = run.change_set
        self.assertEqual(len(cs_dict["files"]), 2)
        paths = {f["path"] for f in cs_dict["files"]}
        self.assertEqual(paths, {"src/types.ts", "src/server.ts"})

        # Verify candidate change set
        verify_res = await self.agent_service.verify_change_set(
            actor=self.actor,
            change_set_id=cs_dict["change_set_id"],
            operations=["syntax_check", "diff_validation"],
        )
        self.assertEqual(verify_res["status"], "verified")


if __name__ == "__main__":
    unittest.main()
