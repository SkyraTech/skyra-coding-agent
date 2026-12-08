"""Tests for SKYRA-C-23: Model Onboarding, Usable Configuration, and Honest Capability Verification."""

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


class DummyServer(HTTPServer):
    def __init__(self, server_address, RequestHandlerClass, supports_tools: bool = True):
        super().__init__(server_address, RequestHandlerClass)
        self.supports_tools = supports_tools
        self.received_requests = []


class DummyHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        payload = json.loads(body.decode("utf-8"))
        self.server.received_requests.append(payload)

        tools = payload.get("tools")
        if tools and not self.server.supports_tools:
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"error": "tools unsupported"}')
            return

        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({
            "choices": [{
                "message": {"role": "assistant", "content": "pong"},
                "finish_reason": "stop"
            }],
            "usage": {"total_tokens": 5, "prompt_tokens": 2, "completion_tokens": 3}
        }).encode("utf-8"))

    def log_message(self, format, *args):
        pass


class TestC23ModelOnboardingAndCapabilities(unittest.TestCase):
    """Verifies C-23 model adapter authorization gates, onboarding, and capabilities."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="skyra_c23_model_")
        self.db_path = os.path.join(self.temp_dir, "test_coding.db")
        self.store = CodingStore(self.db_path)
        self.ws_service = WorkspaceService(store=self.store, allowed_root=self.temp_dir)
        self.tools = ToolRegistry(self.ws_service)
        self.agent_service = AgentExecutionService(
            store=self.store,
            workspace_service=self.ws_service,
            tool_registry=self.tools,
        )

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_unauthorized_adapter_fails_closed_with_zero_network(self):
        """Unconfigured adapter must not open any network socket and must return not_configured."""
        # Use an invalid closed port to prove no socket connection attempt is made
        adapter = LocalOpenAIModelAdapter(
            endpoint_url="http://127.0.0.1:59999/v1/chat/completions",
            model_id="unauthorized-llama",
            enabled=True,
            user_authorized=False,
        )
        self.assertFalse(adapter.is_authorized_by_user())

        # probe() must return not_configured in-memory without error
        probe_res = asyncio.run(adapter.probe())
        self.assertEqual(probe_res["status"], "not_configured")
        self.assertIn("not authorized", probe_res["error"])

        # negotiate_capabilities() must return not_configured in-memory
        neg_res = asyncio.run(adapter.negotiate_capabilities())
        self.assertEqual(neg_res["status"], "not_configured")
        self.assertIn("not authorized", neg_res["error"])

        # complete() must raise Denied
        with self.assertRaises(Denied) as ctx:
            asyncio.run(adapter.complete([ModelMessage(role="user", content="hello")]))
        self.assertIn("not authorized", str(ctx.exception))

    def test_explicit_authorization_enables_probe_and_negotiate(self):
        """When user explicitly authorizes the adapter, network operations are allowed."""
        server = DummyServer(("127.0.0.1", 0), DummyHandler, supports_tools=True)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()

        try:
            adapter = LocalOpenAIModelAdapter(
                endpoint_url=f"http://127.0.0.1:{port}/v1/chat/completions",
                model_id="test-model",
                enabled=True,
                user_authorized=True,
            )
            self.assertTrue(adapter.is_authorized_by_user())

            probe_res = asyncio.run(adapter.probe())
            self.assertEqual(probe_res["status"], "ready")
            self.assertTrue(probe_res["has_response"])

            neg_res = asyncio.run(adapter.negotiate_capabilities())
            self.assertEqual(neg_res["status"], "negotiated")
            caps = neg_res["capabilities"]
            self.assertTrue(caps["effective_capabilities"]["chat"])
        finally:
            server.shutdown()
            server.server_close()

    def test_endpoint_allowlist_rejects_external_hosts(self):
        """Non-loopback egress is strictly rejected with CodingDenied under DEC-03/DEC-08."""
        with self.assertRaises(Denied) as ctx:
            LocalOpenAIModelAdapter(
                endpoint_url="https://api.openai.com/v1/chat/completions",
                user_authorized=True,
            )
        self.assertIn("External network egress is strictly prohibited", str(ctx.exception))

        with self.assertRaises(Denied):
            LocalOpenAIModelAdapter(
                endpoint_url="http://192.168.1.100:11434/v1/chat/completions",
                user_authorized=True,
            )

    def test_endpoint_rejects_userinfo_credentials(self):
        """Userinfo credentials in endpoint URL are strictly blocked."""
        with self.assertRaises(Denied):
            LocalOpenAIModelAdapter(
                endpoint_url="http://user:pass@127.0.0.1:11434/v1/chat/completions",
                user_authorized=True,
            )

    def test_model_capabilities_categorization(self):
        """ProviderCapabilities accurately distinguishes verified vs inferred vs untested statuses."""
        caps = ProviderCapabilities(
            provider_name="local-test",
            supports_tools=True,
            verified_capabilities={"chat": True, "tool_calling": False},
            inferred_capabilities={"streaming": True},
        )
        self.assertEqual(caps.status_for("chat"), "verified")
        self.assertEqual(caps.status_for("tool_calling"), "unsupported")
        self.assertEqual(caps.status_for("streaming"), "inferred")
        self.assertEqual(caps.status_for("cancellation"), "untested")

        d = caps.to_dict()
        self.assertEqual(d["capability_statuses"]["chat"], "verified")
        self.assertEqual(d["capability_statuses"]["tool_calling"], "unsupported")
        self.assertEqual(d["capability_statuses"]["streaming"], "inferred")


if __name__ == "__main__":
    unittest.main()
