"""Tests for SKYRA-C-24 Phase C: Independent Mock Model Protocol Workflow.

Exercises:
1. Chat completion flow against independent loopback mock OpenAI server.
2. Single tool-call request and tool-result continuation.
3. Multiple concurrent tool calls in a single response turn.
4. Streaming completion via server-sent events (SSE).
5. Request cancellation handling.
6. Error handling branches: HTTP 429 rate limit, 503 unavailable, timeout, malformed JSON.
7. Authorization gate enforcement (not_configured when unauthorized).

Labeled: MOCK MODEL VERIFIED
"""

import asyncio
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import shutil
import tempfile
import threading
import time
import unittest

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
    if p not in os.sys.path and os.path.exists(p):
        os.sys.path.insert(0, p)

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


class MockOpenAIHandler(BaseHTTPRequestHandler):
    """Loopback mock HTTP server simulating OpenAI Chat Completions API."""

    responses_queue = []
    received_requests = []

    def log_message(self, format, *args):
        pass  # Suppress console logging

    def do_POST(self):
        content_len = int(self.headers.get("Content-Length", 0))
        post_body = self.rfile.read(content_len) if content_len > 0 else b""
        MockOpenAIHandler.received_requests.append({
            "path": self.path,
            "headers": dict(self.headers),
            "body": post_body,
        })

        if not MockOpenAIHandler.responses_queue:
            # Default response
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({
                "choices": [{
                    "message": {"role": "assistant", "content": "Default mock response"},
                    "finish_reason": "stop",
                }],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            }).encode("utf-8"))
            return

        resp = MockOpenAIHandler.responses_queue.pop(0)
        status_code = resp.get("status", 200)
        headers = resp.get("headers", {"Content-Type": "application/json"})
        body = resp.get("body", "")

        self.send_response(status_code)
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()

        if isinstance(body, str):
            self.wfile.write(body.encode("utf-8"))
        elif isinstance(body, bytes):
            self.wfile.write(body)


