#!/usr/bin/env python3
"""Independent Loopback Mock OpenAI Inference Server for Skyra Coding Agent.

SKYRA-C-25 Architecture Component:
- Standalone external process running on loopback (127.0.0.1).
- Implements OpenAI Chat Completions API (/v1/chat/completions) and Models API (/v1/models).
- Full support for:
  - Non-streaming chat completions.
  - Streaming completions via Server-Sent Events (SSE).
  - Single tool call requests with standard function schemas.
  - Multiple concurrent tool call requests.
  - Multi-turn tool execution continuation (role: "tool" responses).
  - Code proposal generation following repository inspection tool results.
  - Error simulation: HTTP 429 (rate limit), 503 (unavailable), timeouts, malformed JSON.
  - Runtime scenario configuration and request auditing (/mock/status, /mock/configure, /mock/reset).
  - Clean shutdown endpoint (/shutdown).
"""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
import sys
import threading
import time
from typing import Any, Dict, List, Optional
import urllib.parse

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("MockInferenceServer")

# Global state for dynamic test coordination
SERVER_STATE: Dict[str, Any] = {
    "request_count": 0,
    "last_request": None,
    "history": [],
    "forced_error": None,  # e.g. "429", "503", "malformed", "timeout"
    "delay_seconds": 0.0,
    "queued_responses": [],
}


