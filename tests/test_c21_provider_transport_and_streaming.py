"""Tests for SKYRA-C-21: Provider Transport Security Boundaries, Reconnection, and Streaming Integrity."""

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

from skyra_coding_service.errors import Denied as CodingDenied
from skyra_coding_service.model_adapter import (
    LocalOpenAIModelAdapter,
    ModelMessage,
    ProviderInvalidResponseError,
    ProviderTimeoutError,
)


class TransportMockHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length)
        payload = json.loads(body.decode("utf-8"))

        # Mode 1: Simulate timeout
        if "sleep" in str(payload):
            time.sleep(2.0)

        # Mode 2: Multi-byte UTF-8 streaming test
        if payload.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()

            # Stream chunks with UTF-8 characters: e.g. "Skyra 🚀 Agent ✓"
            chunks = ["Skyra ", "🚀 ", "Agent ", "✓"]
            for i, c in enumerate(chunks):
                data = json.dumps({
                    "id": f"chunk-{i}",
                    "choices": [{"delta": {"content": c}, "index": 0}],
                })
                self.wfile.write(f"data: {data}\n\n".encode("utf-8"))
                self.wfile.flush()
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return

        # Mode 3: Normal JSON response
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            res = {
                "id": "cmpl-normal",
                "choices": [{"message": {"role": "assistant", "content": "normal response"}, "finish_reason": "stop"}],
                "usage": {"total_tokens": 10},
            }
            self.wfile.write(json.dumps(res).encode("utf-8"))
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass

    def log_message(self, format, *args):
        pass


class TestC21ProviderTransportAndStreaming(unittest.TestCase):
    """Verifies transport isolation, zero external egress, credential prohibition, and streaming UTF-8 integrity."""

    def setUp(self):
        self.server = HTTPServer(("127.0.0.1", 0), TransportMockHandler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_01_external_network_egress_strictly_denied(self):
        """Verify any non-loopback host is blocked with CodingDenied before connection."""
        forbidden_urls = [
            "https://api.openai.com/v1/chat/completions",
            "http://192.168.1.50:8000/v1/chat/completions",
            "http://10.0.0.1:11434/v1/chat/completions",
            "http://example.com/v1/chat/completions",
            "http://172.16.0.1:8080/v1/chat/completions",
        ]
        for url in forbidden_urls:
            with self.assertRaises(CodingDenied):
                LocalOpenAIModelAdapter(endpoint_url=url, enabled=True, user_authorized=True)

    def test_02_userinfo_credentials_in_url_strictly_prohibited(self):
        """Verify credentials embedded in URL userinfo are blocked with CodingDenied."""
        credential_urls = [
            "http://user:pass@127.0.0.1:11434/v1/chat/completions",
            "http://admin:secret@localhost:8080/v1/chat/completions",
            "http://token:@127.0.0.1:1234/v1/chat/completions",
        ]
        for url in credential_urls:
            with self.assertRaises(CodingDenied):
                LocalOpenAIModelAdapter(endpoint_url=url, enabled=True, user_authorized=True)

    def test_03_invalid_url_scheme_rejected(self):
        """Verify non-HTTP schemes are rejected with ValueError."""
        invalid_schemes = [
            "ftp://127.0.0.1:11434/v1",
            "file:///etc/hosts",
            "ws://127.0.0.1:8000/v1",
        ]
        for url in invalid_schemes:
            with self.assertRaises(ValueError):
                LocalOpenAIModelAdapter(endpoint_url=url, enabled=True, user_authorized=True)

    def test_04_timeout_budget_enforcement(self):
        """Verify requests exceeding timeout budget raise ProviderTimeoutError."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url=f"http://127.0.0.1:{self.port}/v1/chat/completions",
            enabled=True,
            user_authorized=True,
            timeout_seconds=0.5,
        )
        with self.assertRaises(ProviderTimeoutError):
            asyncio.run(adapter.complete([ModelMessage(role="user", content="please sleep")]))

    def test_05_streaming_utf8_integrity(self):
        """Verify streaming chunks handle multi-byte UTF-8 emojis and special characters cleanly."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url=f"http://127.0.0.1:{self.port}/v1/chat/completions",
            enabled=True,
            user_authorized=True,
        )

        deltas = []
        def on_delta(chunk):
            deltas.append(chunk)

        resp = asyncio.run(adapter.complete(
            [ModelMessage(role="user", content="stream utf8")],
            options={"on_delta": on_delta, "stream": True},
        ))

        self.assertIn("🚀", resp.content)
        self.assertIn("✓", resp.content)
        self.assertEqual(resp.content, "Skyra 🚀 Agent ✓")


if __name__ == "__main__":
    unittest.main()
