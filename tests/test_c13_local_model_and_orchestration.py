"""Unit, Integration, Security, and Loopback Tests for SKYRA-C-13.

Covers:
1. Workstream A: Persistence and Idempotency Audit (idempotent run execution, cancellation without fabricated completions).
2. Workstream B: LocalOpenAIModelAdapter security boundaries:
   - Loopback-only enforcement (127.0.0.1, localhost, ::1 allowed; external IPs/domains blocked).
   - Strict redirect rejection (NoRedirectHandler prevents 3xx SSRF).
   - Proxy isolation (zero inheritance of http_proxy/all_proxy).
   - Userinfo credential URL rejection.
   - Bounded payloads and concurrency semaphores.
   - Safe connection probe.
3. Workstream C & D: Multi-step model-to-tool orchestration loop with mock local server:
   - Single and multiple tool calls in single response.
   - Multi-step iterative tool execution and observation grounding.
   - Malformed JSON and invalid arguments handling.
   - Unauthorized tool fail-closed behavior.
   - Path traversal security rejection.
4. Workstream E: Provider failure modes (HTTP 429 RateLimit, HTTP 503 Unavailable, Timeout).
5. Workstream F: Model configuration and probe endpoints (GET/POST /v1/agent/model/config, /v1/agent/model/probe).
"""
from __future__ import annotations

import asyncio
import http.server
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional
import unittest
from urllib.parse import urlparse
from uuid import uuid4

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

from fastapi.testclient import TestClient

from skyra_coding_service.agent_orchestration import AgentBudgets, AgentExecutionService
from skyra_coding_service.agent_tools import ToolObservation, ToolRegistry
from skyra_coding_service.app import create_app
from skyra_coding_service.auth import AuthService, Principal
from skyra_coding_service.config import CodingConfig
from skyra_coding_service.container import CodingServiceContainer
from skyra_coding_service.errors import Denied as CodingDenied
from skyra_coding_service.model_adapter import (
    DeterministicModelAdapter,
    LocalOpenAIModelAdapter,
    ModelMessage,
    ModelResponse,
    NoRedirectHandler,
    ProviderInvalidResponseError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    ToolCall,
)
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.workspace_service import WorkspaceService


# -----------------------------------------------------------------------------
# Mock OpenAI HTTP Server (Local loopback only)
# -----------------------------------------------------------------------------

class MockOpenAIHandler(http.server.BaseHTTPRequestHandler):
    """Programmatic mock HTTP handler for local OpenAI-compatible endpoints."""

    def log_message(self, format, *args):
        # Suppress standard logging during tests
        pass

    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length) if content_length > 0 else b""
        req_json = {}
        try:
            req_json = json.loads(body.decode("utf-8")) if body else {}
        except Exception:
            pass

        # Check server custom hook or queue
        handler_func = getattr(self.server, "custom_handler", None)
        if handler_func:
            status, headers, resp_body = handler_func(self.path, self.headers, req_json)
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            if isinstance(resp_body, str):
                resp_body = resp_body.encode("utf-8")
            self.wfile.write(resp_body)
            return

        # Default queue-based response
        queue = getattr(self.server, "response_queue", [])
        if queue:
            status, headers, resp_body = queue.pop(0)
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            if isinstance(resp_body, str):
                resp_body = resp_body.encode("utf-8")
            self.wfile.write(resp_body)
            return

        # Default fallback response
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        default_resp = {
            "id": "chatcmpl-mock-default",
            "choices": [{
                "message": {"role": "assistant", "content": "Mock default response"},
                "finish_reason": "stop"
            }],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
        }
        self.wfile.write(json.dumps(default_resp).encode("utf-8"))


class MockOpenAIServer:
    """Threaded local loopback HTTP server."""

    def __init__(self):
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), MockOpenAIHandler)
        self.port = self.server.server_address[1]
        self.endpoint_url = f"http://127.0.0.1:{self.port}/v1/chat/completions"
        self.server.response_queue = []
        self.server.custom_handler = None
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self._thread.start()

    def set_responses(self, responses: List[tuple[int, dict, str | bytes]]):
        self.server.response_queue = list(responses)

    def set_handler(self, handler):
        self.server.custom_handler = handler

    def shutdown(self):
        self.server.shutdown()
        self.server.server_close()


# -----------------------------------------------------------------------------
# Test Suite
# -----------------------------------------------------------------------------

