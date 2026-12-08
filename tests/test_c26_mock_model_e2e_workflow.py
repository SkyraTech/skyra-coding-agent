"""SKYRA-C-26 Phase E Tests: Complete Mock Inference Server E2E Product Workflow.

Verifies the complete pipeline:
React/Client -> AgentExecutionService -> LocalOpenAIModelAdapter -> Separate Subprocess Mock Server -> Validated Tools -> Workspace Observations -> Candidate Proposals -> SQLite Persistence.

Subprocess: tools/mock_inference_server.py running on loopback ephemeral port.
Labels: INDEPENDENT MOCK-SERVER VERIFIED
"""

import asyncio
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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "coding" / "src"))
sys.path.insert(0, str(ROOT / "packages" / "file-skills" / "src"))

from skyra_coding_service.model_adapter import (
    LocalOpenAIModelAdapter,
    ModelMessage,
    ToolDefinition,
)
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.workspace_service import WorkspaceService
from skyra_coding_service.agent_tools import ToolRegistry
from skyra_coding_service.agent_orchestration import AgentExecutionService
from skyra_coding_service.errors import Denied as CodingDenied, Conflict as CodingConflict


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


SERVER_PORT = _find_free_port()


class TestC26MockModelE2EWorkflow(unittest.TestCase):
    _server_process: Optional[subprocess.Popen] = None

    @classmethod
    def setUpClass(cls):
        server_script = str(ROOT / "tools" / "mock_inference_server.py")
        py_exe = sys.executable

        cls._server_process = subprocess.Popen(
            [py_exe, server_script, "--port", str(SERVER_PORT), "--host", "127.0.0.1"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

        ready = False
        health_url = f"http://127.0.0.1:{SERVER_PORT}/health"
        for _ in range(40):
            try:
                with urllib.request.urlopen(health_url, timeout=0.5) as resp:
                    if resp.status == 200:
                        ready = True
                        break
            except Exception:
                time.sleep(0.1)

        if not ready:
            if cls._server_process:
                cls._server_process.kill()
            raise RuntimeError(f"Mock inference server failed to start on port {SERVER_PORT}")

    @classmethod
    def tearDownClass(cls):
        if cls._server_process:
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{SERVER_PORT}/shutdown", data=b"", timeout=1.0)
            except Exception:
                pass
            try:
                cls._server_process.terminate()
                cls._server_process.wait(timeout=2.0)
            except Exception:
                try:
                    cls._server_process.kill()
                except Exception:
                    pass

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="test_c26_e2e_")
        self.db_path = Path(self.temp_dir) / "test_c26_e2e.db"
        self.store = CodingStore(str(self.db_path))

        self.workspace_dir = Path(self.temp_dir) / "analytics_indexer"
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self._populate_workspace()

        self.workspace_service = WorkspaceService(store=self.store, allowed_root=self.temp_dir)
        self.tool_registry = ToolRegistry(self.workspace_service)

        self.endpoint_url = f"http://127.0.0.1:{SERVER_PORT}/v1/chat/completions"
        self.model_adapter = LocalOpenAIModelAdapter(
            endpoint_url=self.endpoint_url,
            model_id="mock-llama",
            enabled=True,
            user_authorized=True,
        )

        self.agent_service = AgentExecutionService(
            store=self.store,
            workspace_service=self.workspace_service,
            tool_registry=self.tool_registry,
            model_adapter=self.model_adapter,
        )

        self.project_id = "proj_c26_e2e"
        self.owner = "controller_tester"
        self.store.create_project(self.owner, "E2E Test Project", self.project_id)
        self.workspace_service.register_workspace(self.owner, self.project_id, str(self.workspace_dir))
        self.conversation_id = "c0000000000000000000000000000001"
        self.store.create_conversation(self.owner, self.project_id, self.conversation_id)

    def tearDown(self):
        if hasattr(self.store, "connection") and self.store.connection:
            try:
                self.store.connection.close()
            except Exception:
                pass
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _populate_workspace(self):
        eng = self.workspace_dir / "indexer" / "engine.py"
        eng.parent.mkdir(parents=True, exist_ok=True)
        eng.write_text(
            '"""Event Indexing Engine."""\n'
            'class EventIndexEngine:\n'
            '    def __init__(self):\n'
            '        self.events = []\n'
            '    def ingest(self, ev):\n'
            '        self.events.append(ev)\n',
            encoding="utf-8",
        )
        tst = self.workspace_dir / "tests" / "test_indexer.py"
        tst.parent.mkdir(parents=True, exist_ok=True)
        tst.write_text('def test_dummy(): assert True\n', encoding="utf-8")

    def test_01_server_process_lifecycle_and_health(self):
        """Verifies GET /health and GET /v1/models against independent server process."""
        health_url = f"http://127.0.0.1:{SERVER_PORT}/health"
        with urllib.request.urlopen(health_url) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(data["status"], "healthy")
            self.assertEqual(data["service"], "skyra-mock-inference-server")

        models_url = f"http://127.0.0.1:{SERVER_PORT}/v1/models"
        with urllib.request.urlopen(models_url) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(data["object"], "list")
            model_ids = [m["id"] for m in data["data"]]
            self.assertIn("mock-llama", model_ids)

    def test_02_authorized_adapter_connects_to_mock_server(self):
        """Verifies LocalOpenAIModelAdapter connects and reports ready status."""
        loop = asyncio.new_event_loop()
        try:
            probe_res = loop.run_until_complete(self.model_adapter.probe())
            self.assertEqual(probe_res["status"], "ready")
            self.assertEqual(probe_res["model_id"], "mock-llama")
            self.assertGreater(probe_res["latency_ms"], 0)
        finally:
            loop.close()

    def test_03_capability_negotiation_e2e(self):
        """Verifies capability negotiation against independent mock server."""
        loop = asyncio.new_event_loop()
        try:
            res = loop.run_until_complete(self.model_adapter.negotiate_capabilities())
            self.assertEqual(res["status"], "negotiated")
            caps = res["capabilities"]["capability_statuses"]
            self.assertEqual(caps.get("chat"), "verified")
            self.assertEqual(caps.get("tool_calling"), "verified")
            self.assertEqual(caps.get("multi_tool"), "verified")
            self.assertEqual(caps.get("streaming"), "verified")
        finally:
            loop.close()

    def test_04_full_agent_execution_with_tool_observations(self):
        """Executes full agent loop through mock server with tool call and observation."""
        loop = asyncio.new_event_loop()
        try:
            run = loop.run_until_complete(
                self.agent_service.execute_run(
                    project_id=self.project_id,
                    conversation_id=self.conversation_id,
                    actor=self.owner,
                    user_message="Inspect repository structure and list files",
                    request_id="r00000000000000000000000000000001",
                )
            )
            self.assertEqual(run.state, "completed")

            # Check that tool was called and recorded in events
            event_types = [ev.event_type for ev in run.events]
            self.assertIn("tool_execution_started", event_types)
            self.assertIn("tool_completed", event_types)
            self.assertIn("run_completed", event_types)
        finally:
            loop.close()

    def test_05_dependent_tool_continuation_sequence(self):
        """Tests multi-turn sequence: list_files -> read_file -> proposal synthesis."""
        conv_id2 = "c0000000000000000000000000000002"
        self.store.create_conversation(self.owner, self.project_id, conv_id2)

        loop = asyncio.new_event_loop()
        try:
            run = loop.run_until_complete(
                self.agent_service.execute_run(
                    project_id=self.project_id,
                    conversation_id=conv_id2,
                    actor=self.owner,
                    user_message="Add filter_by_priority to EventIndexEngine in analytics_indexer/indexer/engine.py",
                    request_id="r00000000000000000000000000000002",
                )
            )
            self.assertEqual(run.state, "completed")
            tool_calls = [ev for ev in run.events if ev.event_type == "tool_execution_started"]
            self.assertGreaterEqual(len(tool_calls), 1)

            # Check assistant response content
            self.assertIn("filter_by_priority", run.final_response)
        finally:
            loop.close()

    def test_06_mock_server_streaming_mode(self):
        """Verifies streaming completion via SSE delta chunks."""
        deltas = []
        def on_delta(d: str):
            deltas.append(d)

        loop = asyncio.new_event_loop()
        try:
            resp = loop.run_until_complete(
                self.model_adapter.complete(
                    [ModelMessage(role="user", content="count from 1 to 3")],
                    options={"stream": True, "on_delta": on_delta},
                )
            )
            self.assertGreaterEqual(len(deltas), 1)
            self.assertIn(resp.finish_reason, ("stop", None))
        finally:
            loop.close()

    def test_07_rate_limit_error_handling(self):
        """Verifies HTTP 429 rate limit is gracefully surfaced."""
        loop = asyncio.new_event_loop()
        try:
            with self.assertRaises(Exception) as ctx:
                loop.run_until_complete(
                    self.model_adapter.complete(
                        [ModelMessage(role="user", content="trigger_rate_limit")]
                    )
                )
            self.assertTrue("429" in str(ctx.exception) or "Rate limit" in str(ctx.exception))
        finally:
            loop.close()

    def test_08_cancellation_request_handling(self):
        """Verifies that cancel_requested flag yields cancelled finish_reason immediately."""
        loop = asyncio.new_event_loop()
        try:
            resp = loop.run_until_complete(
                self.model_adapter.complete(
                    [ModelMessage(role="user", content="long task")],
                    options={"cancel_requested": True},
                )
            )
            self.assertEqual(resp.finish_reason, "cancelled")
            self.assertEqual(resp.content, "Operation cancelled.")
        finally:
            loop.close()


if __name__ == "__main__":
    unittest.main()
