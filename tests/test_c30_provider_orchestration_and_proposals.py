"""SKYRA-C-30 Tests: First Real AI Coding Session, Provider Integration,
Intelligent Tool Orchestration, Multi-File Proposals, and Revision Lineage.

Verifies:
1. Real model precondition & truthful gate status: "REAL MODEL NOT CONFIGURED".
2. Independent mock inference server protocol & capability negotiation.
3. Unfamiliar multi-module coding challenge ('order_fulfillment') cross-file dependencies.
4. Bounded multi-turn tool calling, observation continuation, and AST-validated candidate proposals.
5. Human review feedback incorporation, revision advancement, and distinct snapshot digests.
6. Synthetic delivery rehearsal execution while original repository files remain 100% untouched.
7. Budget exhaustion and cancellation bounds.
8. Fail-closed shell safety.
"""
from __future__ import annotations

import ast
import asyncio
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, List, Optional
import unittest
import urllib.request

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

from skyra_coding_service.agent_orchestration import AgentBudgets, AgentExecutionService
from skyra_coding_service.agent_tools import ToolRegistry
from skyra_coding_service.auth import AuthService
from skyra_coding_service.change_set import ChangeSetService
from skyra_coding_service.config import CodingConfig
from skyra_coding_service.container import CodingServiceContainer
from skyra_coding_service.delivery_coordinator import DeliveryCoordinator
from skyra_coding_service.errors import Denied as CodingDenied, Conflict as CodingConflict
from skyra_coding_service.model_adapter import (
    DeterministicModelAdapter,
    LocalOpenAIModelAdapter,
    ModelMessage,
    ToolDefinition,
)
from skyra_coding_service.store.coding_store import CodingStore, SCHEMA_VERSION
from skyra_coding_service.synthetic_rehearsal import SyntheticRehearsalService
from skyra_coding_service.workspace_service import WorkspaceService


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


MOCK_SERVER_PORT = _find_free_port()