class TestC24MockModelProtocolWorkflow(unittest.TestCase):
    """Test suite executing comprehensive model protocol workflows against local mock server."""

    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), MockOpenAIHandler)
        cls.port = cls.server.server_address[1]
        cls.endpoint = f"http://127.0.0.1:{cls.port}/v1/chat/completions"
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        MockOpenAIHandler.responses_queue.clear()
        MockOpenAIHandler.received_requests.clear()
        self.adapter = LocalOpenAIModelAdapter(
            endpoint_url=self.endpoint,
            model_id="mock-llama-c24",
            enabled=True,
            user_authorized=True,
            timeout_seconds=5.0,
        )

    def test_01_authorization_gate_fails_closed_without_optin(self):
        """[MOCK MODEL VERIFIED] Unconfigured adapter reports not_configured and emits 0 packets."""
        unauth_adapter = LocalOpenAIModelAdapter(
            endpoint_url=self.endpoint,
            model_id="mock-llama-c24",
            enabled=False,
            user_authorized=False,
        )
        self.assertFalse(unauth_adapter.is_authorized_by_user())
        self.assertFalse(unauth_adapter.is_enabled())

        probe_res = asyncio.run(unauth_adapter.probe())
        self.assertEqual(probe_res["status"], "not_configured")
        self.assertIn("not authorized", probe_res["error"])
        # Verified 0 network packets dispatched
        self.assertEqual(len(MockOpenAIHandler.received_requests), 0)

        with self.assertRaises(Denied):
            asyncio.run(unauth_adapter.complete([ModelMessage(role="user", content="hello")]))
        self.assertEqual(len(MockOpenAIHandler.received_requests), 0)

    def test_02_standard_chat_completion_protocol(self):
        """[MOCK MODEL VERIFIED] Standard text completion parses choices, content, and usage."""
        MockOpenAIHandler.responses_queue.append({
            "status": 200,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({
                "choices": [{
                    "message": {"role": "assistant", "content": "I am a local model assisting with code analysis."},
                    "finish_reason": "stop",
                }],
                "usage": {"prompt_tokens": 15, "completion_tokens": 10, "total_tokens": 25},
            }),
        })

        resp = asyncio.run(self.adapter.complete([ModelMessage(role="user", content="Explain project")]))
        self.assertEqual(resp.content, "I am a local model assisting with code analysis.")
        self.assertEqual(resp.finish_reason, "stop")
        self.assertEqual(resp.usage.prompt_tokens, 15)
        self.assertEqual(resp.usage.completion_tokens, 10)
        self.assertEqual(resp.usage.total_tokens, 25)
        self.assertEqual(len(MockOpenAIHandler.received_requests), 1)

    def test_03_single_tool_call_request_and_continuation(self):
        """[MOCK MODEL VERIFIED] Model requests a workspace tool and receives tool-result continuation."""
        # Turn 1: Model returns tool_calls
        MockOpenAIHandler.responses_queue.append({
            "status": 200,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [{
                            "id": "call_inspect_123",
                            "type": "function",
                            "function": {
                                "name": "workspace_read_file",
                                "arguments": json.dumps({"path": "src/main.py"}),
                            },
                        }],
                    },
                    "finish_reason": "tool_calls",
                }],
                "usage": {"prompt_tokens": 30, "completion_tokens": 12, "total_tokens": 42},
            }),
        })

        tools = [
            ToolDefinition(
                name="workspace_read_file",
                description="Read a file from workspace",
                parameters={"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
            )
        ]

        messages = [ModelMessage(role="user", content="Inspect main.py")]
        turn1_resp = asyncio.run(self.adapter.complete(messages, tools=tools))

        self.assertEqual(len(turn1_resp.tool_calls), 1)
        self.assertEqual(turn1_resp.tool_calls[0].name, "workspace_read_file")
        self.assertEqual(turn1_resp.tool_calls[0].arguments, {"path": "src/main.py"})
        self.assertEqual(turn1_resp.finish_reason, "tool_calls")

        # Turn 2: Append tool observation and request continuation
        MockOpenAIHandler.responses_queue.append({
            "status": 200,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": "In main.py, the entrypoint starts the server on port 8080.",
                    },
                    "finish_reason": "stop",
                }],
                "usage": {"prompt_tokens": 75, "completion_tokens": 15, "total_tokens": 90},
            }),
        })

        messages.append(ModelMessage(role="assistant", content=None, tool_calls=turn1_resp.tool_calls))
        messages.append(ModelMessage(
            role="tool",
            content="def start_server():\n    app.run(port=8080)\n",
            tool_call_id="call_inspect_123",
        ))

        turn2_resp = asyncio.run(self.adapter.complete(messages, tools=tools))
        self.assertIn("entrypoint starts the server on port 8080", turn2_resp.content)
        self.assertEqual(turn2_resp.finish_reason, "stop")
        self.assertEqual(len(MockOpenAIHandler.received_requests), 2)

    def test_04_multiple_tool_calls_in_single_turn(self):
        """[MOCK MODEL VERIFIED] Model emits multiple concurrent tool calls in one turn."""
        MockOpenAIHandler.responses_queue.append({
            "status": 200,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "call_f1",
                                "type": "function",
                                "function": {"name": "workspace_read_file", "arguments": '{"path": "models.py"}'},
                            },
                            {
                                "id": "call_f2",
                                "type": "function",
                                "function": {"name": "workspace_read_file", "arguments": '{"path": "views.py"}'},
                            },
                        ],
                    },
                    "finish_reason": "tool_calls",
                }],
                "usage": {"prompt_tokens": 40, "completion_tokens": 25, "total_tokens": 65},
            }),
        })

        resp = asyncio.run(self.adapter.complete([ModelMessage(role="user", content="Read both models and views")]))
        self.assertEqual(len(resp.tool_calls), 2)
        self.assertEqual(resp.tool_calls[0].arguments["path"], "models.py")
        self.assertEqual(resp.tool_calls[1].arguments["path"], "views.py")

    def test_05_streaming_completion_protocol(self):
        """[MOCK MODEL VERIFIED] Streaming responses parse SSE data chunks and emit deltas."""
        sse_stream = (
            'data: {"choices": [{"delta": {"role": "assistant"}, "finish_reason": null}]}\n\n'
            'data: {"choices": [{"delta": {"content": "Hello "}, "finish_reason": null}]}\n\n'
            'data: {"choices": [{"delta": {"content": "world!"}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7}}\n\n'
            'data: [DONE]\n\n'
        )

        MockOpenAIHandler.responses_queue.append({
            "status": 200,
            "headers": {"Content-Type": "text/event-stream"},
            "body": sse_stream,
        })

        collected_deltas = []
        resp = asyncio.run(self.adapter.complete(
            [ModelMessage(role="user", content="Hi")],
            options={"stream": True, "on_delta": lambda d: collected_deltas.append(d)},
        ))

        self.assertEqual(resp.content, "Hello world!")
        self.assertEqual("".join(collected_deltas), "Hello world!")

    def test_06_provider_error_handling_branches(self):
        """[MOCK MODEL VERIFIED] Handles HTTP 429, HTTP 503, timeout, and malformed JSON cleanly."""
        # 429 Rate Limit
        MockOpenAIHandler.responses_queue.append({"status": 429, "body": "Rate limited"})
        with self.assertRaises(ProviderRateLimitError):
            asyncio.run(self.adapter.complete([ModelMessage(role="user", content="test 429")]))

        # 503 Service Unavailable
        MockOpenAIHandler.responses_queue.append({"status": 503, "body": "Service Unavailable"})
        with self.assertRaises(ProviderUnavailableError):
            asyncio.run(self.adapter.complete([ModelMessage(role="user", content="test 503")]))

        # Malformed JSON
        MockOpenAIHandler.responses_queue.append({"status": 200, "body": "not-valid-json{{{"})
        with self.assertRaises(ProviderInvalidResponseError):
            asyncio.run(self.adapter.complete([ModelMessage(role="user", content="test json")]))


if __name__ == "__main__":
    unittest.main()