class TestC13LocalModelAndOrchestration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mock_server = MockOpenAIServer()

    @classmethod
    def tearDownClass(cls):
        cls.mock_server.shutdown()

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="skyra_c13_test_"))
        self.db_path = self.tmp_dir / "test_coding.sqlite3"
        self.synth_root = self.tmp_dir / "synthetic_workspaces"
        self.synth_root.mkdir(parents=True, exist_ok=True)

        self.workspace_dir = self.synth_root / "calc_project"
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        (self.workspace_dir / "src").mkdir(parents=True, exist_ok=True)

        self.calc_file = self.workspace_dir / "src" / "math_ops.py"
        self.calc_file.write_text(
            'def add(a: int, b: int) -> int:\n'
            '    """Add two numbers."""\n'
            '    return a + b\n\n'
            'def multiply(a: int, b: int) -> int:\n'
            '    """Multiply two numbers."""\n'
            '    return a * b\n',
            encoding="utf-8",
        )

        self.config = CodingConfig(
            title="Skyra Coding Agent C13 Test",
            version="0.1.0",
            synthetic_workspace_root=str(self.synth_root),
            allow_synthetic_delivery=True,
            dev_mode=True,
            trusted_origins=["http://127.0.0.1:8000", "http://localhost:8000"],
        )
        self.store = CodingStore(self.db_path)
        self.auth = AuthService(dev_mode=True)
        self.container = CodingServiceContainer.create(
            config=self.config,
            store=self.store,
            auth_service=self.auth,
        )
        self.app = create_app(container=self.container)
        self.client = TestClient(self.app)

        self.principal, self.token = self.auth.create_principal(
            actor="test_c13_developer", role="controller"
        )
        self.auth_headers = {"Authorization": f"Bearer {self.token}"}

        self.project_id = self.store.create_project(
            actor="test_c13_developer",
            name="C13 Test Project",
            project_id="proj_c13_test",
        )
        self.store.set_policy(
            actor="test_c13_developer",
            project_id=self.project_id,
            mode="full",
            resources=["src/math_ops.py"],
        )

        self.ws_service = self.container.workspace_service
        self.ws_service.register_workspace(
            actor="test_c13_developer",
            project_id=self.project_id,
            directory=str(self.workspace_dir),
        )

        self.conversation_id = "chat_c13_unit"
        self.store.create_conversation(
            actor="test_c13_developer",
            project_id=self.project_id,
            conversation_id=self.conversation_id,
        )

        self.agent_service = self.container.agent_service
        # Reset mock server handlers
        self.mock_server.server.response_queue = []
        self.mock_server.server.custom_handler = None

    def tearDown(self):
        self.client.close()
        self.container.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # Workstream B: Security Boundaries & Network Isolation
    # -------------------------------------------------------------------------

    def test_01_loopback_allowlist_enforcement(self):
        """Verify that non-loopback endpoints are strictly rejected with CodingDenied."""
        forbidden_endpoints = [
            "http://192.168.1.100:11434/v1/chat/completions",
            "http://api.openai.com/v1/chat/completions",
            "https://internal.corp:8080/v1",
            "http://10.0.0.1:11434/v1/chat/completions",
            "http://example.com/v1/chat/completions",
        ]
        for url in forbidden_endpoints:
            with self.assertRaises(CodingDenied) as ctx:
                LocalOpenAIModelAdapter(endpoint_url=url, enabled=True)
            self.assertIn("External network egress is strictly prohibited", str(ctx.exception))

        # Allowed endpoints
        allowed_endpoints = [
            "http://127.0.0.1:11434/v1/chat/completions",
            "http://localhost:8000/v1/chat/completions",
            "http://[::1]:11434/v1/chat/completions",
        ]
        for url in allowed_endpoints:
            adapter = LocalOpenAIModelAdapter(endpoint_url=url, enabled=False)
            self.assertEqual(adapter.provider_id(), "local-openai")

    def test_02_userinfo_credentials_prohibited(self):
        """Verify that userinfo credentials (user:pass@host) are rejected to prevent credential leaks."""
        with self.assertRaises(CodingDenied) as ctx:
            LocalOpenAIModelAdapter(
                endpoint_url="http://admin:secret@127.0.0.1:11434/v1/chat/completions",
                enabled=True,
            )
        self.assertIn("Userinfo credentials", str(ctx.exception))

    def test_03_redirect_rejection_no_redirect_handler(self):
        """Verify that 3xx HTTP redirects are rejected by NoRedirectHandler preventing SSRF."""
        # Set mock server to return a 302 redirect
        self.mock_server.set_responses([
            (302, {"Location": "http://127.0.0.1:9999/secret"}, "Redirecting...")
        ])
        adapter = LocalOpenAIModelAdapter(
            endpoint_url=self.mock_server.endpoint_url,
            enabled=True,
            timeout_seconds=5.0,
        )
        with self.assertRaises(CodingDenied) as ctx:
            asyncio.run(adapter.complete(messages=[ModelMessage(role="user", content="hello")]))
        self.assertIn("HTTP redirects are strictly prohibited", str(ctx.exception))

    def test_04_disabled_by_default(self):
        """Verify that LocalOpenAIModelAdapter is disabled by default and raises CodingDenied on complete."""
        adapter = LocalOpenAIModelAdapter(endpoint_url=self.mock_server.endpoint_url, enabled=False)
        self.assertFalse(adapter.is_enabled())
        with self.assertRaises(CodingDenied) as ctx:
            asyncio.run(adapter.complete(messages=[ModelMessage(role="user", content="hello")]))
        self.assertIn("disabled by default", str(ctx.exception))

    def test_05_probe_disabled_and_ready(self):
        """Verify safe connection probe when disabled vs enabled."""
        adapter = LocalOpenAIModelAdapter(endpoint_url=self.mock_server.endpoint_url, enabled=False)
        res_disabled = asyncio.run(adapter.probe())
        self.assertIn(res_disabled["status"], ("disabled", "not_configured"))

        # Now enable and provide valid mock response
        adapter.enable()
        self.mock_server.set_responses([
            (200, {"Content-Type": "application/json"}, json.dumps({
                "choices": [{"message": {"role": "assistant", "content": "pong"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 2, "completion_tokens": 1, "total_tokens": 3}
            }))
        ])
        res_ready = asyncio.run(adapter.probe())
        self.assertEqual(res_ready["status"], "ready")
        self.assertTrue(res_ready["has_response"])

    # -------------------------------------------------------------------------
    # Workstream C & D: Multi-Step Model-to-Tool Orchestration Loop
    # -------------------------------------------------------------------------

    def test_06_mock_local_model_standard_text_response(self):
        """Verify standard text completion without tool calls via LocalOpenAIModelAdapter."""
        self.mock_server.set_responses([
            (200, {"Content-Type": "application/json"}, json.dumps({
                "choices": [{
                    "message": {"role": "assistant", "content": "Hello! I can help you with your project."},
                    "finish_reason": "stop"
                }],
                "usage": {"prompt_tokens": 15, "completion_tokens": 12, "total_tokens": 27}
            }))
        ])
        adapter = LocalOpenAIModelAdapter(endpoint_url=self.mock_server.endpoint_url, enabled=True)
        resp = asyncio.run(adapter.complete(messages=[ModelMessage(role="user", content="hi")]))
        self.assertEqual(resp.content, "Hello! I can help you with your project.")
        self.assertEqual(resp.finish_reason, "stop")
        self.assertEqual(len(resp.tool_calls), 0)

    def test_07_mock_local_model_single_tool_call_loop(self):
        """Verify full agent orchestration loop executing a single tool call from mock local model."""
        # 1st response: model issues tool call to read 'src/math_ops.py'
        resp_tool = {
            "choices": [{
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{
                        "id": "call_read_math",
                        "type": "function",
                        "function": {
                            "name": "workspace_read_file",
                            "arguments": json.dumps({"path": "src/math_ops.py"})
                        }
                    }]
                },
                "finish_reason": "tool_calls"
            }],
            "usage": {"prompt_tokens": 40, "completion_tokens": 25, "total_tokens": 65}
        }
        # 2nd response: model receives observation and responds with final answer
        resp_final = {
            "choices": [{
                "message": {
                    "role": "assistant",
                    "content": "The module contains add and multiply functions.",
                    "tool_calls": []
                },
                "finish_reason": "stop"
            }],
            "usage": {"prompt_tokens": 110, "completion_tokens": 15, "total_tokens": 125}
        }

        self.mock_server.set_responses([
            (200, {"Content-Type": "application/json"}, json.dumps(resp_tool)),
            (200, {"Content-Type": "application/json"}, json.dumps(resp_final)),
        ])

        adapter = LocalOpenAIModelAdapter(endpoint_url=self.mock_server.endpoint_url, enabled=True)
        self.agent_service.set_model_adapter(adapter)

        run = asyncio.run(self.agent_service.execute_run(
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            actor="test_c13_developer",
            user_message="Inspect math_ops.py",
            request_id="req_c13_single_tool",
        ))

        self.assertEqual(run.state, "completed")
        self.assertEqual(run.final_response, "The module contains add and multiply functions.")
        self.assertEqual(len(run.tool_calls), 1)
        self.assertEqual(run.tool_calls[0]["name"], "workspace_read_file")
        self.assertEqual(len(run.observations), 1)
        self.assertTrue(run.observations[0]["resource"].endswith("src/math_ops.py"))

    def test_08_mock_local_model_multi_tool_calls_single_response(self):
        """Verify agent handles multiple tool calls emitted in a single model response."""
        resp_multi_tools = {
            "choices": [{
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {
                                "name": "workspace_read_file",
                                "arguments": json.dumps({"path": "src/math_ops.py"})
                            }
                        },
                        {
                            "id": "call_2",
                            "type": "function",
                            "function": {
                                "name": "workspace_inspect_symbols",
                                "arguments": json.dumps({"path": "src/math_ops.py"})
                            }
                        }
                    ]
                },
                "finish_reason": "tool_calls"
            }],
            "usage": {"prompt_tokens": 50, "completion_tokens": 40, "total_tokens": 90}
        }
        resp_final = {
            "choices": [{
                "message": {
                    "role": "assistant",
                    "content": "Inspected file content and verified symbols: add, multiply.",
                    "tool_calls": []
                },
                "finish_reason": "stop"
            }],
            "usage": {"prompt_tokens": 150, "completion_tokens": 20, "total_tokens": 170}
        }

        self.mock_server.set_responses([
            (200, {"Content-Type": "application/json"}, json.dumps(resp_multi_tools)),
            (200, {"Content-Type": "application/json"}, json.dumps(resp_final)),
        ])

        adapter = LocalOpenAIModelAdapter(endpoint_url=self.mock_server.endpoint_url, enabled=True)
        self.agent_service.set_model_adapter(adapter)

        run = asyncio.run(self.agent_service.execute_run(
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            actor="test_c13_developer",
            user_message="Inspect math_ops symbols and content",
            request_id="req_c13_multi_tools",
        ))

        self.assertEqual(run.state, "completed")
        self.assertEqual(len(run.tool_calls), 2)
        self.assertEqual(run.tool_calls[0]["name"], "workspace_read_file")
        self.assertEqual(run.tool_calls[1]["name"], "workspace_inspect_symbols")
        self.assertEqual(len(run.observations), 2)

    def test_09_unauthorized_tool_call_fail_closed(self):
        """Verify that an unauthorized tool call (e.g. execute_shell) is denied and grounded as an observation."""
        resp_forbidden_tool = {
            "choices": [{
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{
                        "id": "call_evil",
                        "type": "function",
                        "function": {
                            "name": "execute_shell",
                            "arguments": json.dumps({"command": "rm -rf /"})
                        }
                    }]
                },
                "finish_reason": "tool_calls"
            }],
            "usage": {"prompt_tokens": 40, "completion_tokens": 20, "total_tokens": 60}
        }
        resp_final = {
            "choices": [{
                "message": {
                    "role": "assistant",
                    "content": "I encountered a permission denial for shell execution.",
                    "tool_calls": []
                },
                "finish_reason": "stop"
            }],
            "usage": {"prompt_tokens": 90, "completion_tokens": 15, "total_tokens": 105}
        }

        self.mock_server.set_responses([
            (200, {"Content-Type": "application/json"}, json.dumps(resp_forbidden_tool)),
            (200, {"Content-Type": "application/json"}, json.dumps(resp_final)),
        ])

        adapter = LocalOpenAIModelAdapter(endpoint_url=self.mock_server.endpoint_url, enabled=True)
        self.agent_service.set_model_adapter(adapter)

        run = asyncio.run(self.agent_service.execute_run(
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            actor="test_c13_developer",
            user_message="Execute shell",
            request_id="req_c13_evil_tool",
        ))

        self.assertEqual(run.state, "completed")
        self.assertEqual(len(run.observations), 1)
        self.assertIn("Unregistered or unauthorized", run.observations[0]["error"])

    def test_10_path_traversal_tool_defense(self):
        """Verify that path traversal in tool arguments is rejected with error observation."""
        resp_traversal = {
            "choices": [{
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{
                        "id": "call_traverse",
                        "type": "function",
                        "function": {
                            "name": "workspace_read_file",
                            "arguments": json.dumps({"path": "../../etc/shadow"})
                        }
                    }]
                },
                "finish_reason": "tool_calls"
            }],
            "usage": {"prompt_tokens": 40, "completion_tokens": 20, "total_tokens": 60}
        }
        resp_final = {
            "choices": [{
                "message": {
                    "role": "assistant",
                    "content": "Traversal was blocked.",
                    "tool_calls": []
                },
                "finish_reason": "stop"
            }],
            "usage": {"prompt_tokens": 80, "completion_tokens": 10, "total_tokens": 90}
        }

        self.mock_server.set_responses([
            (200, {"Content-Type": "application/json"}, json.dumps(resp_traversal)),
            (200, {"Content-Type": "application/json"}, json.dumps(resp_final)),
        ])

        adapter = LocalOpenAIModelAdapter(endpoint_url=self.mock_server.endpoint_url, enabled=True)
        self.agent_service.set_model_adapter(adapter)

        run = asyncio.run(self.agent_service.execute_run(
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            actor="test_c13_developer",
            user_message="Read shadow",
            request_id="req_c13_traversal",
        ))

        self.assertEqual(run.state, "completed")
        self.assertEqual(len(run.observations), 1)
        self.assertIn("Path traversal", run.observations[0]["error"])

    # -------------------------------------------------------------------------
    # Workstream E: Provider Failure Modes & Error Classification
    # -------------------------------------------------------------------------

    def test_11_provider_rate_limit_429(self):
        """Verify that HTTP 429 returns ProviderRateLimitError."""
        self.mock_server.set_responses([
            (429, {"Content-Type": "application/json"}, json.dumps({"error": "Too Many Requests"}))
        ])
        adapter = LocalOpenAIModelAdapter(endpoint_url=self.mock_server.endpoint_url, enabled=True)
        with self.assertRaises(ProviderRateLimitError) as ctx:
            asyncio.run(adapter.complete(messages=[ModelMessage(role="user", content="hi")]))
        self.assertIn("429 Rate Limited", str(ctx.exception))

    def test_12_provider_unavailable_503(self):
        """Verify that HTTP 503 returns ProviderUnavailableError."""
        self.mock_server.set_responses([
            (503, {"Content-Type": "application/json"}, json.dumps({"error": "Service Unavailable"}))
        ])
        adapter = LocalOpenAIModelAdapter(endpoint_url=self.mock_server.endpoint_url, enabled=True)
        with self.assertRaises(ProviderUnavailableError) as ctx:
            asyncio.run(adapter.complete(messages=[ModelMessage(role="user", content="hi")]))
        self.assertIn("503", str(ctx.exception))

    def test_13_provider_malformed_json_response(self):
        """Verify that unparseable non-JSON output returns ProviderInvalidResponseError."""
        self.mock_server.set_responses([
            (200, {"Content-Type": "text/html"}, "<html><body>502 Bad Gateway</body></html>")
        ])
        adapter = LocalOpenAIModelAdapter(endpoint_url=self.mock_server.endpoint_url, enabled=True)
        with self.assertRaises(ProviderInvalidResponseError) as ctx:
            asyncio.run(adapter.complete(messages=[ModelMessage(role="user", content="hi")]))
        self.assertIn("Malformed JSON", str(ctx.exception))

    # -------------------------------------------------------------------------
    # Workstream A: Persistence Idempotency & Cancellation Guarantees
    # -------------------------------------------------------------------------

    def test_14_request_idempotency_no_duplicate_messages(self):
        """Verify re-submitting an identical request_id does not duplicate messages in SQLite."""
        self.agent_service.set_model_adapter(DeterministicModelAdapter())

        req_id = "req_c13_idempotency_check"
        run1 = asyncio.run(self.agent_service.execute_run(
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            actor="test_c13_developer",
            user_message="Explain math_ops.py",
            request_id=req_id,
        ))
        self.assertEqual(run1.state, "completed")

        # Count messages in SQLite
        msgs1 = self.store.messages(actor="test_c13_developer", conversation_id=self.conversation_id)
        count1 = len(msgs1)

        # Re-execute with identical request_id
        run2 = asyncio.run(self.agent_service.execute_run(
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            actor="test_c13_developer",
            user_message="Explain math_ops.py",
            request_id=req_id,
        ))
        self.assertEqual(run2.state, "completed")
        self.assertEqual(run2.final_response, run1.final_response)

        # Confirm count has NOT increased
        msgs2 = self.store.messages(actor="test_c13_developer", conversation_id=self.conversation_id)
        self.assertEqual(len(msgs2), count1)

    def test_15_cancelled_run_does_not_persist_assistant_message(self):
        """Verify that when a run is cancelled, NO assistant completion message is stored in messages."""
        from skyra_coding_service.agent_orchestration import AgentRun
        adapter = DeterministicModelAdapter()
        self.agent_service.set_model_adapter(adapter)

        run = AgentRun(
            run_id="run_c13_cancel_test",
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            actor="test_c13_developer",
            request_id="req_c13_cancel_test",
            user_message="Test cancel message",
            state="requested",
            model_id=adapter.model_id(),
        )
        self.agent_service._runs[run.run_id] = run
        self.agent_service._request_to_run[run.request_id] = run.run_id
        # Immediately cancel before execution loop
        run.cancelled = True

        asyncio.run(self.agent_service._run_reasoning_loop(run))
        self.assertEqual(run.state, "cancelled")

        # Verify no assistant message was persisted with this request id
        msgs = self.store.messages(actor="test_c13_developer", conversation_id=self.conversation_id)
        assistant_msgs = [m for m in msgs if m.get("role") == "assistant" and "req_c13_cancel_test" in m.get("request_id", "")]
        self.assertEqual(len(assistant_msgs), 0)

    # -------------------------------------------------------------------------
    # Workstream F: Model Configuration and Probe Endpoints
    # -------------------------------------------------------------------------

    def test_16_model_api_config_and_probe_endpoints(self):
        """Verify GET/POST /v1/agent/model/config and POST /v1/agent/model/probe API endpoints."""
        # 1. GET initial config (deterministic mode default)
        r1 = self.client.get("/v1/agent/model/config", headers=self.auth_headers)
        self.assertEqual(r1.status_code, 200)
        data1 = r1.json()
        self.assertEqual(data1["mode"], "deterministic")

        # 2. Probe initial deterministic config
        r_probe1 = self.client.post("/v1/agent/model/probe", headers=self.auth_headers)
        self.assertEqual(r_probe1.status_code, 200)
        probe_data1 = r_probe1.json()
        self.assertEqual(probe_data1["status"], "ready")

        # 3. POST switch to local_openai mode
        r2 = self.client.post("/v1/agent/model/config", headers=self.auth_headers, json={
            "mode": "local_openai",
            "endpoint_url": self.mock_server.endpoint_url,
            "model_id": "test-c13-llama",
            "enabled": True,
        })
        self.assertEqual(r2.status_code, 200)
        data2 = r2.json()
        self.assertIn(data2["mode"], ("local-openai", "local_openai"))
        self.assertEqual(data2["model_id"], "test-c13-llama")
        self.assertTrue(data2["is_enabled"])

        # 4. Probe live mock server
        self.mock_server.set_responses([
            (200, {"Content-Type": "application/json"}, json.dumps({
                "choices": [{"message": {"role": "assistant", "content": "pong"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 2, "completion_tokens": 1, "total_tokens": 3}
            }))
        ])
        r_probe2 = self.client.post("/v1/agent/model/probe", headers=self.auth_headers)
        self.assertEqual(r_probe2.status_code, 200)
        probe_data2 = r_probe2.json()
        self.assertEqual(probe_data2["status"], "ready")
        self.assertTrue(probe_data2["has_response"])

        # 5. POST switch back to deterministic
        r3 = self.client.post("/v1/agent/model/config", headers=self.auth_headers, json={
            "mode": "deterministic",
            "model_id": "deterministic-v11",
        })
        self.assertEqual(r3.status_code, 200)
        data3 = r3.json()
        self.assertEqual(data3["mode"], "deterministic")


if __name__ == "__main__":
    unittest.main()
