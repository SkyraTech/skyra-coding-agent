"""Tests for SKYRA-C-25 Phase C: Independent Mock Inference Server Protocol Workflow.

Exercises:
1. Independent loopback mock inference server process lifecycle.
2. Endpoint verification: /health, /v1/models, /mock/status.
3. User authorization gate enforcement (not_configured when unauthorized).
4. Full capability negotiation against independent server process.
5. Basic chat completion (non-streaming).
6. Streaming completion via server-sent events (SSE).
7. Single tool-call generation and tool-result continuation.
8. Multiple concurrent tool calls in a single response turn.
9. Multi-turn coding agent workflow (prompt -> tool call -> observation -> code proposal).
10. Error handling: HTTP 429 rate limit -> ProviderRateLimitError.
11. Error handling: HTTP 503 unavailable -> ProviderUnavailableError.
12. Error handling: Malformed JSON -> ProviderInvalidResponseError.
13. Request cancellation handling.

Labeled: INDEPENDENT MOCK-SERVER VERIFIED
"""

import asyncio
import json
import os
import shutil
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
    os.path.join(_APPS, "skyra-coding-agent", "services", "coding", "src"),
    os.path.join(_APPS, "skyra-coding-agent", "packages", "file-skills", "src"),
    os.path.join(_APPS, "skyra-jarvis", "services", "core", "src"),
    os.path.join(_APPS, "skyra-jarvis", "packages", "agent-runtime", "src"),
    os.path.join(_APPS, "skyra-jarvis", "packages", "jarvis-core", "src"),
    os.path.join(_APPS, "skyra-jarvis", "workers", "coding", "src"),
    os.path.join(_APPS, "skyra-log-hub", "services", "hub", "src"),
    os.path.join(_APPS, "skyra-log-hub", "packages", "sdk-py", "src"),
]:
    if p not in sys.path and os.path.exists(p):
        sys.path.insert(0, p)

from skyra_coding_service.errors import Denied
from skyra_coding_service.model_adapter import (
    LocalOpenAIModelAdapter,
    ModelMessage,
    ProviderInvalidResponseError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    ToolCall,
    ToolDefinition,
)

SERVER_PORT = 49915
SERVER_URL = f"http://127.0.0.1:{SERVER_PORT}/v1/chat/completions"