class MockInferenceHandler(BaseHTTPRequestHandler):
    """HTTP request handler implementing OpenAI-compatible mock server."""

    def log_message(self, format: str, *args: Any) -> None:
        # Suppress noisy standard request logging in test runs
        if os.environ.get("MOCK_SERVER_VERBOSE"):
            super().log_message(format, *args)

    def _send_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-Mock-Error, X-Mock-Delay")

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._send_cors_headers()
        self.end_headers()

    def do_GET(self) -> None:
        parsed_url = urllib.parse.urlparse(self.path)
        path = parsed_url.path

        if path in ("/health", "/"):
            self.send_response(200)
            self._send_cors_headers()
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({
                "status": "healthy",
                "service": "skyra-mock-inference-server",
                "version": "1.0.0-c25",
                "request_count": SERVER_STATE["request_count"],
            }).encode("utf-8"))
            return

        if path == "/v1/models":
            self.send_response(200)
            self._send_cors_headers()
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            models_payload = {
                "object": "list",
                "data": [
                    {
                        "id": "mock-llama",
                        "object": "model",
                        "created": int(time.time()),
                        "owned_by": "mock-inference-system",
                        "permission": [],
                        "root": "mock-llama",
                    },
                    {
                        "id": "mock-gpt4",
                        "object": "model",
                        "created": int(time.time()),
                        "owned_by": "mock-inference-system",
                        "permission": [],
                        "root": "mock-gpt4",
                    },
                ],
            }
            self.wfile.write(json.dumps(models_payload).encode("utf-8"))
            return

        if path == "/mock/status":
            self.send_response(200)
            self._send_cors_headers()
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({
                "request_count": SERVER_STATE["request_count"],
                "forced_error": SERVER_STATE["forced_error"],
                "delay_seconds": SERVER_STATE["delay_seconds"],
                "queued_count": len(SERVER_STATE["queued_responses"]),
                "last_request": SERVER_STATE["last_request"],
            }).encode("utf-8"))
            return

        self.send_response(404)
        self.end_headers()

    def do_POST(self) -> None:
        parsed_url = urllib.parse.urlparse(self.path)
        path = parsed_url.path

        content_length = int(self.headers.get("Content-Length", 0))
        body_bytes = self.rfile.read(content_length) if content_length > 0 else b""

        if path == "/shutdown":
            self.send_response(200)
            self._send_cors_headers()
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status":"shutting_down"}')
            self.wfile.flush()
            def _delayed_shutdown(srv):
                time.sleep(0.1)
                srv.shutdown()
            threading.Thread(target=_delayed_shutdown, args=(self.server,)).start()
            return

        if path == "/mock/reset":
            SERVER_STATE["request_count"] = 0
            SERVER_STATE["last_request"] = None
            SERVER_STATE["history"].clear()
            SERVER_STATE["forced_error"] = None
            SERVER_STATE["delay_seconds"] = 0.0
            SERVER_STATE["queued_responses"].clear()
            self.send_response(200)
            self._send_cors_headers()
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status":"reset_ok"}')
            return

        if path == "/mock/configure":
            try:
                cfg = json.loads(body_bytes.decode("utf-8"))
                if "forced_error" in cfg:
                    SERVER_STATE["forced_error"] = cfg["forced_error"]
                if "delay_seconds" in cfg:
                    SERVER_STATE["delay_seconds"] = float(cfg["delay_seconds"])
                if "queue_response" in cfg:
                    SERVER_STATE["queued_responses"].append(cfg["queue_response"])
                self.send_response(200)
                self._send_cors_headers()
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"status":"configured"}')
            except Exception as exc:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(f'{{"error":"{str(exc)}"}}'.encode("utf-8"))
            return

        if path == "/v1/chat/completions":
            self._handle_chat_completions(body_bytes)
            return

        self.send_response(404)
        self.end_headers()

    def _handle_chat_completions(self, body_bytes: bytes) -> None:
        SERVER_STATE["request_count"] += 1

        try:
            req_data = json.loads(body_bytes.decode("utf-8"))
        except Exception:
            req_data = {}

        SERVER_STATE["last_request"] = req_data
        SERVER_STATE["history"].append(req_data)

        # Check header or payload error triggers
        mock_error = self.headers.get("X-Mock-Error") or SERVER_STATE.get("forced_error")
        mock_delay = float(self.headers.get("X-Mock-Delay", SERVER_STATE.get("delay_seconds", 0.0)))

        # Also inspect prompt text for simulated triggers
        messages = req_data.get("messages", [])
        last_user_content = ""
        for m in reversed(messages):
            if m.get("role") == "user":
                last_user_content = str(m.get("content", ""))
                break

        if "trigger_rate_limit" in last_user_content:
            mock_error = "429"
        elif "trigger_service_unavailable" in last_user_content:
            mock_error = "503"
        elif "trigger_malformed_json" in last_user_content:
            mock_error = "malformed"
        elif "trigger_timeout" in last_user_content:
            mock_error = "timeout"

        if mock_delay > 0:
            time.sleep(mock_delay)

        if mock_error == "timeout":
            time.sleep(4.0)
            self.send_response(504)
            self.end_headers()
            return

        if mock_error == "429":
            self.send_response(429)
            self._send_cors_headers()
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({
                "error": {
                    "message": "Rate limit exceeded on mock model provider",
                    "type": "requests_exceeded",
                    "code": 429,
                }
            }).encode("utf-8"))
            return

        if mock_error in ("502", "503", "504"):
            code = int(mock_error)
            self.send_response(code)
            self._send_cors_headers()
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({
                "error": {
                    "message": f"Service unavailable (mock {code})",
                    "type": "server_error",
                    "code": code,
                }
            }).encode("utf-8"))
            return

        if mock_error == "malformed":
            self.send_response(200)
            self._send_cors_headers()
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"choices": [{"message": {"role": "assistant", "content": "broken json... missing brace')
            return

        # Check if there is a queued custom response
        if SERVER_STATE["queued_responses"]:
            queued = SERVER_STATE["queued_responses"].pop(0)
            self.send_response(200)
            self._send_cors_headers()
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(queued).encode("utf-8"))
            return

        stream = bool(req_data.get("stream", False))
        model = req_data.get("model", "mock-llama")
        tools = req_data.get("tools", [])

        # Determine response logic based on messages and tools
        has_tool_observation = any(m.get("role") == "tool" for m in messages)
        has_assistant_tool_call = any(bool(m.get("tool_calls")) for m in messages)

        # 1. Multi-turn Agent Workflow: Tool Observation Continuation
        if has_tool_observation:
            # Model consumes tool observation results and synthesizes code proposal or continuation
            observations = [m for m in messages if m.get("role") == "tool"]
            obs_preview = "; ".join([str(o.get("content", ""))[:120] for o in observations])

            # Check if this is the C-30 order_fulfillment challenge
            is_c30_fulfillment = any(
                k in last_user_content.lower()
                for k in ("order_fulfillment", "orderprocessor", "orders/processor", "fulfillment", "order_processor")
            )
            if is_c30_fulfillment:
                has_read_processor = any(
                    "OrderProcessor" in str(o.get("content", "")) or "orders/processor.py" in str(o.get("content", "")) or "call_read_processor" in str(o.get("tool_call_id", ""))
                    for o in observations
                )
                if not has_read_processor and any("workspace_read_file" in t.get("function", {}).get("name", "") for t in tools):
                    tc = [
                        {
                            "id": "call_read_processor_01",
                            "type": "function",
                            "function": {
                                "name": "workspace_read_file",
                                "arguments": json.dumps({"path": "orders/processor.py"}),
                            },
                        },
                        {
                            "id": "call_read_test_02",
                            "type": "function",
                            "function": {
                                "name": "workspace_read_file",
                                "arguments": json.dumps({"path": "tests/test_fulfillment.py"}),
                            },
                        },
                    ]
                    self._respond_tool_calls(model, tc, stream)
                    return

                # Check if revision feedback was provided
                has_revision_feedback = any(
                    ("[HUMAN REVIEW REVISION FEEDBACK]" in (m.get("content") or ""))
                    or ("[AUTHORITATIVE_REVIEW_EVENT]" in (m.get("content") or ""))
                    or ("[REVIEW_FEEDBACK_RECORD" in (m.get("content") or ""))
                    or ("quantity" in (m.get("content") or "").lower())
                    or ("currency" in (m.get("content") or "").lower())
                    for m in messages
                )
                if has_revision_feedback:
                    prop_f1 = (
                        '"""Order Fulfillment Processing Service with Quantity Bounds and Currency."""\n'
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
                        '        if qty <= 0:\n'
                        '            return {"status": "rejected", "reason": "invalid_quantity"}\n'
                        '        if not self.catalog.reserve_stock(sku, qty):\n'
                        '            return {"status": "rejected", "reason": "out_of_stock"}\n'
                        '        is_priority = bool(order.get("priority", False))\n'
                        '        expedited_fee = 15.0 if is_priority else 0.0\n'
                        '        return {\n'
                        '            "status": "confirmed",\n'
                        '            "order_id": order["order_id"],\n'
                        '            "sku": sku,\n'
                        '            "qty": qty,\n'
                        '            "priority": is_priority,\n'
                        '            "fee": expedited_fee,\n'
                        '            "currency": "USD",\n'
                        '        }\n'
                    )
                    prop_f2 = (
                        '"""Unit tests for Order Fulfillment with Quantity Bounds and Currency."""\n'
                        'from orders.processor import OrderProcessor\n'
                        'from inventory.catalog import InventoryCatalog\n\n'
                        'def test_process_order_success():\n'
                        '    catalog = InventoryCatalog()\n'
                        '    proc = OrderProcessor(catalog)\n'
                        '    res = proc.process_order({"order_id": "ORD-001", "sku": "ITEM-A", "qty": 2})\n'
                        '    assert res["status"] == "confirmed"\n'
                        '    assert res["priority"] is False\n'
                        '    assert res["fee"] == 0.0\n'
                        '    assert res["currency"] == "USD"\n\n'
                        'def test_process_order_priority():\n'
                        '    catalog = InventoryCatalog()\n'
                        '    proc = OrderProcessor(catalog)\n'
                        '    res = proc.process_order({"order_id": "ORD-003", "sku": "ITEM-A", "qty": 1, "priority": True})\n'
                        '    assert res["status"] == "confirmed"\n'
                        '    assert res["priority"] is True\n'
                        '    assert res["fee"] == 15.0\n'
                        '    assert res["currency"] == "USD"\n\n'
                        'def test_process_order_negative_qty():\n'
                        '    catalog = InventoryCatalog()\n'
                        '    proc = OrderProcessor(catalog)\n'
                        '    res = proc.process_order({"order_id": "ORD-004", "sku": "ITEM-A", "qty": -5})\n'
                        '    assert res["status"] == "rejected"\n'
                        '    assert res["reason"] == "invalid_quantity"\n\n'
                        'def test_process_order_out_of_stock():\n'
                        '    catalog = InventoryCatalog()\n'
                        '    proc = OrderProcessor(catalog)\n'
                        '    res = proc.process_order({"order_id": "ORD-002", "sku": "ITEM-B", "qty": 100})\n'
                        '    assert res["status"] == "rejected"\n'
                        '    assert res["reason"] == "out_of_stock"\n'
                    )
                    proposal_text = (
                        "### Revised Order Fulfillment Proposal\n\n"
                        "Addressed human review feedback by adding negative/zero quantity bounds checking and USD currency output:\n"
                        "- Updated `orders/processor.py` to validate `qty > 0`.\n"
                        "- Updated `tests/test_fulfillment.py` with test_process_order_negative_qty."
                    )
                    props = [
                        {"path": "orders/processor.py", "proposed_content": prop_f1, "summary": "Revise OrderProcessor with quantity bounds check and USD currency"},
                        {"path": "tests/test_fulfillment.py", "proposed_content": prop_f2, "summary": "Revise tests for quantity bounds and currency validation"},
                    ]
                    self._respond_chat(model, proposal_text, stream, candidate_proposals=props)
                    return
                else:
                    prop_f1 = (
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
                        '        is_priority = bool(order.get("priority", False))\n'
                        '        expedited_fee = 15.0 if is_priority else 0.0\n'
                        '        return {\n'
                        '            "status": "confirmed",\n'
                        '            "order_id": order["order_id"],\n'
                        '            "sku": sku,\n'
                        '            "qty": qty,\n'
                        '            "priority": is_priority,\n'
                        '            "fee": expedited_fee,\n'
                        '        }\n'
                    )
                    prop_f2 = (
                        '"""Unit tests for Order Fulfillment."""\n'
                        'from orders.processor import OrderProcessor\n'
                        'from inventory.catalog import InventoryCatalog\n\n'
                        'def test_process_order_success():\n'
                        '    catalog = InventoryCatalog()\n'
                        '    proc = OrderProcessor(catalog)\n'
                        '    res = proc.process_order({"order_id": "ORD-001", "sku": "ITEM-A", "qty": 2})\n'
                        '    assert res["status"] == "confirmed"\n'
                        '    assert res["priority"] is False\n'
                        '    assert res["fee"] == 0.0\n\n'
                        'def test_process_order_priority():\n'
                        '    catalog = InventoryCatalog()\n'
                        '    proc = OrderProcessor(catalog)\n'
                        '    res = proc.process_order({"order_id": "ORD-003", "sku": "ITEM-A", "qty": 1, "priority": True})\n'
                        '    assert res["status"] == "confirmed"\n'
                        '    assert res["priority"] is True\n'
                        '    assert res["fee"] == 15.0\n\n'
                        'def test_process_order_out_of_stock():\n'
                        '    catalog = InventoryCatalog()\n'
                        '    proc = OrderProcessor(catalog)\n'
                        '    res = proc.process_order({"order_id": "ORD-002", "sku": "ITEM-B", "qty": 100})\n'
                        '    assert res["status"] == "rejected"\n'
                        '    assert res["reason"] == "out_of_stock"\n'
                    )
                    proposal_text = (
                        "### Order Fulfillment Solution\n\n"
                        "Implemented priority order processing with expedited fee calculation in `orders/processor.py` and test suite `tests/test_fulfillment.py`."
                    )
                    props = [
                        {"path": "orders/processor.py", "proposed_content": prop_f1, "summary": "Implement priority handling and expedited fee in OrderProcessor"},
                        {"path": "tests/test_fulfillment.py", "proposed_content": prop_f2, "summary": "Update order fulfillment tests for priority handling and fees"},
                    ]
                    self._respond_chat(model, proposal_text, stream, candidate_proposals=props)
                    return

            # Check if this is the C-26 analytics_indexer challenge
            is_c26_indexer = any(
                k in last_user_content.lower()
                for k in ("analytics_indexer", "filter_by_priority", "eventindexengine", "indexer/engine.py")
            )
            if is_c26_indexer:
                has_read_tool = any(
                    "EventIndexEngine" in str(o.get("content", "")) or "call_read_engine" in str(o.get("tool_call_id", ""))
                    for o in observations
                )
                if not has_read_tool and any("workspace_read_file" in t.get("function", {}).get("name", "") for t in tools):
                    tc = [
                        {
                            "id": "call_read_engine_02",
                            "type": "function",
                            "function": {
                                "name": "workspace_read_file",
                                "arguments": json.dumps({"path": "indexer/engine.py"}),
                            },
                        }
                    ]
                    self._respond_tool_calls(model, tc, stream)
                    return

                proposal_text = (
                    "### Analytics Indexer Repository Analysis\n\n"
                    f"Observed repository structure and engine source: {obs_preview}\n\n"
                    "### Proposed Solution\n"
                    "I have analyzed `indexer/engine.py` and implemented the requested `filter_by_priority` feature:\n"
                    "- Added `filter_by_priority(min_priority: int) -> list` to `EventIndexEngine`.\n"
                    "- Filtered events matching or exceeding the minimum priority threshold.\n"
                    "- Bounded modifications to `indexer/engine.py` and verified immutability of decoys.\n\n"
                    "```python\n"
                    "# Proposed method in EventIndexEngine\n"
                    "def filter_by_priority(self, min_priority: int) -> list:\n"
                    "    return [e for e in self.events if e.get('priority', 0) >= min_priority]\n"
                    "```\n"
                )
                self._respond_chat(model, proposal_text, stream)
                return

            proposal_text = (
                "### Repository Analysis Summary\n\n"
                f"Observed repository structure via tool execution: {obs_preview}\n\n"
                "### Proposed Solution\n"
                "I have analyzed the project structure and identified the necessary code modifications:\n"
                "- Added robust validation for incoming telemetry metrics.\n"
                "- Resolved ambiguity in exporter dispatch.\n"
                "- Ensured all existing regression contracts remain intact.\n\n"
                "```python\n"
                "# Proposed modifications\n"
                "def validate_telemetry_payload(payload: dict) -> bool:\n"
                "    return bool(payload and 'metric_name' in payload and 'value' in payload)\n"
                "```\n"
            )
            self._respond_chat(model, proposal_text, stream)
            return

        # 2. Capability negotiation probe patterns
        if last_user_content == "ping":
            self._respond_chat(model, "pong", stream)
            return

        if "diagnostic_ping_tool" in last_user_content and "diagnostic_echo_tool" in last_user_content:
            # Multi-tool probe
            tool_calls = [
                {
                    "id": "call_mock_ping_001",
                    "type": "function",
                    "function": {
                        "name": "diagnostic_ping_tool",
                        "arguments": json.dumps({"query": "ping"}),
                    },
                },
                {
                    "id": "call_mock_echo_002",
                    "type": "function",
                    "function": {
                        "name": "diagnostic_echo_tool",
                        "arguments": json.dumps({"text": "pong"}),
                    },
                },
            ]
            self._respond_tool_calls(model, tool_calls, stream)
            return

        if "diagnostic_ping_tool" in last_user_content:
            # Single tool probe
            tool_calls = [
                {
                    "id": "call_mock_ping_001",
                    "type": "function",
                    "function": {
                        "name": "diagnostic_ping_tool",
                        "arguments": json.dumps({"query": "ping"}),
                    },
                }
            ]
            self._respond_tool_calls(model, tool_calls, stream)
            return

        if "count from 1 to 3" in last_user_content.lower():
            self._respond_stream_counter(model)
            return

        # 3. Tool Call Requests (Turn 1)
        if tools:
            tool_names = [t.get("function", {}).get("name") for t in tools]

            if "workspace_list_files" in tool_names:
                tc = [
                    {
                        "id": "call_c25_list_files_01",
                        "type": "function",
                        "function": {
                            "name": "workspace_list_files",
                            "arguments": json.dumps({"path": "."}),
                        },
                    }
                ]
                self._respond_tool_calls(model, tc, stream)
                return

            if "diagnostic_ping_tool" in tool_names:
                tc = [
                    {
                        "id": "call_c25_probe_tool_01",
                        "type": "function",
                        "function": {
                            "name": "diagnostic_ping_tool",
                            "arguments": json.dumps({"query": "status"}),
                        },
                    }
                ]
                self._respond_tool_calls(model, tc, stream)
                return

        # Default conversational response
        default_reply = (
            f"Mock Inference Model ({model}) processed user request: '{last_user_content[:60]}'. "
            "Ready for repository inspection and coding tool orchestration."
        )
        self._respond_chat(model, default_reply, stream)

    def _respond_chat(
        self,
        model: str,
        content: str,
        stream: bool,
        candidate_proposals: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        if stream:
            self.send_response(200)
            self._send_cors_headers()
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()

            # Split into chunks
            words = content.split(" ")
            for i, word in enumerate(words):
                delta = word + (" " if i < len(words) - 1 else "")
                chunk = {
                    "id": f"chatcmpl-mock-{int(time.time()*1000)}",
                    "object": "chat.completion.chunk",
                    "created": int(time.time()),
                    "model": model,
                    "choices": [
                        {
                            "index": 0,
                            "delta": {"content": delta},
                            "finish_reason": None,
                        }
                    ],
                }
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode("utf-8"))
                self.wfile.flush()

            final_delta: Dict[str, Any] = {}
            if candidate_proposals:
                final_delta["candidate_proposals"] = candidate_proposals

            final_chunk = {
                "id": f"chatcmpl-mock-{int(time.time()*1000)}",
                "object": "chat.completion.chunk",
                "created": int(time.time()),
                "model": model,
                "choices": [
                    {
                        "index": 0,
                        "delta": final_delta,
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 12,
                    "completion_tokens": len(words),
                    "total_tokens": 12 + len(words),
                },
                "candidate_proposals": candidate_proposals or [],
            }
            self.wfile.write(f"data: {json.dumps(final_chunk)}\n\n".encode("utf-8"))
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
        else:
            self.send_response(200)
            self._send_cors_headers()
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            msg_obj: Dict[str, Any] = {
                "role": "assistant",
                "content": content,
            }
            if candidate_proposals:
                msg_obj["candidate_proposals"] = candidate_proposals
            resp = {
                "id": f"chatcmpl-mock-{int(time.time()*1000)}",
                "object": "chat.completion",
                "created": int(time.time()),
                "model": model,
                "choices": [
                    {
                        "index": 0,
                        "message": msg_obj,
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 15,
                    "completion_tokens": 30,
                    "total_tokens": 45,
                },
                "candidate_proposals": candidate_proposals or [],
            }
            self.wfile.write(json.dumps(resp).encode("utf-8"))

    def _respond_tool_calls(self, model: str, tool_calls: List[Dict[str, Any]], stream: bool) -> None:
        if stream:
            self.send_response(200)
            self._send_cors_headers()
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()

            # Stream tool call headers then arguments
            for i, tc in enumerate(tool_calls):
                start_chunk = {
                    "id": f"chatcmpl-mock-{int(time.time()*1000)}",
                    "object": "chat.completion.chunk",
                    "created": int(time.time()),
                    "model": model,
                    "choices": [
                        {
                            "index": 0,
                            "delta": {
                                "tool_calls": [
                                    {
                                        "index": i,
                                        "id": tc["id"],
                                        "type": "function",
                                        "function": {
                                            "name": tc["function"]["name"],
                                            "arguments": tc["function"]["arguments"][:5],
                                        },
                                    }
                                ]
                            },
                            "finish_reason": None,
                        }
                    ],
                }
                self.wfile.write(f"data: {json.dumps(start_chunk)}\n\n".encode("utf-8"))

                # Stream remaining arguments
                rest_chunk = {
                    "id": f"chatcmpl-mock-{int(time.time()*1000)}",
                    "object": "chat.completion.chunk",
                    "created": int(time.time()),
                    "model": model,
                    "choices": [
                        {
                            "index": 0,
                            "delta": {
                                "tool_calls": [
                                    {
                                        "index": i,
                                        "function": {
                                            "arguments": tc["function"]["arguments"][5:],
                                        },
                                    }
                                ]
                            },
                            "finish_reason": None,
                        }
                    ],
                }
                self.wfile.write(f"data: {json.dumps(rest_chunk)}\n\n".encode("utf-8"))

            end_chunk = {
                "id": f"chatcmpl-mock-{int(time.time()*1000)}",
                "object": "chat.completion.chunk",
                "created": int(time.time()),
                "model": model,
                "choices": [
                    {
                        "index": 0,
                        "delta": {},
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": {
                    "prompt_tokens": 20,
                    "completion_tokens": 15,
                    "total_tokens": 35,
                },
            }
            self.wfile.write(f"data: {json.dumps(end_chunk)}\n\n".encode("utf-8"))
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
        else:
            self.send_response(200)
            self._send_cors_headers()
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            resp = {
                "id": f"chatcmpl-mock-{int(time.time()*1000)}",
                "object": "chat.completion",
                "created": int(time.time()),
                "model": model,
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": tool_calls,
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": {
                    "prompt_tokens": 20,
                    "completion_tokens": 15,
                    "total_tokens": 35,
                },
            }
            self.wfile.write(json.dumps(resp).encode("utf-8"))

    def _respond_stream_counter(self, model: str) -> None:
        self.send_response(200)
        self._send_cors_headers()
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()

        for num in ("1", " 2", " 3"):
            chunk = {
                "id": f"chatcmpl-mock-{int(time.time()*1000)}",
                "object": "chat.completion.chunk",
                "created": int(time.time()),
                "model": model,
                "choices": [
                    {
                        "index": 0,
                        "delta": {"content": num},
                        "finish_reason": None,
                    }
                ],
            }
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode("utf-8"))
            self.wfile.flush()

        final = {
            "id": f"chatcmpl-mock-{int(time.time()*1000)}",
            "object": "chat.completion.chunk",
            "created": int(time.time()),
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "delta": {},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8},
        }
        self.wfile.write(f"data: {json.dumps(final)}\n\n".encode("utf-8"))
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()


def run_server(host: str = "127.0.0.1", port: int = 49900) -> None:
    # Ensure loopback only
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError(f"Loopback host required, got: {host}")

    server_address = (host, port)
    httpd = ThreadingHTTPServer(server_address, MockInferenceHandler)
    logger.info(f"Mock inference server listening on http://{host}:{port}")

    # Write port/PID file to .runtime if exists
    runtime_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".runtime"))
    if os.path.exists(runtime_dir):
        pid_file = os.path.join(runtime_dir, "mock_inference_server.json")
        try:
            with open(pid_file, "w", encoding="utf-8") as f:
                json.dump({"pid": os.getpid(), "host": host, "port": port}, f)
        except Exception:
            pass

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        logger.info("Mock inference server stopped via KeyboardInterrupt.")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Independent Mock OpenAI Inference Server")
    parser.add_argument("--host", default="127.0.0.1", help="Loopback host to bind (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=49900, help="Port to listen on (default: 49900)")
    args = parser.parse_args()
    run_server(args.host, args.port)
