"""Tests for SKYRA-C-21: Model Capabilities, Capability Negotiation, and Fallback Explanation."""

import asyncio
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

_APPS = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
for p in [
    os.path.join(_APPS, "skyra-coding-agent", "services", "coding", "src"),
    os.path.join(_APPS, "skyra-coding-agent", "packages", "file-skills", "src"),
]:
    if p not in sys.path and os.path.exists(p):
        sys.path.insert(0, p)

from skyra_coding_service.agent_orchestration import AgentExecutionService
from skyra_coding_service.agent_tools import ToolRegistry
from skyra_coding_service.errors import Denied
from skyra_coding_service.model_adapter import (
    DeterministicModelAdapter,
    LocalOpenAIModelAdapter,
    ModelMessage,
    ModelResponse,
    ProviderCapabilities,
    ToolCall,
    ToolDefinition,
)
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.workspace_service import WorkspaceService


class MockOpenAIServer(HTTPServer):
    def __init__(self, server_address, RequestHandlerClass, supports_tools: bool = True):
        super().__init__(server_address, RequestHandlerClass)
        self.supports_tools = supports_tools
        self.request_count = 0
        self.received_payloads = []


class MockOpenAIHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length)
        self.server.request_count += 1
        payload = json.loads(body.decode("utf-8"))
        self.server.received_payloads.append(payload)

        # Check if tools are provided and if server supports them
        tools = payload.get("tools")
        if tools and not self.server.supports_tools:
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({
                "error": {
                    "message": "Tool calling is not supported by this model",
                    "type": "invalid_request_error",
                    "code": "tools_not_supported"
                }
            }).encode("utf-8"))
            return

        is_stream = payload.get("stream", False)
        if is_stream:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()

            # Stream chunks
            chunks = ["Hello", " world", " from", " local", " model"]
            for i, chunk in enumerate(chunks):
                event_data = {
                    "id": f"chatcmpl-test-{i}",
                    "choices": [{
                        "index": 0,
                        "delta": {"content": chunk},
                        "finish_reason": "stop" if i == len(chunks) - 1 else None,
                    }],
                }
                self.wfile.write(f"data: {json.dumps(event_data)}\n\n".encode("utf-8"))
                self.wfile.flush()
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return

        # Non-streaming response
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()

        msg_obj = {
            "role": "assistant",
            "content": "Model response from mock server",
        }
        finish_reason = "stop"
        if tools and self.server.supports_tools:
            if len(tools) >= 2 and any(t.get("function", {}).get("name") == "diagnostic_echo_tool" for t in tools):
                msg_obj["tool_calls"] = [
                    {"id": "call_1", "type": "function", "function": {"name": "diagnostic_ping_tool", "arguments": "{\"query\":\"ping\"}"}},
                    {"id": "call_2", "type": "function", "function": {"name": "diagnostic_echo_tool", "arguments": "{\"text\":\"pong\"}"}},
                ]
                msg_obj["content"] = None
                finish_reason = "tool_calls"
            else:
                msg_obj["tool_calls"] = [
                    {"id": "call_1", "type": "function", "function": {"name": "diagnostic_ping_tool", "arguments": "{\"query\":\"ping\"}"}}
                ]
                msg_obj["content"] = None
                finish_reason = "tool_calls"

        response = {
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": payload.get("model", "mock-model"),
            "choices": [{
                "index": 0,
                "message": msg_obj,
                "finish_reason": finish_reason,
            }],
            "usage": {
                "prompt_tokens": 10,
                "completion_tokens": 5,
                "total_tokens": 15,
            },
        }
        self.wfile.write(json.dumps(response).encode("utf-8"))

    def log_message(self, format, *args):
        pass


