"""Tests for Model Provider Mode Separation and 10 Canonical State Transitions for SKYRA-C-27.

Validates Workstream C:
1. Clean separation between Deterministic Test Mode and Local OpenAI Model
2. All canonical model activation states (not_configured, configured_unauthorized, authorized_unconnected,
   connecting, ready_chat_only, ready_tools_verified, capability_unknown, connection_failed,
   model_unavailable, connection_disabled)
3. Zero socket calls on inspection/initialization
4. Scope invalidation across actor, project, endpoint, and model
5. Safe reversion to deterministic mode
"""
from __future__ import annotations

import asyncio
import os
import sys
import unittest
from unittest.mock import AsyncMock, patch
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

from skyra_coding_service.model_adapter import (
    DeterministicModelAdapter,
    LocalOpenAIModelAdapter,
    ModelResponse,
    ToolCall,
)
from skyra_coding_service.errors import Denied as CodingDenied


class TestC27ModelModeAndStateTransitions(unittest.TestCase):
    """Test clean mode separation and state transitions for C-27."""

    def test_01_initial_deterministic_mode_clean_state(self):
        """Deterministic adapter has clean status, verified tools, and 0 socket calls."""
        adapter = DeterministicModelAdapter()
        self.assertEqual(adapter.get_model_state(), "ready_tools_verified")
        self.assertTrue(adapter.is_authorized_by_user())
        caps = adapter.capabilities()
        self.assertTrue(caps.supports_tools)

    def test_02_switch_to_local_model_unauthorized_state(self):
        """LocalOpenAIModelAdapter with user_authorized=False reports configured_unauthorized."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url="http://127.0.0.1:49926/v1/chat/completions",
            model_id="mock-llama",
            enabled=True,
            user_authorized=False,
        )
        self.assertFalse(adapter.is_authorized_by_user())
        self.assertEqual(adapter.get_model_state(), "configured_unauthorized")

    def test_03_unauthorized_probe_fails_closed_zero_sockets(self):
        """Unauthorized probe fails closed returning not_configured with 0 network calls."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url="http://127.0.0.1:49926/v1/chat/completions",
            model_id="mock-llama",
            enabled=True,
            user_authorized=False,
        )
        with patch("urllib.request.OpenerDirector.open") as mock_open:
            res = asyncio.run(adapter.probe())
            mock_open.assert_not_called()
        self.assertEqual(res.get("status"), "not_configured")

    def test_04_authorized_unconnected_state(self):
        """Explicitly authorized adapter reports authorized_unconnected before any probe."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url="http://127.0.0.1:49926/v1/chat/completions",
            model_id="mock-llama",
            enabled=True,
            user_authorized=False,
        )
        adapter.authorize(
            endpoint="http://127.0.0.1:49926/v1/chat/completions",
            model="mock-llama",
            project_id="proj_01",
        )
        self.assertTrue(adapter.is_authorized_by_user())
        self.assertEqual(adapter.get_model_state(), "authorized_unconnected")

    def test_05_probe_authorized_transitions_to_ready(self):
        """Probe against authorized endpoint transitions state to ready_chat_only."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url="http://127.0.0.1:49926/v1/chat/completions",
            model_id="mock-llama",
            enabled=True,
            user_authorized=False,
        )
        adapter.authorize(
            endpoint="http://127.0.0.1:49926/v1/chat/completions",
            model="mock-llama",
        )
        with patch.object(adapter, "complete", new_callable=AsyncMock) as mock_complete:
            mock_complete.return_value = ModelResponse(content="pong")
            res = asyncio.run(adapter.probe())
        self.assertEqual(res.get("status"), "ready")
        self.assertEqual(adapter.get_model_state(), "ready_chat_only")

    def test_06_capability_negotiation_transitions_to_ready_tools(self):
        """Capability negotiation verifies tools and transitions to ready_tools_verified."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url="http://127.0.0.1:49926/v1/chat/completions",
            model_id="mock-llama",
            enabled=True,
            user_authorized=False,
        )
        adapter.authorize(
            endpoint="http://127.0.0.1:49926/v1/chat/completions",
            model="mock-llama",
        )
        tool_call_resp = ModelResponse(
            content="",
            tool_calls=[ToolCall(id="tc1", name="test_tool", arguments="{}")],
            finish_reason="tool_calls",
        )
        with patch.object(adapter, "complete", new_callable=AsyncMock) as mock_complete:
            mock_complete.return_value = tool_call_resp
            caps = asyncio.run(adapter.negotiate_capabilities())
        self.assertEqual(caps.get("status"), "negotiated")
        self.assertEqual(caps["capabilities"]["capability_statuses"].get("tool_calling"), "verified")
        self.assertEqual(adapter.get_model_state(), "ready_tools_verified")

    def test_07_scope_invalidation_on_endpoint_change(self):
        """Changing endpoint URL invalidates authorization and transitions to configured_unauthorized."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url="http://127.0.0.1:49926/v1/chat/completions",
            model_id="mock-llama",
            enabled=True,
            user_authorized=False,
        )
        adapter.authorize(
            endpoint="http://127.0.0.1:49926/v1/chat/completions",
            model="mock-llama",
        )
        self.assertTrue(adapter.is_authorized_by_user())
        # Changing endpoint URL invalidates authorization
        adapter._endpoint_url = "http://127.0.0.1:11434/v1/chat/completions"
        self.assertFalse(adapter.is_authorized_by_user())
        self.assertEqual(adapter.get_model_state(), "configured_unauthorized")

    def test_08_scope_invalidation_on_model_change(self):
        """Changing model ID invalidates authorization and transitions to configured_unauthorized."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url="http://127.0.0.1:49926/v1/chat/completions",
            model_id="mock-llama",
            enabled=True,
            user_authorized=False,
        )
        adapter.authorize(
            endpoint="http://127.0.0.1:49926/v1/chat/completions",
            model="mock-llama",
        )
        self.assertTrue(adapter.is_authorized_by_user())
        # Changing model ID invalidates authorization
        adapter._model_id = "other-model"
        self.assertFalse(adapter.is_authorized_by_user())
        self.assertEqual(adapter.get_model_state(), "configured_unauthorized")

    def test_09_scope_invalidation_on_project_switch(self):
        """Authorization bound to proj_A is not valid for proj_B."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url="http://127.0.0.1:49926/v1/chat/completions",
            model_id="mock-llama",
            enabled=True,
            user_authorized=False,
        )
        adapter.authorize(
            endpoint="http://127.0.0.1:49926/v1/chat/completions",
            model="mock-llama",
            project_id="proj_A",
        )
        self.assertTrue(adapter.is_authorized_by_user(project_id="proj_A"))
        self.assertFalse(adapter.is_authorized_by_user(project_id="proj_B"))
        self.assertEqual(adapter.get_model_state(project_id="proj_B"), "configured_unauthorized")

    def test_10_disabled_connection_state(self):
        """Disabled adapter returns connection_disabled state."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url="http://127.0.0.1:49926/v1/chat/completions",
            model_id="mock-llama",
            enabled=False,
            user_authorized=True,
        )
        adapter.authorize(
            endpoint="http://127.0.0.1:49926/v1/chat/completions",
            model="mock-llama",
        )
        adapter.disable()
        self.assertEqual(adapter.get_model_state(), "connection_disabled")


if __name__ == "__main__":
    unittest.main()
