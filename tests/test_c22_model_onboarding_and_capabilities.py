"""Tests for SKYRA-C-22: Model Onboarding, Usable Configuration, and Accurate Capability Negotiation."""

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

from skyra_coding_service.agent_api import ModelConfigRequest, create_agent_router
from skyra_coding_service.agent_orchestration import AgentExecutionService
from skyra_coding_service.agent_tools import ToolRegistry
from skyra_coding_service.auth import Principal
from skyra_coding_service.errors import Denied
from skyra_coding_service.model_adapter import (
    LocalOpenAIModelAdapter,
    ModelMessage,
    ModelResponse,
    ProviderCapabilities,
    ToolCall,
    ToolDefinition,
)
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.workspace_service import WorkspaceService


class ConfigurableCapabilityServer(HTTPServer):
    def __init__(
        self,
        server_address,
        RequestHandlerClass,
        supports_tools: bool = True,
        supports_multi_tool: bool = True,
        supports_streaming: bool = True,
        reports_usage: bool = True,
    ):
        super().__init__(server_address, RequestHandlerClass)
        self.supports_tools = supports_tools
        self.supports_multi_tool = supports_multi_tool
        self.supports_streaming = supports_streaming
        self.reports_usage = reports_usage
        self.received_payloads = []


class ConfigurableCapabilityHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length)
        payload = json.loads(body.decode("utf-8"))
        self.server.received_payloads.append(payload)

        # 1. Tool check
        tools = payload.get("tools")
        if tools and not self.server.supports_tools:
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({
                "error": {
                    "message": "Tools not supported by this model endpoint",
                    "type": "invalid_request_error",
                    "code": "tools_not_supported"
                }
            }).encode("utf-8"))
            return

        # 2. Streaming check
        is_stream = payload.get("stream", False)
        if is_stream:
            if not self.server.supports_streaming:
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"error": {"message": "Streaming not supported"}}).encode("utf-8"))
                return

            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()

            # Emit multiple distinct delta frames
            chunks = ["One", ", two", ", three", " done."]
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

        # 3. Non-streaming completion
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()

        msg = {"role": "assistant", "content": "Capability test response"}
        finish_reason = "stop"

        if tools and self.server.supports_tools:
            if len(tools) >= 2 and self.server.supports_multi_tool:
                msg["tool_calls"] = [
                    {"id": "call_1", "type": "function", "function": {"name": "diagnostic_ping_tool", "arguments": "{\"query\":\"ping\"}"}},
                    {"id": "call_2", "type": "function", "function": {"name": "diagnostic_echo_tool", "arguments": "{\"text\":\"pong\"}"}},
                ]
                msg["content"] = None
                finish_reason = "tool_calls"
            else:
                msg["tool_calls"] = [
                    {"id": "call_1", "type": "function", "function": {"name": "diagnostic_ping_tool", "arguments": "{\"query\":\"ping\"}"}}
                ]
                msg["content"] = None
                finish_reason = "tool_calls"

        resp_dict = {
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": payload.get("model", "mock-model"),
            "choices": [{
                "index": 0,
                "message": msg,
                "finish_reason": finish_reason,
            }],
        }
        if self.server.reports_usage:
            resp_dict["usage"] = {
                "prompt_tokens": 12,
                "completion_tokens": 6,
                "total_tokens": 18,
            }

        self.wfile.write(json.dumps(resp_dict).encode("utf-8"))

    def log_message(self, format, *args):
        pass