class TestC21ModelCapabilitiesAndFallback(unittest.TestCase):
    """Verifies capability negotiation, verified vs inferred capabilities, authorization gate, and fallback."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="skyra_c21_model_")
        self.db_path = os.path.join(self.temp_dir, "coding_test.db")
        self.store = CodingStore(self.db_path)
        self.workspace_svc = WorkspaceService(store=self.store, allowed_root=self.temp_dir)
        self.registry = ToolRegistry(workspace_service=self.workspace_svc)

        # Setup mock servers
        self.tool_server = MockOpenAIServer(("127.0.0.1", 0), MockOpenAIHandler, supports_tools=True)
        self.tool_port = self.tool_server.server_address[1]
        self.tool_server_thread = threading.Thread(target=self.tool_server.serve_forever, daemon=True)
        self.tool_server_thread.start()

        self.no_tool_server = MockOpenAIServer(("127.0.0.1", 0), MockOpenAIHandler, supports_tools=False)
        self.no_tool_port = self.no_tool_server.server_address[1]
        self.no_tool_server_thread = threading.Thread(target=self.no_tool_server.serve_forever, daemon=True)
        self.no_tool_server_thread.start()

    def tearDown(self):
        self.tool_server.shutdown()
        self.tool_server.server_close()
        self.no_tool_server.shutdown()
        self.no_tool_server.server_close()
        self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_01_real_model_authorization_gate_unconfigured(self):
        """Section 7: Verify unconfigured local model reports NOT CONFIGURED and rejects requests."""
        # Unconfigured adapter (user_authorized=False)
        adapter = LocalOpenAIModelAdapter(
            endpoint_url=f"http://127.0.0.1:{self.tool_port}/v1/chat/completions",
            enabled=False,
            user_authorized=False,
        )
        self.assertFalse(adapter.is_authorized_by_user())
        self.assertFalse(adapter.is_enabled())

        # Probe reports not_configured truthfully
        probe_res = asyncio.run(adapter.probe())
        self.assertEqual(probe_res["status"], "not_configured")
        self.assertIn("not authorized", probe_res["error"])

        # Complete raises Denied
        with self.assertRaises(Denied):
            asyncio.run(adapter.complete([ModelMessage(role="user", content="hello")]))

    def test_02_capability_negotiation_with_tool_model(self):
        """Section 8: Verify capability negotiation detects tool support and marks verified capabilities."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url=f"http://127.0.0.1:{self.tool_port}/v1/chat/completions",
            enabled=True,
            user_authorized=True,
        )
        report = asyncio.run(adapter.negotiate_capabilities())
        self.assertEqual(report["status"], "negotiated")
        caps = adapter.capabilities()

        # Check verified vs inferred separation
        self.assertTrue(caps.is_verified("chat"))
        self.assertTrue(caps.is_verified("tool_calling"))
        self.assertTrue(caps.is_verified("streaming"))
        self.assertTrue(caps.is_verified("cancellation"))
        self.assertTrue(caps.is_verified("usage_reporting"))
        self.assertTrue(caps.is_supported("tool_calling"))

        caps_dict = caps.to_dict()
        self.assertIn("verified_capabilities", caps_dict)
        self.assertIn("inferred_capabilities", caps_dict)
        self.assertTrue(caps_dict["effective_capabilities"]["tool_calling"])

    def test_03_capability_negotiation_with_non_tool_model(self):
        """Section 8: Verify capability negotiation detects lack of tool support on non-tool server."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url=f"http://127.0.0.1:{self.no_tool_port}/v1/chat/completions",
            enabled=True,
            user_authorized=True,
        )
        report = asyncio.run(adapter.negotiate_capabilities())
        self.assertEqual(report["status"], "negotiated")
        caps = adapter.capabilities()

        self.assertTrue(caps.is_verified("chat"))
        self.assertFalse(caps.is_verified("tool_calling"))
        self.assertFalse(caps.supports_tools)
        self.assertFalse(caps.is_supported("tool_calling"))

    def test_04_fallback_explanation_when_tool_calling_unsupported(self):
        """Section 8: Verify agent provides graceful fallback explanation instead of failing or faking tools."""
        # Non-tool adapter
        non_tool_adapter = DeterministicModelAdapter(
            model_id="local-text-only-v1",
            custom_scripts={
                "update": [ModelResponse(content="Here is how to update the function: change items.sum() to sum(items).")]
            },
        )
        # Explicitly configure capabilities with no tool calling
        non_tool_adapter.capabilities = lambda: ProviderCapabilities(
            supports_tools=False,
            supports_streaming=True,
            provider_name="text-only-model",
            verified_capabilities={"tool_calling": False, "chat": True},
        )

        project_id = "p" * 32
        proj_dir = os.path.join(self.temp_dir, project_id)
        os.makedirs(proj_dir, exist_ok=True)
        self.store.create_project(actor="controller", name="Demo Project", project_id=project_id)
        self.workspace_svc.register_workspace(actor="controller", project_id=project_id, directory=proj_dir)

        conv_id = self.store.create_conversation(actor="controller", project_id=project_id)

        service = AgentExecutionService(
            store=self.store,
            workspace_service=self.workspace_svc,
            tool_registry=self.registry,
            model_adapter=non_tool_adapter,
        )

        # Run request asking for a code modification
        run = asyncio.run(service.execute_run(
            project_id=project_id,
            conversation_id=conv_id,
            actor="controller",
            user_message="Please update processor.py to handle negative values.",
            request_id="req_fallback_test_01",
        ))

        self.assertEqual(run.state, "completed")
        self.assertIsNotNone(run.final_response)
        # Check that fallback explanation notice is included
        self.assertIn("[Model Notice: Configured model 'local-text-only-v1' does not support autonomous tool calling", run.final_response)
        self.assertIn("change items.sum() to sum(items)", run.final_response)
        # Verify no tools were erroneously executed
        self.assertEqual(len(run.tool_calls), 0)

    def test_05_streaming_and_cancellation_contracts(self):
        """Verify streaming token collection and mid-run cancellation with mock server."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url=f"http://127.0.0.1:{self.tool_port}/v1/chat/completions",
            enabled=True,
            user_authorized=True,
        )

        tokens = []
        def on_delta(delta):
            tokens.append(delta)

        resp = asyncio.run(adapter.complete(
            [ModelMessage(role="user", content="Stream me some text")],
            options={"on_delta": on_delta, "stream": True},
        ))

        self.assertGreater(len(tokens), 0)
        self.assertEqual(resp.content, "Hello world from local model")

        # Cancellation contract: cancel_requested returns cancelled finish_reason immediately
        resp_cancel = asyncio.run(adapter.complete(
            [ModelMessage(role="user", content="Stream me some text")],
            options={"cancel_requested": True},
        ))
        self.assertEqual(resp_cancel.finish_reason, "cancelled")


if __name__ == "__main__":
    unittest.main()