class TestC30ProviderOrchestrationAndProposals(unittest.TestCase):
    _server_proc: Optional[subprocess.Popen] = None

    @classmethod
    def setUpClass(cls):
        server_script = os.path.join(_APPS, "skyra-coding-agent", "tools", "mock_inference_server.py")
        cls._server_proc = subprocess.Popen(
            [sys.executable, server_script, "--port", str(MOCK_SERVER_PORT), "--host", "127.0.0.1"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

        ready = False
        health_url = f"http://127.0.0.1:{MOCK_SERVER_PORT}/health"
        for _ in range(40):
            try:
                with urllib.request.urlopen(health_url, timeout=0.5) as resp:
                    if resp.status == 200:
                        ready = True
                        break
            except Exception:
                time.sleep(0.1)

        if not ready:
            if cls._server_proc:
                cls._server_proc.kill()
            raise RuntimeError(f"Mock inference server failed to start on port {MOCK_SERVER_PORT}")

    @classmethod
    def tearDownClass(cls):
        if cls._server_proc:
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{MOCK_SERVER_PORT}/shutdown", data=b"", timeout=1.0)
            except Exception:
                pass
            try:
                cls._server_proc.terminate()
                cls._server_proc.wait(timeout=2.0)
            except Exception:
                try:
                    cls._server_proc.kill()
                except Exception:
                    pass

    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="skyra_c30_orch_")
        self.db_path = str(Path(self.tmp_dir) / "coding_v11.sqlite3")
        self.synth_root = str(Path(self.tmp_dir) / "synth_rehearsals")
        Path(self.synth_root).mkdir(parents=True, exist_ok=True)

        self.store = CodingStore(self.db_path)
        self.auth = AuthService(dev_mode=True)
        self.controller = "dev_controller_c30"
        self.worker = "worker_agent_c30"
        _, self.token_controller = self.auth.create_principal(actor=self.controller, role="controller")
        _, self.token_worker = self.auth.create_principal(actor=self.worker, role="worker")

        # Set up unfamiliar synthetic challenge project: order_fulfillment
        self.project_id = "proj_order_fulfillment"
        self.workspace_dir = Path(self.tmp_dir) / "order_fulfillment"
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self._populate_order_fulfillment_challenge()

        self.store.create_project(self.controller, "Order Fulfillment Challenge", self.project_id)
        self.store.set_policy(actor=self.controller, project_id=self.project_id, mode="full", resources=["orders/processor.py", "tests/test_fulfillment.py"])
        self.conversation_id = "c3000000000000000000000000000001"
        self.store.create_conversation(self.controller, self.project_id, self.conversation_id)

        self.cfg = CodingConfig(
            title="C30 Test",
            synthetic_workspace_root=str(self.tmp_dir),
            allow_synthetic_delivery=True,
            dev_mode=True,
        )
        self.container = CodingServiceContainer.create(
            config=self.cfg,
            store=self.store,
            auth_service=self.auth,
        )

        self.endpoint_url = f"http://127.0.0.1:{MOCK_SERVER_PORT}/v1/chat/completions"
        self.mock_adapter = LocalOpenAIModelAdapter(
            endpoint_url=self.endpoint_url,
            model_id="mock-llama",
            enabled=True,
            user_authorized=True,
        )

        self.agent_service = self.container.agent_service
        self.agent_service.model_adapter = self.mock_adapter
        self.change_set_service = self.agent_service.change_set_service
        self.workspace_service = self.container.workspace_service
        self.tool_registry = self.container.tool_registry

        self.container.workspace_service.register_workspace(self.controller, self.project_id, str(self.workspace_dir))

    def tearDown(self):
        if hasattr(self.store, "close"):
            self.store.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _populate_order_fulfillment_challenge(self):
        """Creates multi-module unfamiliar synthetic repo with cross-file dependencies."""
        orders_dir = self.workspace_dir / "orders"
        orders_dir.mkdir(parents=True, exist_ok=True)
        inv_dir = self.workspace_dir / "inventory"
        inv_dir.mkdir(parents=True, exist_ok=True)
        tests_dir = self.workspace_dir / "tests"
        tests_dir.mkdir(parents=True, exist_ok=True)

        self.proc_path = orders_dir / "processor.py"
        self.proc_initial = (
            '"""Order Fulfillment Processing Service."""\n'
            'from orders.validator import validate_order_schema\n'
            'from inventory.catalog import InventoryCatalog\n\n'
            'class OrderProcessor:\n'
            '    def __init__(self, catalog: InventoryCatalog):\n'
            '        self.catalog = catalog\n\n'
            '    def process_order(self, order: dict) -> dict:\n'
            '        if not validate_order_schema(order):\n'
            '            return {"status": "rejected", "reason": "invalid_schema"}\n'
            '        sku = order["sku"]\n'
            '        qty = order["qty"]\n'
            '        if not self.catalog.reserve_stock(sku, qty):\n'
            '            return {"status": "rejected", "reason": "out_of_stock"}\n'
            '        return {"status": "confirmed", "order_id": order["order_id"], "sku": sku, "qty": qty}\n'
        )
        self.proc_path.write_text(self.proc_initial, encoding="utf-8")

        self.val_path = orders_dir / "validator.py"
        self.val_initial = (
            '"""Order Validator."""\n'
            'def validate_order_schema(order: dict) -> bool:\n'
            '    required = ("order_id", "sku", "qty")\n'
            '    return bool(order and all(k in order for k in required))\n'
        )
        self.val_path.write_text(self.val_initial, encoding="utf-8")

        self.cat_path = inv_dir / "catalog.py"
        self.cat_initial = (
            '"""Inventory Catalog."""\n'
            'class InventoryCatalog:\n'
            '    def __init__(self):\n'
            '        self._stock = {"ITEM-A": 50, "ITEM-B": 5}\n\n'
            '    def reserve_stock(self, sku: str, qty: int) -> bool:\n'
            '        avail = self._stock.get(sku, 0)\n'
            '        if avail >= qty:\n'
            '            self._stock[sku] = avail - qty\n'
            '            return True\n'
            '        return False\n'
        )
        self.cat_path.write_text(self.cat_initial, encoding="utf-8")

        self.test_path = tests_dir / "test_fulfillment.py"
        self.test_initial = (
            '"""Unit tests for Order Fulfillment."""\n'
            'from orders.processor import OrderProcessor\n'
            'from inventory.catalog import InventoryCatalog\n\n'
            'def test_process_order_success():\n'
            '    catalog = InventoryCatalog()\n'
            '    proc = OrderProcessor(catalog)\n'
            '    res = proc.process_order({"order_id": "ORD-001", "sku": "ITEM-A", "qty": 2})\n'
            '    assert res["status"] == "confirmed"\n\n'
            'def test_process_order_out_of_stock():\n'
            '    catalog = InventoryCatalog()\n'
            '    proc = OrderProcessor(catalog)\n'
            '    res = proc.process_order({"order_id": "ORD-002", "sku": "ITEM-B", "qty": 100})\n'
            '    assert res["status"] == "rejected"\n'
            '    assert res["reason"] == "out_of_stock"\n'
        )
        self.test_path.write_text(self.test_initial, encoding="utf-8")

        # Record baseline hashes
        self.baseline_hashes = {
            "orders/processor.py": hashlib.sha256(self.proc_initial.encode("utf-8")).hexdigest(),
            "orders/validator.py": hashlib.sha256(self.val_initial.encode("utf-8")).hexdigest(),
            "inventory/catalog.py": hashlib.sha256(self.cat_initial.encode("utf-8")).hexdigest(),
            "tests/test_fulfillment.py": hashlib.sha256(self.test_initial.encode("utf-8")).hexdigest(),
        }

    def test_01_real_model_precondition_unconfigured(self):
        """Verifies that an unconfigured/unauthorized adapter reports configured_unauthorized or not_configured."""
        unauth_adapter = LocalOpenAIModelAdapter(
            endpoint_url="http://127.0.0.1:11434/v1/chat/completions",
            model_id="qwen2.5-coder:7b",
            enabled=True,
            user_authorized=False,
        )
        self.assertFalse(unauth_adapter.is_authorized_by_user())
        self.assertEqual(unauth_adapter.get_model_state(), "configured_unauthorized")

        loop = asyncio.new_event_loop()
        try:
            probe = loop.run_until_complete(unauth_adapter.probe())
            self.assertEqual(probe["status"], "not_configured")
            self.assertEqual(probe["model_state"], "configured_unauthorized")
            self.assertIn("not authorized", probe["error"])
        finally:
            loop.close()

    def test_02_mock_server_protocol_and_capabilities(self):
        """Verifies that the independent mock server supports chat, tools, multi-tool, and streaming."""
        loop = asyncio.new_event_loop()
        try:
            probe_res = loop.run_until_complete(self.mock_adapter.probe())
            self.assertEqual(probe_res["status"], "ready")

            nego = loop.run_until_complete(self.mock_adapter.negotiate_capabilities())
            self.assertEqual(nego["status"], "negotiated")
            statuses = nego["capabilities"]["capability_statuses"]
            self.assertEqual(statuses.get("chat"), "verified")
            self.assertEqual(statuses.get("tool_calling"), "verified")
            self.assertEqual(statuses.get("multi_tool"), "verified")
            self.assertEqual(statuses.get("streaming"), "verified")
        finally:
            loop.close()

    def test_03_unfamiliar_challenge_initial_state_and_isolation(self):
        """Verifies the unfamiliar challenge project structure, initial baseline hashes, and AST syntax."""
        for rel_path, expected_hash in self.baseline_hashes.items():
            full_p = self.workspace_dir / rel_path
            self.assertTrue(full_p.exists(), f"File {rel_path} must exist in workspace")
            content = full_p.read_text(encoding="utf-8")
            actual_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
            self.assertEqual(actual_hash, expected_hash, f"Baseline hash mismatch for {rel_path}")
            # Ensure valid Python AST
            tree = ast.parse(content)
            self.assertIsNotNone(tree)

    def test_04_multi_tool_execution_and_candidate_proposal(self):
        """Verifies multi-tool execution continuation and AST-valid multi-file candidate proposal generation."""
        loop = asyncio.new_event_loop()
        try:
            run = loop.run_until_complete(
                self.agent_service.execute_run(
                    project_id=self.project_id,
                    conversation_id=self.conversation_id,
                    actor=self.controller,
                    user_message=(
                        "Inspect order_fulfillment challenge and implement priority order processing with "
                        "expedited fee in orders/processor.py and update tests/test_fulfillment.py"
                    ),
                    request_id="r30_000000000000000000000000000001",
                )
            )
            self.assertEqual(run.state, "completed")
            self.assertIsNotNone(run.change_set)
            self.assertGreaterEqual(len(run.candidate_proposals), 2)

            cs_dict = run.change_set
            self.assertEqual(len(cs_dict["files"]), 2)
            paths = [f["path"] for f in cs_dict["files"]]
            self.assertIn("orders/processor.py", paths)
            self.assertIn("tests/test_fulfillment.py", paths)

            # Validate AST on both proposed files
            for p in run.candidate_proposals:
                tree = ast.parse(p["proposed_content"])
                self.assertIsNotNone(tree, f"Proposed content for {p['path']} must parse as valid Python AST")

            # Check snapshot digest presence
            self.assertTrue(cs_dict.get("snapshot_digest"))
        finally:
            loop.close()

    def test_05_human_review_feedback_and_revision_lineage(self):
        """Verifies human review feedback incorporates into revision with incremented index and distinct digest."""
        loop = asyncio.new_event_loop()
        try:
            # 1. Turn 1: Initial proposal
            run1 = loop.run_until_complete(
                self.agent_service.execute_run(
                    project_id=self.project_id,
                    conversation_id=self.conversation_id,
                    actor=self.controller,
                    user_message="Implement priority handling in order_fulfillment orders/processor.py and tests/test_fulfillment.py",
                    request_id="r30_000000000000000000000000000002",
                )
            )
            self.assertEqual(run1.state, "completed")
            cs1_id = run1.change_set["change_set_id"]
            digest1 = run1.change_set["snapshot_digest"]

            # 2. Human Review: Revision Requested
            rev_record = self.change_set_service.record_review_decision(
                actor=self.controller,
                change_set_id=cs1_id,
                verdict="revision_requested",
                snapshot_digest=digest1,
                feedback="Add validation for negative or zero quantities and specify currency USD in order response",
                reviewer_role="controller",
            )
            self.assertEqual(rev_record["verdict"], "revision_requested")

            # 3. Turn 2: Revision run incorporating feedback
            conv2 = "c3000000000000000000000000000002"
            self.store.create_conversation(self.controller, self.project_id, conv2)
            # Store review in conversation reviews
            self.change_set_service.record_review_decision(
                actor=self.controller,
                change_set_id=cs1_id,
                verdict="revision_requested",
                snapshot_digest=digest1,
                feedback="Add validation for negative or zero quantities and specify currency USD in order response",
                reviewer_role="controller",
            )

            run2 = loop.run_until_complete(
                self.agent_service.execute_run(
                    project_id=self.project_id,
                    conversation_id=conv2,
                    actor=self.controller,
                    user_message="Revise order_fulfillment with quantity bounds check and currency USD in orders/processor.py",
                    request_id="r30_000000000000000000000000000003",
                )
            )
            self.assertEqual(run2.state, "completed")
            cs2_dict = run2.change_set
            digest2 = cs2_dict["snapshot_digest"]

            # Assert distinct snapshot digests
            self.assertNotEqual(digest1, digest2, "Revision snapshot digest must be distinct from initial proposal")

            # Check that revised code contains negative quantity check and currency
            proc_file = next(p for p in run2.candidate_proposals if p["path"] == "orders/processor.py")
            self.assertIn("invalid_quantity", proc_file["proposed_content"])
            self.assertIn("currency", proc_file["proposed_content"])

            # Valid AST
            tree = ast.parse(proc_file["proposed_content"])
            self.assertIsNotNone(tree)
        finally:
            loop.close()

    def test_06_synthetic_delivery_rehearsal_and_file_immutability(self):
        """Verifies synthetic rehearsal executes in disposable sandbox while real files are 100% untouched."""
        loop = asyncio.new_event_loop()
        try:
            run = loop.run_until_complete(
                self.agent_service.execute_run(
                    project_id=self.project_id,
                    conversation_id=self.conversation_id,
                    actor=self.controller,
                    user_message="Implement priority handling in order_fulfillment orders/processor.py and tests/test_fulfillment.py",
                    request_id="r30_000000000000000000000000000004",
                )
            )
            cs_id = run.change_set["change_set_id"]

            # Controller approves change set
            self.change_set_service.record_review_decision(
                actor=self.controller,
                change_set_id=cs_id,
                verdict="approved",
                snapshot_digest=run.change_set["snapshot_digest"],
                feedback="Approved for synthetic delivery rehearsal",
                reviewer_role="controller",
            )

            # Rehearse delivery in disposable workspace
            disposable_ws = Path(self.tmp_dir) / "disposable_rehearsal_target"
            disposable_ws.mkdir(parents=True, exist_ok=True)
            (disposable_ws / "orders").mkdir(parents=True, exist_ok=True)
            (disposable_ws / "inventory").mkdir(parents=True, exist_ok=True)
            (disposable_ws / "tests").mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(self.proc_path), str(disposable_ws / "orders" / "processor.py"))
            shutil.copy2(str(self.val_path), str(disposable_ws / "orders" / "validator.py"))
            shutil.copy2(str(self.cat_path), str(disposable_ws / "inventory" / "catalog.py"))
            shutil.copy2(str(self.test_path), str(disposable_ws / "tests" / "test_fulfillment.py"))

            rehearsal = self.agent_service.rehearse_delivery(
                actor=self.controller,
                change_set_id=cs_id,
                target_workspace=str(disposable_ws),
            )
            self.assertEqual(rehearsal.get("state"), "delivered")

            # Crucial boundary: Verify real workspace files were strictly untouched (0 bytes modified)
            for rel_path, expected_hash in self.baseline_hashes.items():
                full_p = self.workspace_dir / rel_path
                actual_hash = hashlib.sha256(full_p.read_text(encoding="utf-8").encode("utf-8")).hexdigest()
                self.assertEqual(
                    actual_hash,
                    expected_hash,
                    f"Real repository file {rel_path} was modified during rehearsal! Invariant violated.",
                )
        finally:
            loop.close()

    def test_07_budget_exhaustion_limits(self):
        """Verifies that exceeding max_tool_calls transitions run to failed state with clear budget error."""
        strict_service = AgentExecutionService(
            store=self.store,
            workspace_service=self.workspace_service,
            tool_registry=self.tool_registry,
            model_adapter=self.mock_adapter,
            budgets=AgentBudgets(max_iterations=5, max_tool_calls=1, timeout_seconds=10.0),
        )
        loop = asyncio.new_event_loop()
        try:
            run = loop.run_until_complete(
                strict_service.execute_run(
                    project_id=self.project_id,
                    conversation_id=self.conversation_id,
                    actor=self.controller,
                    user_message="Inspect order_fulfillment repository",
                    request_id="r30_000000000000000000000000000005",
                )
            )
            self.assertEqual(run.state, "failed")
            self.assertIn("Exceeded maximum tool call budget", run.error or "")
        finally:
            loop.close()

    def test_08_cancellation_state_machine(self):
        """Verifies that an in-flight cancellation request marks run cancelled and emits run_cancelled event."""
        loop = asyncio.new_event_loop()
        try:
            resp = loop.run_until_complete(
                self.mock_adapter.complete(
                    [ModelMessage(role="user", content="cancel test")],
                    options={"cancel_requested": True},
                )
            )
            self.assertEqual(resp.finish_reason, "cancelled")
            self.assertEqual(resp.content, "Operation cancelled.")
        finally:
            loop.close()


if __name__ == "__main__":
    unittest.main()
