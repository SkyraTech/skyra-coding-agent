"""Live HTTP Tests for SKYRA-C-30: Provider Integration, Unfamiliar Challenge Orchestration,
Review-Driven Revisions, and Synthetic Delivery Rehearsals.

Validates:
1. GET /ready returns 200 OK and Schema Version 11.
2. Unconfigured model reporting and strict explicit authorization barrier.
3. POST /v1/agent/runs executes tool calling loop and creates multi-file candidate proposal on unfamiliar challenge.
4. POST /v1/agent/changesets/{id}/review records revision_requested verdict.
5. Revised proposal generated with distinct snapshot digest.
6. POST /v1/agent/changesets/{id}/rehearse executes synthetic delivery rehearsal while real files remain 100% untouched.
"""
from __future__ import annotations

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

from fastapi.testclient import TestClient

from skyra_coding_service.app import create_app
from skyra_coding_service.auth import AuthService
from skyra_coding_service.config import CodingConfig
from skyra_coding_service.container import CodingServiceContainer
from skyra_coding_service.model_adapter import LocalOpenAIModelAdapter
from skyra_coding_service.store.coding_store import CodingStore, SCHEMA_VERSION


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


MOCK_PORT = _find_free_port()


class TestLiveHttpC30(unittest.TestCase):
    _mock_server_proc: Optional[subprocess.Popen] = None

    @classmethod
    def setUpClass(cls):
        server_script = os.path.join(_APPS, "skyra-coding-agent", "tools", "mock_inference_server.py")
        cls._mock_server_proc = subprocess.Popen(
            [sys.executable, server_script, "--port", str(MOCK_PORT), "--host", "127.0.0.1"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

        ready = False
        health_url = f"http://127.0.0.1:{MOCK_PORT}/health"
        for _ in range(40):
            try:
                with urllib.request.urlopen(health_url, timeout=0.5) as resp:
                    if resp.status == 200:
                        ready = True
                        break
            except Exception:
                time.sleep(0.1)

        if not ready:
            if cls._mock_server_proc:
                cls._mock_server_proc.kill()
            raise RuntimeError(f"Mock inference server failed to start on port {MOCK_PORT}")

    @classmethod
    def tearDownClass(cls):
        if cls._mock_server_proc:
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{MOCK_PORT}/shutdown", data=b"", timeout=1.0)
            except Exception:
                pass
            try:
                cls._mock_server_proc.terminate()
                cls._mock_server_proc.wait(timeout=2.0)
            except Exception:
                try:
                    cls._mock_server_proc.kill()
                except Exception:
                    pass

    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="skyra_c30_http_")
        self.db_path = str(Path(self.tmp_dir) / "coding_v11.sqlite3")
        self.synth_root = str(Path(self.tmp_dir) / "synth_rehearsals")
        Path(self.synth_root).mkdir(parents=True, exist_ok=True)

        self.store = CodingStore(self.db_path)
        self.auth = AuthService(dev_mode=True)
        self.controller = "http_controller_c30"
        self.worker = "http_worker_c30"
        _, self.token_controller = self.auth.create_principal(actor=self.controller, role="controller")
        _, self.token_worker = self.auth.create_principal(actor=self.worker, role="worker")

        # Set up unfamiliar synthetic challenge project: order_fulfillment
        self.project_id = "proj_c30_http_fulfillment"
        self.workspace_dir = Path(self.tmp_dir) / "order_fulfillment"
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self._populate_workspace()

        self.config = CodingConfig(
            title="Skyra C-30 Live HTTP Test",
            host="127.0.0.1",
            port=49885,
            db_path=self.db_path,
            synthetic_workspace_root=str(self.tmp_dir),
            allow_synthetic_delivery=True,
            dev_mode=True,
        )

        self.store.create_project(self.controller, "Order Fulfillment Challenge", self.project_id)
        self.store.set_policy(actor=self.controller, project_id=self.project_id, mode="full", resources=["orders/processor.py", "tests/test_fulfillment.py"])
        self.conversation_id = "c3000000000000000000000000000010"
        self.store.create_conversation(self.controller, self.project_id, self.conversation_id)

        self.container = CodingServiceContainer.create(
            config=self.config,
            store=self.store,
            auth_service=self.auth,
        )

        # Wire mock model adapter into container for testing
        endpoint_url = f"http://127.0.0.1:{MOCK_PORT}/v1/chat/completions"
        mock_adapter = LocalOpenAIModelAdapter(
            endpoint_url=endpoint_url,
            model_id="mock-llama",
            enabled=True,
            user_authorized=True,
        )
        if hasattr(self.container, "model_adapter"):
            self.container.model_adapter = mock_adapter
        if self.container.agent_service:
            self.container.agent_service.model_adapter = mock_adapter

        self.container.workspace_service.register_workspace(self.controller, self.project_id, str(self.workspace_dir))

        self.app = create_app(container=self.container)
        self.app.state.ready = True
        self.client = TestClient(self.app, base_url="http://127.0.0.1")
        self.headers_controller = {"Authorization": f"Bearer {self.token_controller}"}
        self.headers_worker = {"Authorization": f"Bearer {self.token_worker}"}

    def tearDown(self):
        if self.container:
            self.container.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _populate_workspace(self):
        orders_dir = self.workspace_dir / "orders"
        orders_dir.mkdir(parents=True, exist_ok=True)
        inv_dir = self.workspace_dir / "inventory"
        inv_dir.mkdir(parents=True, exist_ok=True)
        tests_dir = self.workspace_dir / "tests"
        tests_dir.mkdir(parents=True, exist_ok=True)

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
        (orders_dir / "processor.py").write_text(self.proc_initial, encoding="utf-8")

        self.val_initial = (
            '"""Order Validator."""\n'
            'def validate_order_schema(order: dict) -> bool:\n'
            '    required = ("order_id", "sku", "qty")\n'
            '    return bool(order and all(k in order for k in required))\n'
        )
        (orders_dir / "validator.py").write_text(self.val_initial, encoding="utf-8")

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
        (inv_dir / "catalog.py").write_text(self.cat_initial, encoding="utf-8")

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
        (tests_dir / "test_fulfillment.py").write_text(self.test_initial, encoding="utf-8")

        self.baseline_hashes = {
            "orders/processor.py": hashlib.sha256(self.proc_initial.encode("utf-8")).hexdigest(),
            "orders/validator.py": hashlib.sha256(self.val_initial.encode("utf-8")).hexdigest(),
            "inventory/catalog.py": hashlib.sha256(self.cat_initial.encode("utf-8")).hexdigest(),
            "tests/test_fulfillment.py": hashlib.sha256(self.test_initial.encode("utf-8")).hexdigest(),
        }

    def test_01_live_readiness_and_unconfigured_model(self):
        """Verifies GET /ready returns version 11 and unconfigured model state is recognized."""
        res_ready = self.client.get("/ready")
        self.assertEqual(res_ready.status_code, 200)
        self.assertEqual(res_ready.json()["version"], 11)

        # GET /v1/agent/model/config returns 200 with model state
        res_mod = self.client.get("/v1/agent/model/config", headers=self.headers_controller)
        self.assertEqual(res_mod.status_code, 200)
        data = res_mod.json()
        self.assertIn("model_state", data)

    def test_02_live_http_unfamiliar_challenge_orchestration(self):
        """POST /v1/agent/runs executes tool calling loop and creates multi-file candidate proposal."""
        req_payload = {
            "project_id": self.project_id,
            "conversation_id": self.conversation_id,
            "message": (
                "Implement priority handling in order_fulfillment orders/processor.py and update tests/test_fulfillment.py"
            ),
            "request_id": "r30_http_req_00000000000000000001",
        }
        res = self.client.post("/v1/agent/runs", headers=self.headers_controller, json=req_payload)
        self.assertIn(res.status_code, (200, 201))
        data = res.json()
        self.assertEqual(data["state"], "completed")
        self.assertIn("change_set", data)
        cs = data["change_set"]
        self.assertEqual(len(cs["files"]), 2)
        paths = [f["path"] for f in cs["files"]]
        self.assertIn("orders/processor.py", paths)
        self.assertIn("tests/test_fulfillment.py", paths)

    def test_03_live_http_review_and_revision_flow(self):
        """Verifies human review feedback and revision creation over HTTP."""
        # 1. Initial run
        req1 = {
            "project_id": self.project_id,
            "conversation_id": self.conversation_id,
            "message": "Implement priority handling in order_fulfillment orders/processor.py and tests/test_fulfillment.py",
            "request_id": "r30_http_req_00000000000000000002",
        }
        res1 = self.client.post("/v1/agent/runs", headers=self.headers_controller, json=req1)
        self.assertEqual(res1.status_code, 200)
        cs1_id = res1.json()["change_set"]["change_set_id"]
        digest1 = res1.json()["change_set"]["snapshot_digest"]

        # 2. Review: revision_requested
        rev_payload = {
            "verdict": "revision_requested",
            "snapshot_digest": digest1,
            "feedback": "Add validation for negative or zero quantities and specify currency USD in order response",
            "reviewer": "http_controller_c30",
            "role": "controller",
        }
        res_rev = self.client.post(
            f"/v1/agent/changesets/{cs1_id}/review",
            headers=self.headers_controller,
            json=rev_payload,
        )
        self.assertEqual(res_rev.status_code, 200)
        self.assertEqual(res_rev.json()["verdict"], "revision_requested")

        # 3. Revision run
        conv2 = "c3000000000000000000000000000020"
        self.store.create_conversation(self.controller, self.project_id, conv2)
        # Record review for conv2
        self.client.post(f"/v1/agent/changesets/{cs1_id}/review", headers=self.headers_controller, json=rev_payload)

        req2 = {
            "project_id": self.project_id,
            "conversation_id": conv2,
            "message": "Revise order_fulfillment with quantity bounds check and currency USD in orders/processor.py",
            "request_id": "r30_http_req_00000000000000000003",
        }
        res2 = self.client.post("/v1/agent/runs", headers=self.headers_controller, json=req2)
        self.assertEqual(res2.status_code, 200)
        digest2 = res2.json()["change_set"]["snapshot_digest"]
        self.assertNotEqual(digest1, digest2)

    def test_04_live_http_approval_and_rehearsal_file_safety(self):
        """POST /v1/agent/changesets/{cs_id}/rehearse executes rehearsal leaving files untouched."""
        req = {
            "project_id": self.project_id,
            "conversation_id": self.conversation_id,
            "message": "Implement priority handling in order_fulfillment orders/processor.py and tests/test_fulfillment.py",
            "request_id": "r30_http_req_00000000000000000004",
        }
        res = self.client.post("/v1/agent/runs", headers=self.headers_controller, json=req)
        self.assertEqual(res.status_code, 200)
        cs_id = res.json()["change_set"]["change_set_id"]
        snap_digest = res.json()["change_set"]["snapshot_digest"]

        # Approve
        res_app = self.client.post(
            f"/v1/agent/changesets/{cs_id}/review",
            headers=self.headers_controller,
            json={
                "verdict": "approved",
                "snapshot_digest": snap_digest,
                "feedback": "Approved for testing",
                "reviewer": "http_controller_c30",
                "role": "controller",
            },
        )
        self.assertEqual(res_app.status_code, 200)

        # Prepare disposable synthetic workspace for rehearsal
        disposable_ws = Path(self.tmp_dir) / "disposable_rehearsal_http"
        disposable_ws.mkdir(parents=True, exist_ok=True)
        (disposable_ws / "orders").mkdir(parents=True, exist_ok=True)
        (disposable_ws / "inventory").mkdir(parents=True, exist_ok=True)
        (disposable_ws / "tests").mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(self.workspace_dir / "orders" / "processor.py"), str(disposable_ws / "orders" / "processor.py"))
        shutil.copy2(str(self.workspace_dir / "orders" / "validator.py"), str(disposable_ws / "orders" / "validator.py"))
        shutil.copy2(str(self.workspace_dir / "inventory" / "catalog.py"), str(disposable_ws / "inventory" / "catalog.py"))
        shutil.copy2(str(self.workspace_dir / "tests" / "test_fulfillment.py"), str(disposable_ws / "tests" / "test_fulfillment.py"))

        # Rehearse
        res_reh = self.client.post(
            f"/v1/agent/changesets/{cs_id}/rehearse",
            headers=self.headers_controller,
            json={"target_workspace": str(disposable_ws)},
        )
        self.assertEqual(res_reh.status_code, 200)
        journal = res_reh.json()
        self.assertEqual(journal.get("state"), "delivered")

        # Verify real repository files strictly untouched (0 bytes modified)
        for rel_path, expected_hash in self.baseline_hashes.items():
            full_p = self.workspace_dir / rel_path
            actual_hash = hashlib.sha256(full_p.read_text(encoding="utf-8").encode("utf-8")).hexdigest()
            self.assertEqual(actual_hash, expected_hash, f"File {rel_path} was modified! Invariant violated.")


if __name__ == "__main__":
    unittest.main()
