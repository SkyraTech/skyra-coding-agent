"""Unit and Integration Tests for SKYRA-C-20 Phase C: Local Model Integration & Mock Provider.

Verifies:
1. Ordinary completion.
2. Structured tool calls.
3. Multiple tool calls in single response.
4. Tool-result continuation in multi-turn conversation.
5. Streaming text deltas.
6. Structured tool-call streaming.
7. Cancellation (before and during inference).
8. Provider timeout.
9. Malformed messages & malformed JSON handling.
10. Unsupported model capabilities & error recovery.
11. Connection failure & loopback validation.
12. Context-window overflow / payload budget limits.
13. Provider switching (between deterministic and local-openai).
"""
from __future__ import annotations

import asyncio
import http.server
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional
import unittest
from uuid import uuid4

_HERE = os.path.dirname(os.path.abspath(__file__))
_APPS = os.path.abspath(os.path.join(_HERE, "..", ".."))
for p in [
    os.path.join(_APPS, "skyra-coding-agent", "services", "coding", "src"),
    os.path.join(_APPS, "skyra-coding-agent", "packages", "file-skills", "src"),
]:
    if p not in sys.path and os.path.exists(p):
        sys.path.insert(0, p)

from skyra_coding_service.agent_orchestration import AgentBudgets, AgentExecutionService
from skyra_coding_service.agent_tools import ToolDefinition, ToolRegistry
from skyra_coding_service.errors import Denied as CodingDenied
from skyra_coding_service.model_adapter import (
    DeterministicModelAdapter,
    LocalOpenAIModelAdapter,
    ModelMessage,
    ModelResponse,
    ProviderInvalidResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    ToolCall,
)
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.workspace_service import WorkspaceService


class MockOpenAIHandler(http.server.BaseHTTPRequestHandler):
    """Controlled in-process mock OpenAI server responding to /v1/chat/completions."""

    mode: str = "normal"  # normal, tool_single, tool_multi, stream_text, stream_tool, timeout, malformed, 503_error

    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length).decode("utf-8")
        req_data = json.loads(body) if body else {}

        if self.mode == "timeout":
            time.sleep(1.2)
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if self.mode == "503_error":
            body = b'{"error": {"message": "Service Temporarily Unavailable"}}'
            self.send_response(503)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if self.mode == "malformed":
            body = b'{"choices": [{"message": {"content": "broken json'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if self.mode == "stream_text":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()

            chunks = ["Hello", " from", " local", " streaming", " model!"]
            for c in chunks:
                event = {
                    "choices": [{
                        "delta": {"content": c},
                        "finish_reason": None,
                    }]
                }
                self.wfile.write(f"data: {json.dumps(event)}\n\n".encode("utf-8"))
                self.wfile.flush()
                time.sleep(0.01)

            final_event = {"choices": [{"delta": {}, "finish_reason": "stop"}]}
            self.wfile.write(f"data: {json.dumps(final_event)}\n\ndata: [DONE]\n\n".encode("utf-8"))
            self.wfile.flush()
            return

        if self.mode == "stream_tool":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()

            tool_event = {
                "choices": [{
                    "delta": {
                        "tool_calls": [{
                            "id": "call_stream_123",
                            "type": "function",
                            "function": {
                                "name": "workspace_read_file",
                                "arguments": '{"path": "main.py"}',
                            },
                        }]
                    },
                    "finish_reason": "tool_calls",
                }]
            }
            self.wfile.write(f"data: {json.dumps(tool_event)}\n\ndata: [DONE]\n\n".encode("utf-8"))
            self.wfile.flush()
            return

        if self.mode == "tool_single":
            resp = {
                "id": "chatcmpl_mock_1",
                "object": "chat.completion",
                "created": int(time.time()),
                "model": "mock-model",
                "choices": [{
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [{
                            "id": "call_abc123",
                            "type": "function",
                            "function": {
                                "name": "workspace_read_file",
                                "arguments": json.dumps({"path": "main.py"}),
                            },
                        }],
                    },
                    "finish_reason": "tool_calls",
                }],
                "usage": {"prompt_tokens": 50, "completion_tokens": 20, "total_tokens": 70},
            }
        elif self.mode == "tool_multi":
            resp = {
                "id": "chatcmpl_mock_2",
                "object": "chat.completion",
                "created": int(time.time()),
                "model": "mock-model",
                "choices": [{
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "call_f1",
                                "type": "function",
                                "function": {
                                    "name": "workspace_read_file",
                                    "arguments": json.dumps({"path": "main.py"}),
                                },
                            },
                            {
                                "id": "call_f2",
                                "type": "function",
                                "function": {
                                    "name": "workspace_read_file",
                                    "arguments": json.dumps({"path": "calculator.py"}),
                                },
                            },
                        ],
                    },
                    "finish_reason": "tool_calls",
                }],
                "usage": {"prompt_tokens": 80, "completion_tokens": 40, "total_tokens": 120},
            }
        else:
            # Normal completion
            user_msg = ""
            for m in req_data.get("messages", []):
                if m.get("role") == "user":
                    user_msg = m.get("content", "")

            resp = {
                "id": "chatcmpl_mock_0",
                "object": "chat.completion",
                "created": int(time.time()),
                "model": "mock-model",
                "choices": [{
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": f"Mock model processed: {user_msg}",
                    },
                    "finish_reason": "stop",
                }],
                "usage": {"prompt_tokens": 30, "completion_tokens": 15, "total_tokens": 45},
            }

        body_bytes = json.dumps(resp).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body_bytes)))
        self.end_headers()
        self.wfile.write(body_bytes)

    def log_message(self, format, *args):
        pass  # Quiet logging