class TestC22ModelOnboardingAndCapabilities(unittest.TestCase):
    """Verifies Workstream B & C: Model Onboarding, Usable Configuration, and Accurate Capability Probes."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="skyra_c22_model_")
        self.db_path = os.path.join(self.temp_dir, "coding_test.db")
        self.store = CodingStore(self.db_path)
        self.workspace_svc = WorkspaceService(store=self.store, allowed_root=self.temp_dir)
        self.registry = ToolRegistry(workspace_service=self.workspace_svc)

        # 1. Full-feature server (chat, tools, multi-tool, streaming, usage)
        self.full_server = ConfigurableCapabilityServer(
            ("127.0.0.1", 0),
            ConfigurableCapabilityHandler,
            supports_tools=True,
            supports_multi_tool=True,
            supports_streaming=True,
            reports_usage=True,
        )
        self.full_port = self.full_server.server_address[1]
        self.t_full = threading.Thread(target=self.full_server.serve_forever, daemon=True)
        self.t_full.start()

        # 2. Single-tool only server (multi_tool unsupported)
        self.single_tool_server = ConfigurableCapabilityServer(
            ("127.0.0.1", 0),
            ConfigurableCapabilityHandler,
            supports_tools=True,
            supports_multi_tool=False,
            supports_streaming=True,
            reports_usage=True,
        )
        self.single_port = self.single_tool_server.server_address[1]
        self.t_single = threading.Thread(target=self.single_tool_server.serve_forever, daemon=True)
        self.t_single.start()

    def tearDown(self):
        self.full_server.shutdown()
        self.single_tool_server.shutdown()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_01_provider_capabilities_explicit_statuses(self):
        """Workstream C: Verify status_for returns verified, unsupported, inferred, or untested."""
        caps = ProviderCapabilities(
            supports_tools=True,
            supports_streaming=True,
            verified_capabilities={"chat": True, "tool_calling": True, "multi_tool": False},
            inferred_capabilities={"streaming": True, "cancellation": True},
        )
        self.assertEqual(caps.status_for("chat"), "verified")
        self.assertEqual(caps.status_for("tool_calling"), "verified")
        self.assertEqual(caps.status_for("multi_tool"), "unsupported")
        self.assertEqual(caps.status_for("streaming"), "inferred")
        self.assertEqual(caps.status_for("unknown_cap"), "untested")

        d = caps.to_dict()
        self.assertIn("capability_statuses", d)
        self.assertEqual(d["capability_statuses"]["chat"], "verified")
        self.assertEqual(d["capability_statuses"]["multi_tool"], "unsupported")

    def test_02_unconfigured_model_fails_closed_without_contacting_endpoint(self):
        """Workstream B & Section 7: Unconfigured model returns not_configured and zero network packets."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url=f"http://127.0.0.1:{self.full_port}/v1/chat/completions",
            enabled=False,
            user_authorized=False,
        )
        self.assertFalse(adapter.is_authorized_by_user())
        self.assertFalse(adapter.is_enabled())

        req_count_before = len(self.full_server.received_payloads)
        probe_res = asyncio.run(adapter.probe())
        self.assertEqual(probe_res["status"], "not_configured")
        # Confirms zero HTTP requests were made
        self.assertEqual(len(self.full_server.received_payloads), req_count_before)

        # Complete raises Denied
        with self.assertRaises(Denied) as ctx:
            asyncio.run(adapter.complete([ModelMessage(role="user", content="ping")]))
        self.assertIn("not authorized by user under Section 7", str(ctx.exception))

    def test_03_capability_negotiation_multi_tool_distinction(self):
        """Workstream C: Verify multi_tool is marked verified ONLY when multiple tools are observed."""
        # Test against single_tool server (does not support multi_tool)
        single_adapter = LocalOpenAIModelAdapter(
            endpoint_url=f"http://127.0.0.1:{self.single_port}/v1/chat/completions",
            enabled=True,
            user_authorized=True,
        )
        res_single = asyncio.run(single_adapter.negotiate_capabilities())
        self.assertEqual(res_single["status"], "negotiated")
        caps_single = single_adapter.capabilities()
        self.assertTrue(caps_single.is_verified("tool_calling"))
        # multi_tool must be False because server only returned 1 tool call
        self.assertFalse(caps_single.is_verified("multi_tool"))
        self.assertEqual(caps_single.status_for("multi_tool"), "unsupported")

        # Test against full server (supports multi_tool)
        full_adapter = LocalOpenAIModelAdapter(
            endpoint_url=f"http://127.0.0.1:{self.full_port}/v1/chat/completions",
            enabled=True,
            user_authorized=True,
        )
        res_full = asyncio.run(full_adapter.negotiate_capabilities())
        self.assertEqual(res_full["status"], "negotiated")
        caps_full = full_adapter.capabilities()
        self.assertTrue(caps_full.is_verified("tool_calling"))
        self.assertTrue(caps_full.is_verified("multi_tool"))
        self.assertEqual(caps_full.status_for("multi_tool"), "verified")

    def test_04_streaming_and_cancellation_probes_observed(self):
        """Workstream C: Verify streaming and cancellation contracts are directly probed."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url=f"http://127.0.0.1:{self.full_port}/v1/chat/completions",
            enabled=True,
            user_authorized=True,
        )
        res = asyncio.run(adapter.negotiate_capabilities())
        self.assertEqual(res["status"], "negotiated")
        caps = adapter.capabilities()
        self.assertTrue(caps.is_verified("streaming"))
        self.assertTrue(caps.is_verified("cancellation"))
        self.assertTrue(caps.is_verified("usage_reporting"))

    def test_05_diagnostic_probes_do_not_modify_workspaces(self):
        """Workstream C (Section 11): Probes use diagnostic tools only with zero workspace writes."""
        # Record initial directory listing
        initial_files = os.listdir(self.temp_dir)
        adapter = LocalOpenAIModelAdapter(
            endpoint_url=f"http://127.0.0.1:{self.full_port}/v1/chat/completions",
            enabled=True,
            user_authorized=True,
        )
        asyncio.run(adapter.negotiate_capabilities())
        # Confirms no new files or candidate proposals created during negotiation
        current_files = os.listdir(self.temp_dir)
        self.assertEqual(initial_files, current_files)


if __name__ == "__main__":
    unittest.main()