class TestC25IndependentMockServerWorkflow(unittest.TestCase):
    """Verifies LocalOpenAIModelAdapter against a standalone mock inference process."""

    _server_process: Optional[subprocess.Popen] = None

    @classmethod
    def setUpClass(cls):
        server_script = os.path.join(_APPS, "skyra-coding-agent", "tools", "mock_inference_server.py")
        py_exe = sys.executable

        cls._server_process = subprocess.Popen(
            [py_exe, server_script, "--port", str(SERVER_PORT), "--host", "127.0.0.1"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

        # Wait for server to become responsive
        ready = False
        health_url = f"http://127.0.0.1:{SERVER_PORT}/health"
        for _ in range(30):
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
                cls._server_process.wait(timeout=2.0)
            except Exception:
                cls._server_process.kill()
                cls._server_process.wait()

    def setUp(self):
        # Reset mock server state before each test
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{SERVER_PORT}/mock/reset", data=b"", method="POST")
            urllib.request.urlopen(req, timeout=1.0)
        except Exception:
            pass

    def test_01_server_health_and_models(self):
        """Mock server serves health and standard OpenAI models list."""
        with urllib.request.urlopen(f"http://127.0.0.1:{SERVER_PORT}/health") as resp:
            data = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(data.get("status"), "healthy")
            self.assertEqual(data.get("service"), "skyra-mock-inference-server")

        with urllib.request.urlopen(f"http://127.0.0.1:{SERVER_PORT}/v1/models") as resp:
            data = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(data.get("object"), "list")
            model_ids = [m["id"] for m in data.get("data", [])]
            self.assertIn("mock-llama", model_ids)

    def test_02_authorization_gate_enforcement(self):
        """Unauthorized adapter reports not_configured with zero network probing."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url=SERVER_URL,
            model_id="mock-llama",
            enabled=False,
            user_authorized=False,
        )
        self.assertFalse(adapter.is_authorized_by_user())
        self.assertFalse(adapter.is_enabled())

        loop = asyncio.new_event_loop()
        try:
            probe_result = loop.run_until_complete(adapter.probe())
            self.assertEqual(probe_result.get("status"), "not_configured")

            # Complete raises Denied when unauthorized
            with self.assertRaises(Denied):
                loop.run_until_complete(
                    adapter.complete([ModelMessage(role="user", content="hello")])
                )
        finally:
            loop.close()

    def test_03_authorized_probe_and_ping(self):
        """Once authorized by user, probe returns ready with latency."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url=SERVER_URL,
            model_id="mock-llama",
            enabled=True,
            user_authorized=True,
        )
        self.assertTrue(adapter.is_authorized_by_user())
        self.assertTrue(adapter.is_enabled())

        loop = asyncio.new_event_loop()
        try:
            probe_result = loop.run_until_complete(adapter.probe())
            self.assertEqual(probe_result.get("status"), "ready")
            self.assertTrue(probe_result.get("has_response"))
            self.assertGreater(probe_result.get("latency_ms", 0), 0)
        finally:
            loop.close()

    def test_04_capability_negotiation_full(self):
        """Actively negotiates and verifies all 6 capabilities against independent process."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url=SERVER_URL,
            model_id="mock-llama",
            enabled=True,
            user_authorized=True,
        )

        loop = asyncio.new_event_loop()
        try:
            neg_result = loop.run_until_complete(adapter.negotiate_capabilities())
            self.assertEqual(neg_result.get("status"), "negotiated")

            verified = neg_result.get("capabilities", {}).get("verified_capabilities", {})
            self.assertTrue(verified.get("chat"), "Chat completion must be verified")
            self.assertTrue(verified.get("tool_calling"), "Single tool calling must be verified")
            self.assertTrue(verified.get("multi_tool"), "Multi-tool calling must be verified")
            self.assertTrue(verified.get("streaming"), "Streaming completion must be verified")
            self.assertTrue(verified.get("cancellation"), "Cancellation probe must be verified")
            self.assertTrue(verified.get("usage_reporting"), "Usage reporting must be verified")
        finally:
            loop.close()

    def test_05_basic_chat_completion(self):
        """Adapter receives structured non-streaming completion."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url=SERVER_URL,
            model_id="mock-llama",
            enabled=True,
            user_authorized=True,
        )

        loop = asyncio.new_event_loop()
        try:
            resp = loop.run_until_complete(
                adapter.complete([ModelMessage(role="user", content="Hello mock model")])
            )
            self.assertIsNotNone(resp.content)
            self.assertIn("Mock Inference Model", resp.content)
            self.assertEqual(resp.finish_reason, "stop")
            self.assertGreater(resp.usage.total_tokens, 0)
        finally:
            loop.close()

    def test_06_streaming_completion(self):
        """Adapter streams response deltas via Server-Sent Events."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url=SERVER_URL,
            model_id="mock-llama",
            enabled=True,
            user_authorized=True,
        )

        deltas = []
        def _on_delta(d: str):
            deltas.append(d)

        loop = asyncio.new_event_loop()
        try:
            resp = loop.run_until_complete(
                adapter.complete(
                    [ModelMessage(role="user", content="Hello stream test")],
                    options={"stream": True, "on_delta": _on_delta},
                )
            )
            self.assertGreater(len(deltas), 1, "Should receive multiple streamed text chunks")
            self.assertEqual(resp.content, "".join(deltas))
            self.assertEqual(resp.finish_reason, "stop")
            self.assertGreater(resp.usage.total_tokens, 0)
        finally:
            loop.close()

    def test_07_single_tool_call_and_continuation(self):
        """Model issues single tool call and accepts observation continuation."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url=SERVER_URL,
            model_id="mock-llama",
            enabled=True,
            user_authorized=True,
        )

        ping_tool = ToolDefinition(
            name="diagnostic_ping_tool",
            description="Diagnostic ping tool",
            parameters={
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        )

        loop = asyncio.new_event_loop()
        try:
            # Turn 1: Request with tools
            resp1 = loop.run_until_complete(
                adapter.complete(
                    [ModelMessage(role="user", content="Execute diagnostic_ping_tool for status")],
                    tools=[ping_tool],
                )
            )
            self.assertEqual(resp1.finish_reason, "tool_calls")
            self.assertEqual(len(resp1.tool_calls), 1)
            tc = resp1.tool_calls[0]
            self.assertEqual(tc.name, "diagnostic_ping_tool")

            # Turn 2: Provide tool observation
            messages = [
                ModelMessage(role="user", content="Execute diagnostic_ping_tool for status"),
                ModelMessage(role="assistant", tool_calls=[tc]),
                ModelMessage(role="tool", content='{"status": "ok", "latency": 1.2}', tool_call_id=tc.id),
            ]
            resp2 = loop.run_until_complete(adapter.complete(messages))
            self.assertEqual(resp2.finish_reason, "stop")
            self.assertIsNotNone(resp2.content)
            self.assertIn("Observed repository structure", resp2.content)
        finally:
            loop.close()

    def test_08_multi_tool_call_turn(self):
        """Model issues multiple tool calls concurrently in a single response turn."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url=SERVER_URL,
            model_id="mock-llama",
            enabled=True,
            user_authorized=True,
        )

        ping_tool = ToolDefinition(
            name="diagnostic_ping_tool",
            description="Diagnostic ping tool",
            parameters={"type": "object", "properties": {"query": {"type": "string"}}},
        )
        echo_tool = ToolDefinition(
            name="diagnostic_echo_tool",
            description="Diagnostic echo tool",
            parameters={"type": "object", "properties": {"text": {"type": "string"}}},
        )

        loop = asyncio.new_event_loop()
        try:
            resp = loop.run_until_complete(
                adapter.complete(
                    [ModelMessage(role="user", content="Call diagnostic_ping_tool and diagnostic_echo_tool")],
                    tools=[ping_tool, echo_tool],
                )
            )
            self.assertEqual(resp.finish_reason, "tool_calls")
            self.assertEqual(len(resp.tool_calls), 2)
            names = [tc.name for tc in resp.tool_calls]
            self.assertIn("diagnostic_ping_tool", names)
            self.assertIn("diagnostic_echo_tool", names)
        finally:
            loop.close()

    def test_09_coding_agent_workflow_full_roundtrip(self):
        """End-to-end multi-turn agent workflow: repo discovery -> observation -> grounded proposal."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url=SERVER_URL,
            model_id="mock-llama",
            enabled=True,
            user_authorized=True,
        )

        list_files_tool = ToolDefinition(
            name="workspace_list_files",
            description="List directory files in workspace",
            parameters={"type": "object", "properties": {"path": {"type": "string"}}},
        )

        loop = asyncio.new_event_loop()
        try:
            # Step 1: Agent receives coding query
            resp1 = loop.run_until_complete(
                adapter.complete(
                    [ModelMessage(role="user", content="Please inspect telemetry project and fix payload validation.")],
                    tools=[list_files_tool],
                )
            )
            self.assertEqual(resp1.finish_reason, "tool_calls")
            self.assertEqual(len(resp1.tool_calls), 1)
            tc = resp1.tool_calls[0]
            self.assertEqual(tc.name, "workspace_list_files")
            self.assertEqual(tc.arguments.get("path"), ".")

            # Step 2: Agent receives observation of repository files
            obs_content = json.dumps({
                "files": [
                    "collector/pipeline.py",
                    "collector/aggregator.py",
                    "collector/exporters/prometheus.py",
                ]
            })
            messages = [
                ModelMessage(role="user", content="Please inspect telemetry project and fix payload validation."),
                ModelMessage(role="assistant", tool_calls=[tc]),
                ModelMessage(role="tool", content=obs_content, tool_call_id=tc.id),
            ]
            resp2 = loop.run_until_complete(adapter.complete(messages))
            self.assertEqual(resp2.finish_reason, "stop")
            self.assertIn("Proposed Solution", resp2.content)
            self.assertIn("validate_telemetry_payload", resp2.content)
        finally:
            loop.close()

    def test_10_error_simulation_rate_limit(self):
        """Provider returns HTTP 429 -> mapped to ProviderRateLimitError."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url=SERVER_URL,
            model_id="mock-llama",
            enabled=True,
            user_authorized=True,
        )

        loop = asyncio.new_event_loop()
        try:
            with self.assertRaises(ProviderRateLimitError):
                loop.run_until_complete(
                    adapter.complete([ModelMessage(role="user", content="Please trigger_rate_limit now")])
                )
        finally:
            loop.close()

    def test_11_error_simulation_service_unavailable(self):
        """Provider returns HTTP 503 -> mapped to ProviderUnavailableError."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url=SERVER_URL,
            model_id="mock-llama",
            enabled=True,
            user_authorized=True,
        )

        loop = asyncio.new_event_loop()
        try:
            with self.assertRaises(ProviderUnavailableError):
                loop.run_until_complete(
                    adapter.complete([ModelMessage(role="user", content="Please trigger_service_unavailable now")])
                )
        finally:
            loop.close()

    def test_12_error_simulation_malformed_json(self):
        """Provider returns unparseable JSON -> mapped to ProviderInvalidResponseError."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url=SERVER_URL,
            model_id="mock-llama",
            enabled=True,
            user_authorized=True,
        )

        loop = asyncio.new_event_loop()
        try:
            with self.assertRaises(ProviderInvalidResponseError):
                loop.run_until_complete(
                    adapter.complete([ModelMessage(role="user", content="Please trigger_malformed_json now")])
                )
        finally:
            loop.close()

    def test_13_cancellation_handling(self):
        """Explicit cancel request produces finish_reason cancelled without remote call."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url=SERVER_URL,
            model_id="mock-llama",
            enabled=True,
            user_authorized=True,
        )

        loop = asyncio.new_event_loop()
        try:
            resp = loop.run_until_complete(
                adapter.complete(
                    [ModelMessage(role="user", content="long task")],
                    options={"cancel_requested": True},
                )
            )
            self.assertEqual(resp.finish_reason, "cancelled")
            self.assertIn("cancelled", (resp.content or "").lower())
        finally:
            loop.close()


if __name__ == "__main__":
    unittest.main()