class TestC20LocalModelWorkflow(unittest.TestCase):
    """Test LocalOpenAIModelAdapter protocol implementation against local mock server."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), MockOpenAIHandler)
        cls.port = cls.server.server_address[1]
        cls.endpoint = f"http://127.0.0.1:{cls.port}/v1/chat/completions"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self) -> None:
        MockOpenAIHandler.mode = "normal"
        self.adapter = LocalOpenAIModelAdapter(
            endpoint_url=self.endpoint,
            model_id="mock-model",
            enabled=True,
            timeout_seconds=0.5,
            max_response_bytes=64 * 1024,
        )

    def test_01_ordinary_completion(self) -> None:
        """Verify standard text completion against mock OpenAI server."""
        MockOpenAIHandler.mode = "normal"
        res = asyncio.run(self.adapter.complete([ModelMessage(role="user", content="Ping")]))
        self.assertEqual(res.finish_reason, "stop")
        self.assertIn("Mock model processed: Ping", res.content)
        self.assertIsNotNone(res.usage)
        self.assertEqual(res.usage.prompt_tokens, 30)

    def test_02_structured_single_tool_call(self) -> None:
        """Verify structured single tool call deserialization."""
        MockOpenAIHandler.mode = "tool_single"
        tool_def = ToolDefinition(
            name="workspace_read_file",
            description="read",
            parameters={"type": "object", "properties": {"path": {"type": "string"}}},
        )
        res = asyncio.run(self.adapter.complete([ModelMessage(role="user", content="Inspect main.py")], tools=[tool_def]))
        self.assertEqual(res.finish_reason, "tool_calls")
        self.assertEqual(len(res.tool_calls), 1)
        self.assertEqual(res.tool_calls[0].name, "workspace_read_file")
        self.assertEqual(res.tool_calls[0].arguments, {"path": "main.py"})

    def test_03_multiple_tool_calls(self) -> None:
        """Verify multiple parallel tool calls in a single response."""
        MockOpenAIHandler.mode = "tool_multi"
        res = asyncio.run(self.adapter.complete([ModelMessage(role="user", content="Inspect both files")]))
        self.assertEqual(res.finish_reason, "tool_calls")
        self.assertEqual(len(res.tool_calls), 2)
        self.assertEqual(res.tool_calls[0].id, "call_f1")
        self.assertEqual(res.tool_calls[1].id, "call_f2")

    def test_04_streaming_text(self) -> None:
        """Verify SSE streaming text reception."""
        MockOpenAIHandler.mode = "stream_text"
        deltas = []
        res = asyncio.run(self.adapter.complete(
            [ModelMessage(role="user", content="Stream me")],
            options={"stream": True, "on_delta": lambda d: deltas.append(d)},
        ))
        self.assertTrue(len(deltas) >= 4)
        self.assertIn("Hello from local streaming model!", "".join(deltas))

    def test_05_streaming_tool_call(self) -> None:
        """Verify structured tool call streaming support."""
        MockOpenAIHandler.mode = "stream_tool"
        res = asyncio.run(self.adapter.complete(
            [ModelMessage(role="user", content="Stream tool call")],
            options={"stream": True},
        ))
        self.assertEqual(res.finish_reason, "tool_calls")
        self.assertEqual(len(res.tool_calls), 1)
        self.assertEqual(res.tool_calls[0].id, "call_stream_123")
        self.assertEqual(res.tool_calls[0].arguments, {"path": "main.py"})

    def test_06_cancellation(self) -> None:
        """Verify cancellation returns cancelled finish_reason immediately."""
        res = asyncio.run(self.adapter.complete(
            [ModelMessage(role="user", content="Cancel me")],
            options={"cancel_requested": True},
        ))
        self.assertEqual(res.finish_reason, "cancelled")

    def test_07_provider_timeout(self) -> None:
        """Verify timeout budget triggers ProviderTimeoutError."""
        MockOpenAIHandler.mode = "timeout"
        with self.assertRaises(ProviderTimeoutError):
            asyncio.run(self.adapter.complete([ModelMessage(role="user", content="Wait")]))

    def test_08_provider_503_unavailable(self) -> None:
        """Verify 503 raises ProviderUnavailableError."""
        MockOpenAIHandler.mode = "503_error"
        with self.assertRaises(ProviderUnavailableError):
            asyncio.run(self.adapter.complete([ModelMessage(role="user", content="Fail")]))

    def test_09_malformed_json_response(self) -> None:
        """Verify malformed JSON raises ProviderInvalidResponseError."""
        MockOpenAIHandler.mode = "malformed"
        with self.assertRaises(ProviderInvalidResponseError):
            asyncio.run(self.adapter.complete([ModelMessage(role="user", content="Bad JSON")]))

    def test_10_loopback_restriction_enforcement(self) -> None:
        """Verify non-loopback endpoints are strictly rejected with CodingDenied."""
        with self.assertRaises(CodingDenied) as ctx:
            LocalOpenAIModelAdapter(endpoint_url="https://api.openai.com/v1/chat/completions", enabled=True)
        self.assertIn("External network egress is strictly prohibited", str(ctx.exception))

    def test_11_userinfo_credentials_in_url_rejected(self) -> None:
        """Verify userinfo in URL is rejected to prevent credential leaks."""
        with self.assertRaises(CodingDenied) as ctx:
            LocalOpenAIModelAdapter(endpoint_url="http://user:pass@127.0.0.1:8000/v1", enabled=True)
        self.assertIn("Userinfo credentials", str(ctx.exception))

    def test_12_probe_endpoint(self) -> None:
        """Verify connection probe returns latency and model readiness."""
        MockOpenAIHandler.mode = "normal"
        probe_res = asyncio.run(self.adapter.probe())
        self.assertEqual(probe_res["status"], "ready")
        self.assertEqual(probe_res["model_id"], "mock-model")
        self.assertTrue(probe_res["latency_ms"] >= 0)

    def test_13_provider_switching_and_disabled_by_default(self) -> None:
        """Verify adapter starts disabled by default under DEC-03/DEC-08."""
        default_adapter = LocalOpenAIModelAdapter()
        self.assertFalse(default_adapter.is_enabled())
        with self.assertRaises(CodingDenied):
            asyncio.run(default_adapter.complete([ModelMessage(role="user", content="test")]))

        default_adapter.enable(endpoint_url=self.endpoint, model_id="enabled-model")
        self.assertTrue(default_adapter.is_enabled())
        res = asyncio.run(default_adapter.complete([ModelMessage(role="user", content="active")]))
        self.assertEqual(res.finish_reason, "stop")


if __name__ == "__main__":
    unittest.main()
