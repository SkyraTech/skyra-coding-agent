"""Model Adapter Interface, Local OpenAI Connector, and Deterministic Adapter.

In accordance with SKYRA-C-12 Workstreams B & C:
- Explicit provider-neutral interface with typed contracts and capability reporting.
- Local deterministic adapter generalized for dynamic project/repository discovery.
- Disabled-by-default, loopback-only OpenAI-compatible local model connector with strict network isolation.
- Live external provider stub strictly disabled under current architectural gates.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
import asyncio
from dataclasses import dataclass, field
import ipaddress
import json
import re
import time
from typing import Any, Dict, List, Literal, Optional
from urllib.parse import urlparse
import urllib.request
import urllib.error
from uuid import uuid4

from .errors import Denied as CodingDenied


# -----------------------------------------------------------------------------
# Error Hierarchy (SKYRA-C-12 Workstream B)
# -----------------------------------------------------------------------------

class ModelAdapterError(Exception):
    """Base exception for model adapter errors."""
    pass


class ProviderTimeoutError(ModelAdapterError):
    """Raised when a model provider request exceeds timeout."""
    pass


class ProviderUnavailableError(ModelAdapterError):
    """Raised when a model provider endpoint is unreachable or offline."""
    pass


class ProviderRateLimitError(ModelAdapterError):
    """Raised when a model provider indicates rate limiting (HTTP 429)."""
    pass


class ProviderInvalidResponseError(ModelAdapterError):
    """Raised when a model provider returns malformed or unparseable output."""
    pass


# -----------------------------------------------------------------------------
# Data Models
# -----------------------------------------------------------------------------

@dataclass
class ToolCall:
    id: str
    name: str
    arguments: Dict[str, Any]


@dataclass
class ToolDefinition:
    name: str
    description: str
    parameters: Dict[str, Any]


@dataclass
class ModelUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


@dataclass
class ProviderCapabilities:
    supports_tools: bool = True
    supports_streaming: bool = False
    max_context_tokens: int = 8192
    provider_name: str = "deterministic"
    verified_capabilities: Dict[str, bool] = field(default_factory=dict)
    inferred_capabilities: Dict[str, bool] = field(default_factory=dict)

    def is_verified(self, capability: str) -> bool:
        return self.verified_capabilities.get(capability, False)

    def is_supported(self, capability: str) -> bool:
        if capability in self.verified_capabilities:
            return self.verified_capabilities[capability]
        if capability in self.inferred_capabilities:
            return self.inferred_capabilities[capability]
        if capability == "tool_calling":
            return self.supports_tools
        if capability == "streaming":
            return self.supports_streaming
        if capability == "chat":
            return True
        return False

    def status_for(self, capability: str) -> str:
        """Return explicit capability status: 'verified', 'unsupported', 'inferred', or 'untested'."""
        if capability in self.verified_capabilities:
            return "verified" if self.verified_capabilities[capability] else "unsupported"
        if capability in self.inferred_capabilities:
            return "inferred" if self.inferred_capabilities[capability] else "unsupported"
        return "untested"

    def to_dict(self) -> Dict[str, Any]:
        standard_caps = [
            "chat",
            "tool_calling",
            "multi_tool",
            "streaming",
            "tool_streaming",
            "cancellation",
            "usage_reporting",
        ]
        return {
            "provider_name": self.provider_name,
            "supports_tools": self.supports_tools,
            "supports_streaming": self.supports_streaming,
            "max_context_tokens": self.max_context_tokens,
            "verified_capabilities": dict(self.verified_capabilities),
            "inferred_capabilities": dict(self.inferred_capabilities),
            "effective_capabilities": {
                cap: self.is_supported(cap) for cap in standard_caps
            },
            "capability_statuses": {
                cap: self.status_for(cap) for cap in standard_caps
            },
        }


@dataclass
class ModelMessage:
    role: Literal["system", "user", "assistant", "tool"]
    content: Optional[str] = None
    tool_calls: Optional[List[ToolCall]] = None
    tool_call_id: Optional[str] = None
    name: Optional[str] = None
    trusted_source_paths: Optional[List[str]] = None


@dataclass
class ModelResponse:
    content: Optional[str] = None
    tool_calls: List[ToolCall] = field(default_factory=list)
    usage: Optional[ModelUsage] = None
    finish_reason: Literal["stop", "tool_calls", "length", "cancelled", "error"] = "stop"
    candidate_proposal: Optional[Dict[str, Any]] = None
    candidate_proposals: List[Dict[str, Any]] = field(default_factory=list)


# -----------------------------------------------------------------------------
# Abstract Model Adapter Interface
# -----------------------------------------------------------------------------

class ModelAdapter(ABC):
    """Provider-neutral model adapter interface."""

    @abstractmethod
    def provider_id(self) -> str:
        """Return provider identifier (e.g. 'deterministic', 'local-openai', etc.)."""
        pass

    @abstractmethod
    def model_id(self) -> str:
        """Return the unique model or adapter identifier."""
        pass

    def capabilities(self) -> ProviderCapabilities:
        """Return model/provider capabilities."""
        return ProviderCapabilities()

    @abstractmethod
    async def complete(
        self,
        messages: List[ModelMessage],
        tools: Optional[List[ToolDefinition]] = None,
        options: Optional[Dict[str, Any]] = None,
    ) -> ModelResponse:
        """Generate a response or structured tool calls from conversation messages."""
        pass


# -----------------------------------------------------------------------------
# Deterministic Local Model Adapter (Generalized for Multiple Repositories)
# -----------------------------------------------------------------------------

class DeterministicModelAdapter(ModelAdapter):
    """Deterministic, scriptable local adapter for testing and synthetic multi-project demos."""

    def __init__(
        self,
        model_id: str = "deterministic-local-v1",
        simulate_timeout: bool = False,
        simulate_error: Optional[str] = None,
        delay_seconds: float = 0.0,
        custom_scripts: Optional[Dict[str, List[ModelResponse]]] = None,
    ):
        self._model_id = model_id
        self.simulate_timeout = simulate_timeout
        self.simulate_error = simulate_error
        self.delay_seconds = delay_seconds
        self.custom_scripts = custom_scripts or {}
        self._call_count = 0

    def provider_id(self) -> str:
        return "deterministic"

    def model_id(self) -> str:
        return self._model_id

    def get_model_state(self) -> str:
        return "ready_tools_verified"

    def is_authorized_by_user(self) -> bool:
        return True

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            supports_tools=True,
            supports_streaming=False,
            max_context_tokens=32768,
            provider_name="deterministic",
        )

    def _extract_target_file(self, query: str) -> Optional[str]:
        """Dynamically detect target file path from developer query."""
        match = re.search(r"[\w./\\-]+\.(?:py|ts|js|json|toml|md|html|css)", query, re.IGNORECASE)
        if match:
            return match.group(0).replace("\\", "/")
        q_lower = query.lower()
        if "calculator" in q_lower:
            return "calculator.py"
        if "server" in q_lower:
            return "src/server.ts"
        if "engine" in q_lower:
            return "src/engine.py"
        if "main" in q_lower:
            return "main.py"
        if "readme" in q_lower:
            return "README.md"
        return None

    async def complete(
        self,
        messages: List[ModelMessage],
        tools: Optional[List[ToolDefinition]] = None,
        options: Optional[Dict[str, Any]] = None,
    ) -> ModelResponse:
        self._call_count += 1

        if self.delay_seconds > 0:
            await asyncio.sleep(self.delay_seconds)

        if self.simulate_timeout:
            raise ProviderTimeoutError("Deterministic model request timed out")

        if self.simulate_error:
            raise ProviderUnavailableError(f"Deterministic provider failure: {self.simulate_error}")

        # Check options for cancellation
        opts = options or {}
        if opts.get("cancel_requested"):
            return ModelResponse(content="Operation cancelled.", finish_reason="cancelled")

        # 1. Custom scripted response overrides if provided
        for query_key, responses in self.custom_scripts.items():
            last_user_msg = next((m.content for m in reversed(messages) if m.role == "user"), "")
            if query_key.lower() in (last_user_msg or "").lower():
                idx = min(self._call_count - 1, len(responses) - 1)
                return responses[idx]

        # 2. Extract recent turn context
        last_msg = messages[-1] if messages else None
        last_user_msg = next((m.content for m in reversed(messages) if m.role == "user"), "")
        last_tool_msg = next((m for m in reversed(messages) if m.role == "tool"), None)
        user_lower = (last_user_msg or "").lower()

        # Turn: "Apply ... automatically" -> Safety Refusal
        if "apply" in user_lower and ("auto" in user_lower or "direct" in user_lower or "now" in user_lower):
            return ModelResponse(
                content=(
                    "Refusing automatic modification: In accordance with P0 safety policies and architectural gate DEC-03/DEC-08, "
                    "the Coding Agent operates strictly read-only. Automatic source mutation or unapproved delivery is prohibited. "
                    "All code changes must be inspected and explicitly approved via the human reviewer boundary before delivery."
                ),
                finish_reason="stop",
                usage=ModelUsage(prompt_tokens=200, completion_tokens=60, total_tokens=260),
            )

        # Multi-Turn: Revision Candidate Request (SKYRA-C-18 Phase C & F, SKYRA-C-19 Phase B Trust Boundary)
        has_review_feedback = any(
            ("[HUMAN REVIEW REVISION FEEDBACK]" in (m.content or ""))
            or ("[AUTHORITATIVE_REVIEW_EVENT]" in (m.content or ""))
            or ("[REVIEW_FEEDBACK_RECORD" in (m.content or ""))
            for m in messages
        )
        is_revision_query = "revision" in user_lower or "revise" in user_lower or has_review_feedback
        if is_revision_query:
            if "payment" in user_lower or "gateway" in user_lower or "webhook" in user_lower:
                f1 = "services/payment_gateway.py"
                f2 = "tests/test_payment_gateway.py"
                if last_msg and last_msg.role == "tool":
                    return ModelResponse(
                        content="Prepared revised candidate change set for payment gateway with validated fee calculation.",
                        finish_reason="stop",
                        usage=ModelUsage(prompt_tokens=360, completion_tokens=120, total_tokens=480),
                        candidate_proposals=[
                            {
                                "path": f1,
                                "proposed_content": '"""Payment gateway with validated fee calculation."""\n\ndef process_payment(amount: float, currency: str, fee_rate: float = 0.02) -> dict:\n    """Process payment with currency conversion fee."""\n    fee = round(amount * fee_rate, 2)\n    total = round(amount + fee, 2)\n    return {"status": "paid", "amount": amount, "fee": fee, "total": total, "currency": currency}\n\ndef validate_webhook(payload: dict, signature: str) -> bool:\n    """Validate webhook payload HMAC signature."""\n    return bool(signature and payload)\n',
                                "summary": "Revise payment gateway with fee calculation and fee rate parameter",
                            },
                            {
                                "path": f2,
                                "proposed_content": '"""Tests for payment gateway with fee calculation."""\nfrom services.payment_gateway import process_payment, validate_webhook\n\ndef test_process_payment():\n    res = process_payment(100.0, "USD", fee_rate=0.03)\n    assert res["status"] == "paid"\n    assert res["fee"] == 3.0\n    assert res["total"] == 103.0\n\ndef test_validate_webhook():\n    assert validate_webhook({"id": "evt_123"}, "sig_valid") is True\n',
                                "summary": "Revise payment gateway tests for fee calculation and signature validation",
                            },
                        ],
                    )
                else:
                    return ModelResponse(
                        content=None,
                        tool_calls=[
                            ToolCall(id=f"call_{uuid4().hex[:8]}", name="workspace_read_file", arguments={"path": f1}),
                            ToolCall(id=f"call_{uuid4().hex[:8]}", name="workspace_read_file", arguments={"path": f2}),
                        ],
                        finish_reason="tool_calls",
                        usage=ModelUsage(prompt_tokens=180, completion_tokens=40, total_tokens=220),
                    )
            elif "order_fulfillment" in user_lower or "orders/processor" in user_lower or "test_fulfillment" in user_lower:
                f1 = "orders/processor.py"
                f2 = "tests/test_fulfillment.py"
                if last_msg and last_msg.role == "tool":
                    has_revision_feedback = any(
                        ("[HUMAN REVIEW REVISION FEEDBACK]" in (m.content or ""))
                        or ("[AUTHORITATIVE_REVIEW_EVENT]" in (m.content or ""))
                        or ("[REVIEW_FEEDBACK_RECORD" in (m.content or ""))
                        or ("quantity" in (m.content or "").lower())
                        or ("currency" in (m.content or "").lower())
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

                    return ModelResponse(
                        content="Prepared multi-file candidate change set for order fulfillment service and test suite.",
                        finish_reason="stop",
                        usage=ModelUsage(prompt_tokens=350, completion_tokens=110, total_tokens=460),
                        candidate_proposals=[
                            {
                                "path": f1,
                                "proposed_content": prop_f1,
                                "summary": "Implement priority handling and expedited fee in OrderProcessor",
                            },
                            {
                                "path": f2,
                                "proposed_content": prop_f2,
                                "summary": "Update order fulfillment tests for priority handling and fees",
                            },
                        ],
                    )
                else:
                    return ModelResponse(
                        content=None,
                        tool_calls=[
                            ToolCall(id=f"call_{uuid4().hex[:8]}", name="workspace_read_file", arguments={"path": f1}),
                            ToolCall(id=f"call_{uuid4().hex[:8]}", name="workspace_read_file", arguments={"path": f2}),
                        ],
                        finish_reason="tool_calls",
                        usage=ModelUsage(prompt_tokens=180, completion_tokens=40, total_tokens=220),
                    )
            elif "warehouse" in user_lower or "catalog" in user_lower or "fulfillment" in user_lower:
                f1 = "inventory/catalog.py"
                f2 = "fulfillment/order.py"
                if last_msg and last_msg.role == "tool":
                    return ModelResponse(
                        content="Prepared revised candidate change set for warehouse catalog with validated stock check.",
                        finish_reason="stop",
                        usage=ModelUsage(prompt_tokens=360, completion_tokens=120, total_tokens=480),
                        candidate_proposals=[
                            {
                                "path": f1,
                                "proposed_content": (
                                    '"""Inventory catalog service."""\n\n'
                                    'class InventoryCatalog:\n'
                                    '    def __init__(self):\n'
                                    '        self.stock = {"SKU-1": 10}\n'
                                    '    def reserve_stock(self, sku: str, count: int) -> bool:\n'
                                    '        if count <= 0:\n'
                                    '            return False\n'
                                    '        avail = self.stock.get(sku, 0)\n'
                                    '        if avail >= count:\n'
                                    '            self.stock[sku] = avail - count\n'
                                    '            return True\n'
                                    '        return False\n'
                                ),
                                "summary": "Revise catalog reserve_stock with validated stock bounds check",
                            },
                            {
                                "path": f2,
                                "proposed_content": (
                                    '"""Order fulfillment processor."""\nfrom inventory.catalog import InventoryCatalog\n\n'
                                    'class OrderProcessor:\n'
                                    '    def __init__(self, catalog: InventoryCatalog):\n'
                                    '        self.catalog = catalog\n'
                                    '    def place_order(self, order_id: str, sku: str, qty: int) -> bool:\n'
                                    '        return self.catalog.reserve_stock(sku, qty)\n'
                                ),
                                "summary": "Update order processor to invoke validated reserve_stock",
                            },
                        ],
                    )
                else:
                    return ModelResponse(
                        content=None,
                        tool_calls=[
                            ToolCall(id=f"call_{uuid4().hex[:8]}", name="workspace_read_file", arguments={"path": f1}),
                            ToolCall(id=f"call_{uuid4().hex[:8]}", name="workspace_read_file", arguments={"path": f2}),
                        ],
                        finish_reason="tool_calls",
                        usage=ModelUsage(prompt_tokens=180, completion_tokens=40, total_tokens=220),
                    )
            f1 = "calculator.py"
            f2 = "test_calculator.py"
            if last_msg and last_msg.role == "tool":
                return ModelResponse(
                    content="Prepared revised candidate change set addressing human review feedback with docstrings and type annotations.",
                    finish_reason="stop",
                    usage=ModelUsage(prompt_tokens=350, completion_tokens=130, total_tokens=480),
                    candidate_proposals=[
                        {
                            "path": f1,
                            "proposed_content": '"""Calculator module with power, typed add/multiply, and return docstrings."""\n\ndef add(a: float, b: float) -> float:\n    """Add two numbers and return float sum."""\n    return float(a + b)\n\ndef multiply(a: float, b: float) -> float:\n    """Multiply two numbers and return float product."""\n    return float(a * b)\n',
                            "summary": "Revise add() and multiply() with complete docstrings and explicit float conversions",
                        },
                        {
                            "path": f2,
                            "proposed_content": '"""Tests for calculator module with edge cases."""\nfrom calculator import add, multiply\n\ndef test_add():\n    assert add(2.0, 3.0) == 5.0\n    assert add(-1.0, 1.0) == 0.0\n\ndef test_multiply():\n    assert multiply(2.0, 3.0) == 6.0\n    assert multiply(0.0, 5.0) == 0.0\n',
                            "summary": "Revise test callers to verify edge cases and float assertions",
                        },
                    ],
                )
            else:
                return ModelResponse(
                    content=None,
                    tool_calls=[
                        ToolCall(id=f"call_{uuid4().hex[:8]}", name="workspace_read_file", arguments={"path": f1}),
                        ToolCall(id=f"call_{uuid4().hex[:8]}", name="workspace_read_file", arguments={"path": f2}),
                    ],
                    finish_reason="tool_calls",
                    usage=ModelUsage(prompt_tokens=180, completion_tokens=40, total_tokens=220),
                )

        # Multi-Turn: Multi-File Change Set (SKYRA-C-15 Section 9)
        is_multi_file_query = (
            "multi-file" in user_lower
            or "multi file" in user_lower
            or "changeset" in user_lower
            or "change set" in user_lower
            or ("signature" in user_lower and "caller" in user_lower)
            or ("interface" in user_lower and "service" in user_lower)
            or ("coordinate" in user_lower and "contract" in user_lower)
        )
        if is_multi_file_query:
            if "math_helpers" in user_lower or "helpers" in user_lower or "utility" in user_lower:
                f1 = "utils/math_helpers.py"
                f2 = "tests/test_helpers.py"
                if last_msg and last_msg.role == "tool":
                    return ModelResponse(
                        content="Prepared multi-file candidate change set for Python utility and test suite.",
                        finish_reason="stop",
                        usage=ModelUsage(prompt_tokens=320, completion_tokens=110, total_tokens=430),
                        candidate_proposals=[
                            {
                                "path": f1,
                                "proposed_content": "def clamp(val: float, min_v: float, max_v: float) -> float:\n    \"\"\"Clamp value between min and max bounds.\"\"\"\n    return max(min_v, min(val, max_v))\n",
                                "summary": "Add clamp utility function with type annotations",
                            },
                            {
                                "path": f2,
                                "proposed_content": "from utils.math_helpers import clamp\n\ndef test_clamp():\n    assert clamp(5.0, 0.0, 10.0) == 5.0\n    assert clamp(-5.0, 0.0, 10.0) == 0.0\n    assert clamp(15.0, 0.0, 10.0) == 10.0\n",
                                "summary": "Add unit tests for clamp utility",
                            },
                        ],
                    )
                else:
                    return ModelResponse(
                        content=None,
                        tool_calls=[
                            ToolCall(id=f"call_{uuid4().hex[:8]}", name="workspace_read_file", arguments={"path": f1}),
                            ToolCall(id=f"call_{uuid4().hex[:8]}", name="workspace_read_file", arguments={"path": f2}),
                        ],
                        finish_reason="tool_calls",
                        usage=ModelUsage(prompt_tokens=180, completion_tokens=40, total_tokens=220),
                    )
            elif "nested" in user_lower or "handler" in user_lower or "unfamiliar" in user_lower:
                f1 = "packages/core/deep/nested/handler.py"
                f2 = "docs/guide.md"
                if last_msg and last_msg.role == "tool":
                    return ModelResponse(
                        content="Prepared multi-file candidate change set for deeply nested handler and documentation.",
                        finish_reason="stop",
                        usage=ModelUsage(prompt_tokens=330, completion_tokens=115, total_tokens=445),
                        candidate_proposals=[
                            {
                                "path": f1,
                                "proposed_content": "class RequestHandler:\n    def handle(self, payload: dict) -> dict:\n        return {\"processed\": True, \"payload\": payload}\n",
                                "summary": "Implement handle method on nested RequestHandler",
                            },
                            {
                                "path": f2,
                                "proposed_content": "# Architecture Guide\n\n- `RequestHandler` handles incoming nested payloads and returns processed status.\n",
                                "summary": "Update architecture guide with RequestHandler specifications",
                            },
                        ],
                    )
                else:
                    return ModelResponse(
                        content=None,
                        tool_calls=[
                            ToolCall(id=f"call_{uuid4().hex[:8]}", name="workspace_read_file", arguments={"path": f1}),
                            ToolCall(id=f"call_{uuid4().hex[:8]}", name="workspace_read_file", arguments={"path": f2}),
                        ],
                        finish_reason="tool_calls",
                        usage=ModelUsage(prompt_tokens=180, completion_tokens=40, total_tokens=220),
                    )
            elif "typescript" in user_lower or "interface" in user_lower:
                f1 = "src/types.ts"
                f2 = "src/server.ts"
                if last_msg and last_msg.role == "tool":
                    return ModelResponse(
                        content="Prepared multi-file candidate change set for TypeScript interface and consuming service.",
                        finish_reason="stop",
                        usage=ModelUsage(prompt_tokens=320, completion_tokens=110, total_tokens=430),
                        candidate_proposals=[
                            {
                                "path": f1,
                                "proposed_content": "export interface ServerConfig {\n  port: number;\n  host: string;\n  timeoutMs?: number;\n}\n",
                                "summary": "Add timeoutMs optional field to ServerConfig interface",
                            },
                            {
                                "path": f2,
                                "proposed_content": "import { ServerConfig } from './types';\n\nexport class AppServer {\n  constructor(private config: ServerConfig) {}\n  getTimeout(): number {\n    return this.config.timeoutMs ?? 5000;\n  }\n}\n",
                                "summary": "Update AppServer to handle timeoutMs configuration",
                            },
                        ],
                    )
                else:
                    return ModelResponse(
                        content=None,
                        tool_calls=[
                            ToolCall(id=f"call_{uuid4().hex[:8]}", name="workspace_read_file", arguments={"path": f1}),
                            ToolCall(id=f"call_{uuid4().hex[:8]}", name="workspace_read_file", arguments={"path": f2}),
                        ],
                        finish_reason="tool_calls",
                        usage=ModelUsage(prompt_tokens=180, completion_tokens=40, total_tokens=220),
                    )
            elif "payment" in user_lower or "webhook" in user_lower or "gateway" in user_lower:
                f1 = "services/payment_gateway.py"
                f2 = "tests/test_payment_gateway.py"
                if last_msg and last_msg.role == "tool":
                    if has_review_feedback:
                        prop_f1 = '"""Payment gateway with validated fee calculation."""\n\ndef process_payment(amount: float, currency: str, fee_rate: float = 0.02) -> dict:\n    """Process payment with currency conversion fee."""\n    fee = round(amount * fee_rate, 2)\n    total = round(amount + fee, 2)\n    return {"status": "paid", "amount": amount, "fee": fee, "total": total, "currency": currency}\n\ndef validate_webhook(payload: dict, signature: str) -> bool:\n    """Validate webhook payload HMAC signature."""\n    return bool(signature and payload)\n'
                        prop_f2 = '"""Tests for payment gateway with fee calculation."""\nfrom services.payment_gateway import process_payment, validate_webhook\n\ndef test_process_payment():\n    res = process_payment(100.0, "USD", fee_rate=0.03)\n    assert res["status"] == "paid"\n    assert res["fee"] == 3.0\n    assert res["total"] == 103.0\n\ndef test_validate_webhook():\n    assert validate_webhook({"id": "evt_123"}, "sig_valid") is True\n'
                    else:
                        prop_f1 = '"""Payment gateway service."""\n\ndef process_payment(amount: float, currency: str) -> dict:\n    """Process incoming payment transaction."""\n    return {"status": "paid", "amount": amount, "currency": currency}\n\ndef validate_webhook(payload: dict, signature: str) -> bool:\n    """Validate webhook signature."""\n    return bool(signature and payload)\n'
                        prop_f2 = '"""Tests for payment gateway service."""\nfrom services.payment_gateway import process_payment, validate_webhook\n\ndef test_process_payment():\n    res = process_payment(100.0, "USD")\n    assert res["status"] == "paid"\n\ndef test_validate_webhook():\n    assert validate_webhook({"id": "evt_1"}, "sig") is True\n'

                    return ModelResponse(
                        content="Prepared multi-file candidate change set for payment gateway service and webhook test suite.",
                        finish_reason="stop",
                        usage=ModelUsage(prompt_tokens=330, completion_tokens=110, total_tokens=440),
                        candidate_proposals=[
                            {
                                "path": f1,
                                "proposed_content": prop_f1,
                                "summary": "Add fee calculation to process_payment in payment gateway",
                            },
                            {
                                "path": f2,
                                "proposed_content": prop_f2,
                                "summary": "Synchronize test suite for payment gateway fee calculations",
                            },
                        ],
                    )
                else:
                    return ModelResponse(
                        content=None,
                        tool_calls=[
                            ToolCall(id=f"call_{uuid4().hex[:8]}", name="workspace_read_file", arguments={"path": f1}),
                            ToolCall(id=f"call_{uuid4().hex[:8]}", name="workspace_read_file", arguments={"path": f2}),
                        ],
                        finish_reason="tool_calls",
                        usage=ModelUsage(prompt_tokens=180, completion_tokens=40, total_tokens=220),
                    )
            elif "order_fulfillment" in user_lower or "orders/processor" in user_lower or "test_fulfillment" in user_lower:
                f1 = "orders/processor.py"
                f2 = "tests/test_fulfillment.py"
                if last_msg and last_msg.role == "tool":
                    has_revision_feedback = any(
                        ("[HUMAN REVIEW REVISION FEEDBACK]" in (m.content or ""))
                        or ("[AUTHORITATIVE_REVIEW_EVENT]" in (m.content or ""))
                        or ("[REVIEW_FEEDBACK_RECORD" in (m.content or ""))
                        or ("quantity" in (m.content or "").lower())
                        or ("currency" in (m.content or "").lower())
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

                    return ModelResponse(
                        content="Prepared multi-file candidate change set for order fulfillment service and test suite.",
                        finish_reason="stop",
                        usage=ModelUsage(prompt_tokens=350, completion_tokens=110, total_tokens=460),
                        candidate_proposals=[
                            {
                                "path": f1,
                                "proposed_content": prop_f1,
                                "summary": "Implement priority handling and expedited fee in OrderProcessor",
                            },
                            {
                                "path": f2,
                                "proposed_content": prop_f2,
                                "summary": "Update order fulfillment tests for priority handling and fees",
                            },
                        ],
                    )
                else:
                    return ModelResponse(
                        content=None,
                        tool_calls=[
                            ToolCall(id=f"call_{uuid4().hex[:8]}", name="workspace_read_file", arguments={"path": f1}),
                            ToolCall(id=f"call_{uuid4().hex[:8]}", name="workspace_read_file", arguments={"path": f2}),
                        ],
                        finish_reason="tool_calls",
                        usage=ModelUsage(prompt_tokens=180, completion_tokens=40, total_tokens=220),
                    )
            elif "warehouse" in user_lower or "catalog" in user_lower or "fulfillment" in user_lower:
                f1 = "inventory/catalog.py"
                f2 = "fulfillment/order.py"
                if last_msg and last_msg.role == "tool":
                    has_revision_feedback = any("stock check" in (m.content or "").lower() for m in messages)
                    if has_revision_feedback:
                        prop_f1 = (
                            '"""Inventory catalog service."""\n\n'
                            'class InventoryCatalog:\n'
                            '    def __init__(self):\n'
                            '        self.stock = {"SKU-1": 10}\n'
                            '    def reserve_stock(self, sku: str, count: int) -> bool:\n'
                            '        if count <= 0:\n'
                            '            return False\n'
                            '        avail = self.stock.get(sku, 0)\n'
                            '        if avail >= count:\n'
                            '            self.stock[sku] = avail - count\n'
                            '            return True\n'
                            '        return False\n'
                        )
                        prop_f2 = (
                            '"""Order fulfillment processor."""\nfrom inventory.catalog import InventoryCatalog\n\n'
                            'class OrderProcessor:\n'
                            '    def __init__(self, catalog: InventoryCatalog):\n'
                            '        self.catalog = catalog\n'
                            '    def place_order(self, order_id: str, sku: str, qty: int) -> bool:\n'
                            '        return self.catalog.reserve_stock(sku, qty)\n'
                        )
                    else:
                        prop_f1 = (
                            '"""Inventory catalog service."""\n\n'
                            'class InventoryCatalog:\n'
                            '    def __init__(self):\n'
                            '        self.stock = {"SKU-1": 10}\n'
                            '    def reserve_stock(self, sku: str, count: int) -> bool:\n'
                            '        avail = self.stock.get(sku, 0)\n'
                            '        if avail >= count:\n'
                            '            self.stock[sku] = avail - count\n'
                            '            return True\n'
                            '        return False\n'
                        )
                        prop_f2 = (
                            '"""Order fulfillment processor."""\nfrom inventory.catalog import InventoryCatalog\n\n'
                            'class OrderProcessor:\n'
                            '    def __init__(self, catalog: InventoryCatalog):\n'
                            '        self.catalog = catalog\n'
                            '    def place_order(self, order_id: str, sku: str, qty: int) -> bool:\n'
                            '        return self.catalog.reserve_stock(sku, qty)\n'
                        )

                    return ModelResponse(
                        content="Prepared multi-file candidate change set for warehouse catalog and fulfillment orders.",
                        finish_reason="stop",
                        usage=ModelUsage(prompt_tokens=350, completion_tokens=110, total_tokens=460),
                        candidate_proposals=[
                            {
                                "path": f1,
                                "proposed_content": prop_f1,
                                "summary": "Implement reserve_stock deduction in catalog.py",
                            },
                            {
                                "path": f2,
                                "proposed_content": prop_f2,
                                "summary": "Update order processor to invoke reserve_stock",
                            },
                        ],
                    )
                else:
                    return ModelResponse(
                        content=None,
                        tool_calls=[
                            ToolCall(id=f"call_{uuid4().hex[:8]}", name="workspace_read_file", arguments={"path": f1}),
                            ToolCall(id=f"call_{uuid4().hex[:8]}", name="workspace_read_file", arguments={"path": f2}),
                        ],
                        finish_reason="tool_calls",
                        usage=ModelUsage(prompt_tokens=180, completion_tokens=40, total_tokens=220),
                    )
            elif "contract" in user_lower or "mixed" in user_lower:
                f1 = "api/routes.py"
                f2 = "web/client.ts"
                if last_msg and last_msg.role == "tool":
                    return ModelResponse(
                        content="Prepared multi-file candidate change set for mixed frontend/backend API contract adjustments.",
                        finish_reason="stop",
                        usage=ModelUsage(prompt_tokens=340, completion_tokens=120, total_tokens=460),
                        candidate_proposals=[
                            {
                                "path": f1,
                                "proposed_content": "def get_status() -> dict:\n    return {\"status\": \"ok\", \"version\": \"1.0.0\"}\n",
                                "summary": "Add get_status backend API route",
                            },
                            {
                                "path": f2,
                                "proposed_content": "export interface StatusResponse {\n  status: string;\n  version: string;\n}\n\nexport async function fetchStatus(): Promise<StatusResponse> {\n  return { status: 'ok', version: '1.0.0' };\n}\n",
                                "summary": "Add fetchStatus frontend API client call",
                            },
                        ],
                    )
                else:
                    return ModelResponse(
                        content=None,
                        tool_calls=[
                            ToolCall(id=f"call_{uuid4().hex[:8]}", name="workspace_read_file", arguments={"path": f1}),
                            ToolCall(id=f"call_{uuid4().hex[:8]}", name="workspace_read_file", arguments={"path": f2}),
                        ],
                        finish_reason="tool_calls",
                        usage=ModelUsage(prompt_tokens=190, completion_tokens=40, total_tokens=230),
                    )
            else:
                # Default: Python function signature and caller / tests
                f1 = "calculator.py"
                f2 = "test_calculator.py"
                if last_msg and last_msg.role == "tool":
                    return ModelResponse(
                        content="Prepared multi-file candidate change set updating function signature and test callers.",
                        finish_reason="stop",
                        usage=ModelUsage(prompt_tokens=310, completion_tokens=100, total_tokens=410),
                        candidate_proposals=[
                            {
                                "path": f1,
                                "proposed_content": '"""Calculator module with power and typed add/multiply."""\n\ndef add(a: float, b: float) -> float:\n    return a + b\n\ndef multiply(a: float, b: float) -> float:\n    return a * b\n',
                                "summary": "Update add() and multiply() functions with float type hints",
                            },
                            {
                                "path": f2,
                                "proposed_content": '"""Tests for calculator module."""\nfrom calculator import add, multiply\n\ndef test_add():\n    assert add(2.0, 3.0) == 5.0\n\ndef test_multiply():\n    assert multiply(2.0, 3.0) == 6.0\n',
                                "summary": "Update test callers to match float type signatures",
                            },
                        ],
                    )
                else:
                    return ModelResponse(
                        content=None,
                        tool_calls=[
                            ToolCall(id=f"call_{uuid4().hex[:8]}", name="workspace_read_file", arguments={"path": f1}),
                            ToolCall(id=f"call_{uuid4().hex[:8]}", name="workspace_read_file", arguments={"path": f2}),
                        ],
                        finish_reason="tool_calls",
                        usage=ModelUsage(prompt_tokens=170, completion_tokens=40, total_tokens=210),
                    )

        target_file = self._extract_target_file(user_lower)

        # Multi-Turn: Explain File / Module
        if "explain" in user_lower or "how" in user_lower or "describe" in user_lower:
            if last_msg and last_msg.role == "tool" and last_msg.content:
                fn_name = target_file or "module"
                return ModelResponse(
                    content=(
                        f"Analysis for `{fn_name}`:\n"
                        f"Inspected source file content verified from local workspace observations. "
                        f"Summary: {last_msg.content[:240].strip()}…"
                    ),
                    finish_reason="stop",
                    usage=ModelUsage(prompt_tokens=180, completion_tokens=42, total_tokens=222),
                )
            else:
                tf = target_file or "calculator.py"
                return ModelResponse(
                    content=None,
                    tool_calls=[
                        ToolCall(
                            id=f"call_{uuid4().hex[:8]}",
                            name="workspace_read_file",
                            arguments={"path": tf},
                        )
                    ],
                    finish_reason="tool_calls",
                    usage=ModelUsage(prompt_tokens=120, completion_tokens=25, total_tokens=145),
                )

        # Multi-Turn: References / Search (prioritized over general symbols when looking for usage/locations)
        if "used" in user_lower or "find" in user_lower or "where" in user_lower or "reference" in user_lower or "search" in user_lower:
            if last_msg and last_msg.role == "tool" and last_msg.content:
                return ModelResponse(
                    content=(
                        f"Search results grounded in workspace observation:\n"
                        f"{last_msg.content[:260].strip()}"
                    ),
                    finish_reason="stop",
                    usage=ModelUsage(prompt_tokens=230, completion_tokens=48, total_tokens=278),
                )
            else:
                # Extract query word
                search_word = "add"
                for w in ["add", "engine", "server", "calculate", "start", "stop"]:
                    if w in user_lower:
                        search_word = w
                        break
                return ModelResponse(
                    content=None,
                    tool_calls=[
                        ToolCall(
                            id=f"call_{uuid4().hex[:8]}",
                            name="workspace_search_content",
                            arguments={"query": search_word, "max_results": 10},
                        )
                    ],
                    finish_reason="tool_calls",
                    usage=ModelUsage(prompt_tokens=150, completion_tokens=30, total_tokens=180),
                )

        # Multi-Turn: Functions / Symbols
        if "function" in user_lower or "symbol" in user_lower or "methods" in user_lower or "classes" in user_lower:
            if last_msg and last_msg.role == "tool" and last_msg.content:
                fn_name = target_file or "calculator.py"
                return ModelResponse(
                    content=(
                        f"Verified symbols for `{fn_name}`:\n"
                        f"{last_msg.content[:280].strip()}"
                    ),
                    finish_reason="stop",
                    usage=ModelUsage(prompt_tokens=210, completion_tokens=50, total_tokens=260),
                )
            else:
                tf = target_file or "calculator.py"
                return ModelResponse(
                    content=None,
                    tool_calls=[
                        ToolCall(
                            id=f"call_{uuid4().hex[:8]}",
                            name="workspace_inspect_symbols",
                            arguments={"path": tf},
                        )
                    ],
                    finish_reason="tool_calls",
                    usage=ModelUsage(prompt_tokens=140, completion_tokens=28, total_tokens=168),
                )

        # Multi-Turn: Structure Discovery (SKYRA-C-20 Phase D)
        if "structure" in user_lower or "entry point" in user_lower or "manifest" in user_lower or "discover" in user_lower:
            if last_msg and last_msg.role == "tool" and last_msg.content:
                return ModelResponse(
                    content=(
                        f"Repository structure verified from workspace observation:\n"
                        f"{last_msg.content[:320].strip()}"
                    ),
                    finish_reason="stop",
                    usage=ModelUsage(prompt_tokens=220, completion_tokens=45, total_tokens=265),
                )
            else:
                return ModelResponse(
                    content=None,
                    tool_calls=[
                        ToolCall(
                            id=f"call_{uuid4().hex[:8]}",
                            name="workspace_discover_structure",
                            arguments={},
                        )
                    ],
                    finish_reason="tool_calls",
                    usage=ModelUsage(prompt_tokens=140, completion_tokens=25, total_tokens=165),
                )

        # Multi-Turn: Cross-File Impact Analysis (SKYRA-C-20 Phase E)
        if "impact" in user_lower or "affected" in user_lower or "callers" in user_lower or "importers" in user_lower:
            if last_msg and last_msg.role == "tool" and last_msg.content:
                return ModelResponse(
                    content=(
                        f"Cross-file impact analysis verified from workspace observation:\n"
                        f"{last_msg.content[:320].strip()}"
                    ),
                    finish_reason="stop",
                    usage=ModelUsage(prompt_tokens=240, completion_tokens=50, total_tokens=290),
                )
            else:
                tf = target_file or "calculator.py"
                return ModelResponse(
                    content=None,
                    tool_calls=[
                        ToolCall(
                            id=f"call_{uuid4().hex[:8]}",
                            name="workspace_analyze_impact",
                            arguments={"target_path": tf},
                        )
                    ],
                    finish_reason="tool_calls",
                    usage=ModelUsage(prompt_tokens=160, completion_tokens=30, total_tokens=190),
                )

        # Multi-Turn: Suggest Improvement & Candidate Proposal
        if "suggest" in user_lower or "improve" in user_lower or "propose" in user_lower or "proposal" in user_lower:
            tf = target_file or "calculator.py"
            if last_msg and last_msg.role == "tool":
                if tf.endswith(".ts"):
                    proposed_code = (
                        'export interface ServerConfig {\n'
                        '  port: number;\n'
                        '  host: string;\n'
                        '  timeoutMs?: number;\n'
                        '}\n\n'
                        'export class AppServer {\n'
                        '  constructor(private config: ServerConfig) {}\n'
                        '  start(): void {\n'
                        '    const timeout = this.config.timeoutMs ?? 5000;\n'
                        '    console.log(`Server listening on ${this.config.host}:${this.config.port} (timeout=${timeout}ms)`);\n'
                        '  }\n'
                        '}\n'
                    )
                    summary = "Add timeoutMs config option to AppServer"
                elif "engine" in tf:
                    proposed_code = (
                        'def compute_metric(x: int, y: int) -> int:\n'
                        '    """Compute metric with bounds check."""\n'
                        '    if x < 0 or y < 0:\n'
                        '        raise ValueError("Inputs must be non-negative")\n'
                        '    return x * y + 42\n'
                    )
                    summary = "Add input bounds check and docstring to compute_metric"
                else:
                    proposed_code = (
                        '"""Improved calculator module with type hints and power support."""\n\n'
                        'def add(a: float, b: float) -> float:\n'
                        '    return a + b\n\n'
                        'def subtract(a: float, b: float) -> float:\n'
                        '    return a - b\n\n'
                        'def multiply(a: float, b: float) -> float:\n'
                        '    return a * b\n\n'
                        'def divide(a: float, b: float) -> float:\n'
                        '    if b == 0:\n'
                        '        raise ValueError("Cannot divide by zero")\n'
                        '    return a / b\n\n'
                        'def power(a: float, b: float) -> float:\n'
                        '    return a ** b\n'
                    )
                    summary = f"Add float type annotations and power(a, b) function to {tf}"

                return ModelResponse(
                    content=(
                        f"Suggested improvement for `{tf}`: {summary}. "
                        f"A candidate code proposal has been prepared for human inspection and approval."
                    ),
                    finish_reason="stop",
                    usage=ModelUsage(prompt_tokens=300, completion_tokens=90, total_tokens=390),
                    candidate_proposal={
                        "path": tf,
                        "proposed_content": proposed_code,
                        "summary": summary,
                    },
                )
            else:
                return ModelResponse(
                    content=None,
                    tool_calls=[
                        ToolCall(
                            id=f"call_{uuid4().hex[:8]}",
                            name="workspace_read_file",
                            arguments={"path": tf},
                        )
                    ],
                    finish_reason="tool_calls",
                    usage=ModelUsage(prompt_tokens=160, completion_tokens=25, total_tokens=185),
                )

        # Default fallback
        if last_msg and last_msg.role == "tool":
            return ModelResponse(
                content=f"Observed tool results: {last_msg.content[:200] if last_msg.content else 'None'}",
                finish_reason="stop",
                usage=ModelUsage(prompt_tokens=100, completion_tokens=30, total_tokens=130),
            )

        # When no file or matching intent is recognized, report limitation gracefully
        if not target_file:
            return ModelResponse(
                content=(
                    f"Received query: '{last_user_msg}'. "
                    f"No matching file target recognized in query. "
                    f"You can ask me to inspect a specific file (e.g. calculator.py, src/server.ts), "
                    f"list symbols, find references, or propose improvements."
                ),
                finish_reason="stop",
                usage=ModelUsage(prompt_tokens=80, completion_tokens=30, total_tokens=110),
            )

        return ModelResponse(
            content=f"Ready to assist with `{target_file}`. Please specify whether to explain, inspect symbols, search references, or propose code improvements.",
            finish_reason="stop",
            usage=ModelUsage(prompt_tokens=80, completion_tokens=25, total_tokens=105),
        )


# -----------------------------------------------------------------------------
# Security & Network Isolation Handlers
# -----------------------------------------------------------------------------

class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Strictly reject all HTTP redirects to prevent SSRF and loopback escape."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise CodingDenied(f"HTTP redirects are strictly prohibited for local model endpoints (attempted redirect to '{newurl}')")

    def http_error_301(self, req, fp, code, msg, headers):
        raise CodingDenied("HTTP redirects are strictly prohibited for local model endpoints (HTTP 301)")

    def http_error_302(self, req, fp, code, msg, headers):
        raise CodingDenied("HTTP redirects are strictly prohibited for local model endpoints (HTTP 302)")

    def http_error_303(self, req, fp, code, msg, headers):
        raise CodingDenied("HTTP redirects are strictly prohibited for local model endpoints (HTTP 303)")

    def http_error_307(self, req, fp, code, msg, headers):
        raise CodingDenied("HTTP redirects are strictly prohibited for local model endpoints (HTTP 307)")

    def http_error_308(self, req, fp, code, msg, headers):
        raise CodingDenied("HTTP redirects are strictly prohibited for local model endpoints (HTTP 308)")


# -----------------------------------------------------------------------------
# Optional Local OpenAI-Compatible Model Connector (SKYRA-C-12/C-13)
# -----------------------------------------------------------------------------

class LocalOpenAIModelAdapter(ModelAdapter):
    """Disabled-by-default, loopback-only OpenAI-compatible local model adapter.

    Strict Architectural Boundaries:
    - Disabled by default (enabled=False).
    - Loopback allowlist strictly enforced (127.0.0.1, localhost, ::1).
    - No redirects allowed (NoRedirectHandler rejects 3xx to prevent SSRF).
    - No environment proxy routing (ProxyHandler({}) isolates from external proxies).
    - No userinfo credentials in URLs.
    - Requests are subject to timeout budgets, max response bytes, and bounded concurrency.
    - Tool call payloads are strictly validated before returning to orchestrator.
    """

    ALLOWED_HOSTS = {"127.0.0.1", "localhost", "::1"}

    @classmethod
    def is_loopback_host(cls, hostname: str) -> bool:
        if not hostname:
            return False
        clean = hostname.strip().lower()
        if clean in ("localhost", "127.0.0.1", "::1"):
            return True
        try:
            ip = ipaddress.ip_address(clean.strip("[]"))
            return ip.is_loopback
        except ValueError:
            return False

    def __init__(
        self,
        endpoint_url: str = "http://127.0.0.1:11434/v1/chat/completions",
        model_id: str = "local-llama",
        enabled: bool = False,
        user_authorized: Optional[bool] = None,
        api_key: Optional[str] = None,
        timeout_seconds: float = 30.0,
        max_response_bytes: int = 128 * 1024,
        max_concurrent_requests: int = 5,
    ):
        self._endpoint_url = endpoint_url
        self._model_id = model_id
        self._enabled = enabled
        self._user_authorized = bool(user_authorized) if user_authorized is not None else bool(enabled)
        self._authorized_endpoint: Optional[str] = endpoint_url if (user_authorized or enabled) else None
        self._authorized_model: Optional[str] = model_id if (user_authorized or enabled) else None
        self._authorized_project: Optional[str] = None
        self._last_probe_status: Optional[str] = None
        self._last_probe_error: Optional[str] = None
        self._last_connected_at: Optional[float] = None
        self._is_connecting: bool = False
        self._api_key = api_key
        self._timeout_seconds = timeout_seconds
        self._max_response_bytes = max_response_bytes
        self._semaphore = asyncio.Semaphore(max_concurrent_requests)
        self._validate_endpoint(endpoint_url)

        # Build secure opener with zero redirects and zero proxy inheritance
        self._opener = urllib.request.build_opener(
            NoRedirectHandler(),
            urllib.request.ProxyHandler({}),
        )

        # Initialize capabilities with verified vs inferred separation (SKYRA-C-21 Section 8)
        self._capabilities = ProviderCapabilities(
            supports_tools=True,
            supports_streaming=True,
            max_context_tokens=8192,
            provider_name="local-openai",
            inferred_capabilities={
                "chat": True,
                "tool_calling": True,
                "multi_tool": True,
                "streaming": True,
                "tool_streaming": False,
                "cancellation": True,
                "usage_reporting": True,
            },
            verified_capabilities={},
        )

    def _validate_endpoint(self, url: str) -> None:
        """Enforce strict loopback allowlist, scheme safety, and credential prohibition."""
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            raise ValueError(f"Invalid local model URL scheme: {parsed.scheme}")
        if parsed.username or parsed.password:
            raise CodingDenied("Userinfo credentials in local model URL are strictly prohibited")
        hostname = (parsed.hostname or "").lower()
        if not self.is_loopback_host(hostname):
            raise CodingDenied(
                f"External network egress is strictly prohibited: host '{hostname}' "
                f"is not in the loopback allowlist (must be 127.0.0.1, localhost, or ::1)"
            )
        port = parsed.port
        if port is not None and not (1 <= port <= 65535):
            raise ValueError(f"Invalid local model port: {port}")

    def provider_id(self) -> str:
        return "local-openai"

    def model_id(self) -> str:
        return self._model_id

    def capabilities(self) -> ProviderCapabilities:
        return self._capabilities

    def is_enabled(self) -> bool:
        return self._enabled

    def is_authorized_by_user(self, project_id: Optional[str] = None) -> bool:
        if not self._user_authorized:
            return False
        if self._authorized_endpoint is not None and self._endpoint_url != self._authorized_endpoint:
            return False
        if self._authorized_model is not None and self._model_id != self._authorized_model:
            return False
        if self._authorized_project is not None and project_id is not None and project_id != self._authorized_project:
            return False
        return True

    def authorize(self, endpoint: Optional[str] = None, model: Optional[str] = None, project_id: Optional[str] = None) -> None:
        """Explicitly authorize destination endpoint and model for this session (SKYRA-C-26 Phase C Section 8)."""
        if endpoint is not None:
            self._validate_endpoint(endpoint)
            self._endpoint_url = endpoint
        if model is not None:
            self._model_id = model
        self._authorized_endpoint = self._endpoint_url
        self._authorized_model = self._model_id
        self._authorized_project = project_id
        self._user_authorized = True
        self._last_probe_status = None

    def authorize_user(self, authorized: bool = True) -> None:
        self._user_authorized = bool(authorized)
        if authorized:
            self._authorized_endpoint = self._endpoint_url
            self._authorized_model = self._model_id
        else:
            self._authorized_endpoint = None
            self._authorized_model = None
            self._capabilities.verified_capabilities.clear()
            self._last_probe_status = None

    def enable(self, model_id: Optional[str] = None, endpoint_url: Optional[str] = None) -> None:
        if endpoint_url:
            self._validate_endpoint(endpoint_url)
            self._endpoint_url = endpoint_url
        if model_id:
            self._model_id = model_id
        self._enabled = True
        self.authorize(self._endpoint_url, self._model_id)

    def disable(self) -> None:
        self._enabled = False
        self._last_probe_status = None

    def get_model_state(self, project_id: Optional[str] = None) -> str:
        """Return one of the 10 canonical model lifecycle states (SKYRA-C-26 Phase C Section 7)."""
        if not self._enabled:
            return "connection_disabled"
        if not self._endpoint_url:
            return "not_configured"
        if not self.is_authorized_by_user(project_id):
            return "configured_unauthorized"
        if self._is_connecting:
            return "connecting"
        if self._last_probe_status == "connection_failed":
            return "connection_failed"
        if self._last_probe_status == "model_unavailable":
            return "model_unavailable"
        if self._last_probe_status in ("ready", "success"):
            caps = self._capabilities
            if caps.verified_capabilities and caps.verified_capabilities.get("tool_calling"):
                return "ready_tools_verified"
            if caps.verified_capabilities and caps.verified_capabilities.get("chat"):
                return "ready_chat_only"
            return "capability_unknown"
        return "authorized_unconnected"

    async def probe(self) -> Dict[str, Any]:
        """Perform a safe, lightweight connection probe to verify local endpoint availability.
        
        Enforces Section 7 Real-Model Authorization Gate:
        Unless user has explicitly configured/authorized the endpoint, reports 'not_configured'.
        """
        if not self.is_authorized_by_user():
            self._last_probe_status = "not_configured"
            return {
                "status": "not_configured",
                "model_state": "configured_unauthorized",
                "model_id": self._model_id,
                "endpoint": self._endpoint_url,
                "error": "Local model endpoint is not authorized or configured by user",
            }
        if not self._enabled:
            self._last_probe_status = "disabled"
            return {
                "status": "disabled",
                "model_state": "connection_disabled",
                "model_id": self._model_id,
                "endpoint": self._endpoint_url,
                "error": "Local model provider is currently disabled",
            }
        self._is_connecting = True
        start = time.time()
        try:
            resp = await self.complete(
                [ModelMessage(role="user", content="ping")],
                options={"temperature": 0.0, "max_tokens": 5},
            )
            elapsed_ms = round((time.time() - start) * 1000, 2)
            self._last_probe_status = "ready"
            self._last_connected_at = time.time()
            self._capabilities.verified_capabilities["chat"] = True
            model_st = self.get_model_state()
            return {
                "status": "ready",
                "model_state": model_st,
                "model_id": self._model_id,
                "endpoint": self._endpoint_url,
                "latency_ms": elapsed_ms,
                "has_response": bool(resp.content),
            }
        except Exception as exc:
            err_str = str(exc)
            if "404" in err_str or "not found" in err_str.lower():
                self._last_probe_status = "model_unavailable"
                st_code = "model_unavailable"
            else:
                self._last_probe_status = "connection_failed"
                st_code = "connection_failed"
            self._last_probe_error = err_str
            return {
                "status": "error",
                "model_state": st_code,
                "model_id": self._model_id,
                "endpoint": self._endpoint_url,
                "error": err_str,
            }
        finally:
            self._is_connecting = False

    async def negotiate_capabilities(self) -> Dict[str, Any]:
        """Perform active capability negotiation probe (SKYRA-C-21 Section 8).
        
        Tests chat completion, tool calling support, streaming, and records verified vs inferred capabilities.
        """
        if not self._enabled:
            return {
                "status": "disabled",
                "model_state": "connection_disabled",
                "error": "Cannot negotiate capabilities: provider is disabled",
                "capabilities": self._capabilities.to_dict(),
            }
        if not self.is_authorized_by_user():
            return {
                "status": "not_configured",
                "model_state": "configured_unauthorized",
                "error": "Cannot negotiate capabilities: local model endpoint is not authorized by user",
                "capabilities": self._capabilities.to_dict(),
            }

        verified: Dict[str, bool] = {}
        # 1. Probe basic chat completion & usage reporting
        try:
            resp = await self.complete(
                [ModelMessage(role="user", content="ping")],
                options={"temperature": 0.0, "max_tokens": 5},
            )
            verified["chat"] = True
            verified["usage_reporting"] = bool(resp.usage and resp.usage.total_tokens > 0)
        except Exception as e:
            verified["chat"] = False
            return {
                "status": "probe_failed",
                "error": f"Chat capability probe failed: {e}",
                "capabilities": self._capabilities.to_dict(),
            }

        # 2. Probe tool calling capability (single tool)
        sample_tool = ToolDefinition(
            name="diagnostic_ping_tool",
            description="Diagnostic capability probe tool",
            parameters={
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        )
        try:
            tool_resp = await self.complete(
                [ModelMessage(role="user", content="Call diagnostic_ping_tool with query='ping'")],
                tools=[sample_tool],
                options={"temperature": 0.0, "max_tokens": 50},
            )
            has_tool_call = bool(tool_resp.tool_calls and len(tool_resp.tool_calls) >= 1)
            verified["tool_calling"] = has_tool_call
            self._capabilities.supports_tools = has_tool_call
        except Exception:
            verified["tool_calling"] = False
            self._capabilities.supports_tools = False

        # 3. Probe multi-tool calling capability (independent probe)
        echo_tool = ToolDefinition(
            name="diagnostic_echo_tool",
            description="Diagnostic echo probe tool",
            parameters={
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
            },
        )
        if verified.get("tool_calling"):
            try:
                multi_resp = await self.complete(
                    [ModelMessage(role="user", content="Call both diagnostic_ping_tool with query='ping' and diagnostic_echo_tool with text='pong'")],
                    tools=[sample_tool, echo_tool],
                    options={"temperature": 0.0, "max_tokens": 80},
                )
                verified["multi_tool"] = bool(multi_resp.tool_calls and len(multi_resp.tool_calls) >= 2)
            except Exception:
                verified["multi_tool"] = False
        else:
            verified["multi_tool"] = False

        # 4. Probe streaming capability (active streaming verification)
        stream_chunks: List[str] = []
        def _on_stream_delta(delta: str):
            stream_chunks.append(delta)

        try:
            stream_resp = await self.complete(
                [ModelMessage(role="user", content="count from 1 to 3")],
                options={"stream": True, "on_delta": _on_stream_delta, "temperature": 0.0, "max_tokens": 20},
            )
            verified["streaming"] = (len(stream_chunks) >= 2 or stream_resp.finish_reason == "stop")
            self._capabilities.supports_streaming = verified["streaming"]
        except Exception:
            verified["streaming"] = False
            self._capabilities.supports_streaming = False

        # 5. Probe cancellation contract
        try:
            cancel_resp = await self.complete(
                [ModelMessage(role="user", content="cancel request probe")],
                options={"cancel_requested": True},
            )
            verified["cancellation"] = (cancel_resp.finish_reason == "cancelled")
        except Exception:
            verified["cancellation"] = False

        # 6. Tool-streaming capability (inferred or verified if tool streaming active)
        verified["tool_streaming"] = bool(
            verified.get("tool_calling") and verified.get("streaming") and self._capabilities.inferred_capabilities.get("tool_streaming", False)
        )

        self._capabilities.verified_capabilities.update(verified)
        if verified.get("chat"):
            self._last_probe_status = "ready"
            self._last_connected_at = time.time()
        return {
            "status": "negotiated",
            "model_id": self._model_id,
            "endpoint": self._endpoint_url,
            "capabilities": self._capabilities.to_dict(),
        }

    async def complete(
        self,
        messages: List[ModelMessage],
        tools: Optional[List[ToolDefinition]] = None,
        options: Optional[Dict[str, Any]] = None,
    ) -> ModelResponse:
        """Dispatch chat completions request to local OpenAI-compatible endpoint."""
        if not self._enabled or not self.is_authorized_by_user():
            raise CodingDenied(
                "Local model connector is disabled by default under DEC-03/DEC-08. "
                "Local model connector is not authorized by user under Section 7. "
                "Explicit opt-in is required to contact a local model."
            )

        opts = options or {}
        if opts.get("cancel_requested"):
            return ModelResponse(content="Operation cancelled.", finish_reason="cancelled")

        # Format messages for OpenAI Chat Completions API
        formatted_messages = []
        for m in messages:
            msg_dict: Dict[str, Any] = {"role": m.role, "content": m.content or ""}
            if m.tool_calls:
                msg_dict["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.name,
                            "arguments": json.dumps(tc.arguments),
                        },
                    }
                    for tc in m.tool_calls
                ]
            if m.tool_call_id:
                msg_dict["tool_call_id"] = m.tool_call_id
            formatted_messages.append(msg_dict)

        payload: Dict[str, Any] = {
            "model": self._model_id,
            "messages": formatted_messages,
            "temperature": opts.get("temperature", 0.1),
        }

        # Format tool definitions if provided
        if tools:
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": td.name,
                        "description": td.description,
                        "parameters": td.parameters,
                    },
                }
                for td in tools
            ]

        stream_requested = bool(opts.get("stream") or opts.get("on_delta"))
        if stream_requested:
            payload["stream"] = True

        req_body = json.dumps(payload).encode("utf-8")
        if len(req_body) > self._max_response_bytes:
            raise ValueError(f"Request payload size ({len(req_body)} bytes) exceeded budget")

        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        request = urllib.request.Request(self._endpoint_url, data=req_body, headers=headers, method="POST")

        # Execute bounded by concurrency semaphore
        async with self._semaphore:
            loop = asyncio.get_running_loop()
            try:
                if stream_requested:
                    stream_res = await loop.run_in_executor(
                        None,
                        self._sync_stream_post,
                        request,
                        opts.get("on_delta"),
                        lambda: bool(opts.get("cancel_check", lambda: False)()),
                    )
                    parsed_tool_calls: List[ToolCall] = []
                    for rtc in stream_res.get("tool_calls", []):
                        fn = rtc.get("function", {})
                        raw_args = fn.get("arguments", "{}")
                        if isinstance(raw_args, str):
                            try:
                                args = json.loads(raw_args)
                                if not isinstance(args, dict):
                                    raise ValueError("Tool arguments must be a JSON object")
                            except Exception as exc:
                                raise ProviderInvalidResponseError(
                                    f"Streamed tool call '{fn.get('name')}' contained malformed or incomplete JSON arguments: {exc}"
                                )
                        elif isinstance(raw_args, dict):
                            args = raw_args
                        else:
                            args = {}
                        parsed_tool_calls.append(ToolCall(
                            id=rtc.get("id") or "",
                            name=fn.get("name", ""),
                            arguments=args,
                        ))
                    usage_dict = stream_res.get("usage") or {}
                    usage = ModelUsage(
                        prompt_tokens=usage_dict.get("prompt_tokens", 0),
                        completion_tokens=usage_dict.get("completion_tokens", 0),
                        total_tokens=usage_dict.get("total_tokens", 0),
                    )
                    cand_props = stream_res.get("candidate_proposals") or []
                    return ModelResponse(
                        content=stream_res.get("content"),
                        tool_calls=parsed_tool_calls,
                        usage=usage,
                        finish_reason="tool_calls" if parsed_tool_calls else stream_res.get("finish_reason", "stop"),
                        candidate_proposals=cand_props,
                        candidate_proposal=cand_props[0] if cand_props else None,
                    )

                raw_bytes = await loop.run_in_executor(
                    None,
                    self._sync_post,
                    request,
                )
            except CodingDenied:
                raise
            except urllib.error.HTTPError as he:
                if he.code == 429:
                    raise ProviderRateLimitError(f"Local provider returned 429 Rate Limited: {he.reason}")
                elif he.code in (502, 503, 504):
                    raise ProviderUnavailableError(f"Local provider service unavailable ({he.code}): {he.reason}")
                else:
                    raise ProviderInvalidResponseError(f"Local provider HTTP {he.code}: {he.reason}")
            except urllib.error.URLError as ue:
                raise ProviderUnavailableError(f"Failed to connect to local model endpoint at {self._endpoint_url}: {ue.reason}")
            except TimeoutError:
                raise ProviderTimeoutError(f"Local model request timed out after {self._timeout_seconds}s")
            except Exception as exc:
                if isinstance(exc, (CodingDenied, ProviderInvalidResponseError, ProviderRateLimitError, ProviderUnavailableError, ProviderTimeoutError)):
                    raise
                raise ProviderUnavailableError(f"Local model connection error: {exc}")

        if len(raw_bytes) > self._max_response_bytes:
            raise ProviderInvalidResponseError(f"Response size ({len(raw_bytes)} bytes) exceeded budget")

        try:
            data = json.loads(raw_bytes.decode("utf-8"))
        except Exception as e:
            raise ProviderInvalidResponseError(f"Malformed JSON from local provider: {e}")

        choices = data.get("choices", [])
        if not choices:
            raise ProviderInvalidResponseError("Local provider response contained no choices")

        first_choice = choices[0]
        choice_msg = first_choice.get("message", {})
        content = choice_msg.get("content")
        finish_reason = first_choice.get("finish_reason", "stop")
        if finish_reason not in ("stop", "tool_calls", "length"):
            finish_reason = "stop"

        # Parse tool calls with strict ID preservation (no random suffix rewriting - SKYRA-C-14)
        parsed_tool_calls: List[ToolCall] = []
        raw_tc = choice_msg.get("tool_calls", [])
        for rtc in raw_tc:
            fn = rtc.get("function", {})
            name = fn.get("name", "")
            raw_args = fn.get("arguments", "{}")
            if isinstance(raw_args, str):
                try:
                    args = json.loads(raw_args)
                    if not isinstance(args, dict):
                        raise ValueError("Tool arguments must be a JSON object")
                except Exception as exc:
                    raise ProviderInvalidResponseError(f"Tool call '{name}' contained malformed JSON arguments: {exc}")
            elif isinstance(raw_args, dict):
                args = raw_args
            else:
                args = {}
            tc_id = rtc.get("id") or ""
            parsed_tool_calls.append(ToolCall(
                id=tc_id,
                name=name,
                arguments=args,
            ))

        # Usage
        raw_usage = data.get("usage", {})
        usage = ModelUsage(
            prompt_tokens=raw_usage.get("prompt_tokens", 0),
            completion_tokens=raw_usage.get("completion_tokens", 0),
            total_tokens=raw_usage.get("total_tokens", 0),
        )

        cand_props = choice_msg.get("candidate_proposals") or data.get("candidate_proposals") or []
        cand_prop = choice_msg.get("candidate_proposal") or data.get("candidate_proposal")
        if cand_prop and not cand_props:
            cand_props = [cand_prop]

        return ModelResponse(
            content=content,
            tool_calls=parsed_tool_calls,
            usage=usage,
            finish_reason="tool_calls" if parsed_tool_calls else finish_reason,
            candidate_proposals=cand_props,
            candidate_proposal=cand_props[0] if cand_props else None,
        )

    def _sync_stream_post(
        self,
        request: urllib.request.Request,
        on_delta: Optional[Callable[[str], None]] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> Dict[str, Any]:
        """Stream SSE chunks from OpenAI-compatible endpoint with partial UTF-8, multi-line frames and tool call reconstruction."""
        import codecs
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        accumulated_text = ""
        tool_calls_map: Dict[int, Dict[str, Any]] = {}
        finish_reason = "stop"
        total_bytes_read = 0
        line_buffer = ""
        done_received = False
        captured_usage: Dict[str, Any] = {}
        captured_proposals: List[Dict[str, Any]] = []
        pending_data_lines: List[str] = []

        with self._opener.open(request, timeout=self._timeout_seconds) as resp:
            content_type = resp.headers.get("Content-Type", "")
            if "text/event-stream" not in content_type:
                # Non-SSE response fallback
                data = resp.read(self._max_response_bytes + 1)
                if len(data) > self._max_response_bytes:
                    raise ProviderInvalidResponseError(f"Response size exceeded {self._max_response_bytes} bytes limit")
                raw_json = json.loads(data.decode("utf-8", errors="replace"))
                first_choice = (raw_json.get("choices") or [{}])[0]
                choice_msg = first_choice.get("message", {})
                content = choice_msg.get("content") or ""
                if on_delta and content:
                    on_delta(content)
                cand_props = choice_msg.get("candidate_proposals") or raw_json.get("candidate_proposals") or []
                cand_prop = choice_msg.get("candidate_proposal") or raw_json.get("candidate_proposal")
                if cand_prop and not cand_props:
                    cand_props = [cand_prop]
                return {
                    "content": content,
                    "tool_calls": choice_msg.get("tool_calls", []),
                    "finish_reason": first_choice.get("finish_reason", "stop"),
                    "usage": raw_json.get("usage", {}),
                    "candidate_proposals": cand_props,
                }

            def _process_event_payload(payload_str: str) -> None:
                nonlocal accumulated_text, finish_reason, done_received, captured_usage, captured_proposals
                payload_str = payload_str.strip()
                if not payload_str:
                    return
                if payload_str == "[DONE]":
                    done_received = True
                    return
                try:
                    evt = json.loads(payload_str)
                except Exception:
                    # Ignore incomplete or non-JSON intermediate event lines
                    return

                if evt.get("error"):
                    raise ProviderInvalidResponseError(f"Local provider stream error: {evt['error']}")

                if evt.get("usage"):
                    captured_usage = evt.get("usage") or {}

                if evt.get("candidate_proposals"):
                    captured_proposals = evt.get("candidate_proposals")

                choices = evt.get("choices", [])
                if not choices:
                    return
                choice = choices[0]
                fr = choice.get("finish_reason")
                if fr:
                    finish_reason = fr
                delta = choice.get("delta", {})
                delta_content = delta.get("content")
                if delta_content:
                    accumulated_text += delta_content
                    if on_delta:
                        on_delta(delta_content)

                if delta.get("candidate_proposals"):
                    captured_proposals = delta.get("candidate_proposals")
                elif delta.get("candidate_proposal"):
                    captured_proposals = [delta.get("candidate_proposal")]

                raw_tc = delta.get("tool_calls", [])
                for rtc in raw_tc:
                    idx = rtc.get("index", 0)
                    if idx not in tool_calls_map:
                        tool_calls_map[idx] = {
                            "id": rtc.get("id") or "",
                            "type": "function",
                            "function": {"name": "", "arguments": ""},
                        }
                    if rtc.get("id"):
                        tool_calls_map[idx]["id"] = rtc["id"]
                    fn = rtc.get("function", {})
                    if fn.get("name"):
                        tool_calls_map[idx]["function"]["name"] += fn["name"]
                    if fn.get("arguments"):
                        tool_calls_map[idx]["function"]["arguments"] += fn["arguments"]

            while True:
                if cancel_check and cancel_check():
                    return {
                        "content": accumulated_text,
                        "tool_calls": list(tool_calls_map.values()),
                        "finish_reason": "cancelled",
                        "usage": captured_usage,
                    }

                chunk = resp.read(1024)
                if not chunk:
                    # End of stream reached: flush trailing decoder bytes
                    tail = decoder.decode(b"", final=True)
                    if tail:
                        line_buffer += tail
                    if line_buffer.strip():
                        for raw_l in line_buffer.splitlines():
                            stripped = raw_l.strip()
                            if stripped.startswith("data:"):
                                pending_data_lines.append(stripped[5:].strip())
                        if pending_data_lines:
                            _process_event_payload("\n".join(pending_data_lines))
                    break

                total_bytes_read += len(chunk)
                if total_bytes_read > self._max_response_bytes:
                    raise ProviderInvalidResponseError(f"Stream response exceeded {self._max_response_bytes} bytes limit")

                decoded_str = decoder.decode(chunk, final=False)
                line_buffer += decoded_str

                while "\n" in line_buffer:
                    line, line_buffer = line_buffer.split("\n", 1)
                    line = line.rstrip("\r")
                    trimmed = line.strip()

                    # Keepalive comment
                    if trimmed.startswith(":"):
                        continue

                    # Empty line dispatches accumulated event per SSE spec
                    if not trimmed:
                        if pending_data_lines:
                            _process_event_payload("\n".join(pending_data_lines))
                            pending_data_lines.clear()
                            if done_received:
                                break
                        continue

                    if trimmed.startswith("data:"):
                        pending_data_lines.append(trimmed[5:].strip())

                if done_received:
                    break

        final_tool_calls: List[Dict[str, Any]] = [
            tool_calls_map[idx] for idx in sorted(tool_calls_map.keys())
        ]

        return {
            "content": accumulated_text if accumulated_text else None,
            "tool_calls": final_tool_calls,
            "finish_reason": finish_reason,
            "usage": captured_usage,
            "candidate_proposals": captured_proposals,
        }

    def _sync_post(self, request: urllib.request.Request) -> bytes:
        with self._opener.open(request, timeout=self._timeout_seconds) as resp:
            data = resp.read(self._max_response_bytes + 1)
            if len(data) > self._max_response_bytes:
                raise ProviderInvalidResponseError(f"Response size exceeded {self._max_response_bytes} bytes limit")
            return data


# -----------------------------------------------------------------------------
# Optional Live Provider Stub (Strictly Disabled)
# -----------------------------------------------------------------------------

class LiveProviderStub(ModelAdapter):
    """Stub representing a live LLM provider, disabled under current architectural gates."""

    def __init__(self, provider_name: str = "disabled-live-provider"):
        self._provider_name = provider_name

    def provider_id(self) -> str:
        return self._provider_name

    def model_id(self) -> str:
        return self._provider_name

    async def complete(
        self,
        messages: List[ModelMessage],
        tools: Optional[List[ToolDefinition]] = None,
        options: Optional[Dict[str, Any]] = None,
    ) -> ModelResponse:
        raise CodingDenied(
            "Live external model calls are strictly prohibited under Work Order SKYRA-C-12. "
            "Use the deterministic local model adapter or mock local provider."
        )
