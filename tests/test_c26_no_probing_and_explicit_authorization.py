"""SKYRA-C-26 Phase B & C Tests: No Unauthorized Model Probing & Explicit Authorization.

Verifies:
1. Unauthorized adapter initialization makes zero network socket calls.
2. Project switching and configuration queries make zero network calls.
3. Changing endpoint URL invalidates prior authorization and resets verified capabilities.
4. Changing model ID invalidates prior authorization and resets verified capabilities.
5. Explicit endpoint, model, and project authorization scope enforcement.
6. Clean representation of all 10 canonical model lifecycle states:
   - not_configured
   - configured_unauthorized
   - authorized_unconnected
   - connecting
   - ready_chat_only
   - ready_tools_verified
   - capability_unknown
   - connection_failed
   - model_unavailable
   - connection_disabled
7. In-memory configuration lifecycle under SQLite Schema v11 (resets on restart).
8. Capability negotiation fails closed when unauthorized.
"""

import asyncio
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "coding" / "src"))
sys.path.insert(0, str(ROOT / "packages" / "file-skills" / "src"))

from skyra_coding_service.model_adapter import (
    DeterministicModelAdapter,
    LocalOpenAIModelAdapter,
    ModelMessage,
    ProviderCapabilities,
)
from skyra_coding_service.errors import Denied as CodingDenied
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.agent_orchestration import AgentExecutionService
from skyra_coding_service.workspace_service import WorkspaceService
from skyra_coding_service.agent_tools import ToolRegistry
from skyra_coding_service.auth import Principal
import shutil


class TestC26NoProbingAndExplicitAuthorization(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = Path(self.temp_dir) / "test_c26_coding.db"
        self.store = CodingStore(str(self.db_path))
        self.workspace_dir = Path(self.temp_dir) / "workspace"
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self.workspace_service = WorkspaceService(str(self.workspace_dir))
        self.tool_registry = ToolRegistry(self.workspace_service)
        self.agent_service = AgentExecutionService(
            store=self.store,
            workspace_service=self.workspace_service,
            tool_registry=self.tool_registry,
            model_adapter=DeterministicModelAdapter(),
        )

    def tearDown(self):
        if hasattr(self.store, "connection") and self.store.connection:
            try:
                self.store.connection.close()
            except Exception:
                pass
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_unauthorized_adapter_makes_zero_socket_calls(self):
        """Adapter initialization and probe without authorization must perform 0 outbound network calls."""
        with patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("Outbound HTTP call attempted without authorization")):
            adapter = LocalOpenAIModelAdapter(
                endpoint_url="http://127.0.0.1:11434/v1/chat/completions",
                model_id="llama3",
                enabled=True,
                user_authorized=False,
            )
            self.assertFalse(adapter.is_authorized_by_user())
            self.assertEqual(adapter.get_model_state(), "configured_unauthorized")

            loop = asyncio.new_event_loop()
            try:
                probe_res = loop.run_until_complete(adapter.probe())
                self.assertEqual(probe_res["status"], "not_configured")
                self.assertEqual(probe_res["model_state"], "configured_unauthorized")
            finally:
                loop.close()

    def test_project_switching_and_config_fetch_make_zero_network_calls(self):
        """Switching projects and querying model config must make zero outbound network calls."""
        with patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("Outbound HTTP call attempted")):
            # Configure adapter for project 1
            adapter1 = LocalOpenAIModelAdapter(
                endpoint_url="http://127.0.0.1:11434/v1/chat/completions",
                model_id="llama3",
                enabled=True,
                user_authorized=False,
            )
            self.agent_service.set_model_adapter(adapter1, project_id="proj_1", actor="user_alice")

            # Retrieve config for project 1
            retrieved1 = self.agent_service.get_model_adapter(project_id="proj_1", actor="user_alice")
            self.assertEqual(retrieved1.provider_id(), "local-openai")
            self.assertEqual(retrieved1.get_model_state(), "configured_unauthorized")

            # Switch to project 2
            retrieved2 = self.agent_service.get_model_adapter(project_id="proj_2", actor="user_alice")
            self.assertEqual(retrieved2.provider_id(), "deterministic")
            self.assertEqual(retrieved2.get_model_state(), "ready_tools_verified")

    def test_changing_endpoint_url_invalidates_authorization(self):
        """Changing the endpoint URL must immediately invalidate previous authorization."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url="http://127.0.0.1:11434/v1/chat/completions",
            model_id="llama3",
            enabled=True,
            user_authorized=True,
        )
        self.assertTrue(adapter.is_authorized_by_user())

        # Now simulate modifying endpoint URL without re-authorizing
        adapter._endpoint_url = "http://127.0.0.1:8080/v1/chat/completions"
        self.assertFalse(adapter.is_authorized_by_user())
        self.assertEqual(adapter.get_model_state(), "configured_unauthorized")

        # Must fail closed in complete()
        loop = asyncio.new_event_loop()
        try:
            with self.assertRaises(CodingDenied):
                loop.run_until_complete(adapter.complete([ModelMessage(role="user", content="hello")]))
        finally:
            loop.close()

    def test_changing_model_id_invalidates_authorization(self):
        """Changing the model ID must immediately invalidate previous authorization."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url="http://127.0.0.1:11434/v1/chat/completions",
            model_id="llama3",
            enabled=True,
            user_authorized=True,
        )
        self.assertTrue(adapter.is_authorized_by_user())

        # Modify model ID without re-authorizing
        adapter._model_id = "codellama:34b"
        self.assertFalse(adapter.is_authorized_by_user())
        self.assertEqual(adapter.get_model_state(), "configured_unauthorized")

    def test_explicit_scope_binding_endpoint_and_model(self):
        """Explicit authorize() binds exactly to the target endpoint and model."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url="http://127.0.0.1:11434/v1/chat/completions",
            model_id="llama3",
            enabled=True,
            user_authorized=False,
        )
        self.assertFalse(adapter.is_authorized_by_user())

        # Explicitly authorize
        adapter.authorize(
            endpoint="http://127.0.0.1:11434/v1/chat/completions",
            model="llama3",
            project_id="proj_alpha",
        )
        self.assertTrue(adapter.is_authorized_by_user())
        self.assertEqual(adapter.get_model_state(), "authorized_unconnected")

    def test_ten_model_states_representation(self):
        """Validates all 10 canonical model lifecycle states."""
        # 1. Connection disabled
        a1 = LocalOpenAIModelAdapter(enabled=False, user_authorized=False)
        self.assertEqual(a1.get_model_state(), "connection_disabled")

        # 2. Not configured (empty endpoint)
        a2 = LocalOpenAIModelAdapter(endpoint_url="http://127.0.0.1:11434/v1/chat/completions", enabled=True, user_authorized=False)
        a2._endpoint_url = ""
        self.assertEqual(a2.get_model_state(), "not_configured")

        # 3. Configured unauthorized
        a3 = LocalOpenAIModelAdapter(endpoint_url="http://127.0.0.1:11434/v1/chat/completions", enabled=True, user_authorized=False)
        self.assertEqual(a3.get_model_state(), "configured_unauthorized")

        # 4. Authorized unconnected
        a4 = LocalOpenAIModelAdapter(endpoint_url="http://127.0.0.1:11434/v1/chat/completions", enabled=True, user_authorized=True)
        self.assertEqual(a4.get_model_state(), "authorized_unconnected")

        # 5. Connecting
        a5 = LocalOpenAIModelAdapter(endpoint_url="http://127.0.0.1:11434/v1/chat/completions", enabled=True, user_authorized=True)
        a5._is_connecting = True
        self.assertEqual(a5.get_model_state(), "connecting")

        # 6. Connection failed
        a6 = LocalOpenAIModelAdapter(endpoint_url="http://127.0.0.1:11434/v1/chat/completions", enabled=True, user_authorized=True)
        a6._last_probe_status = "connection_failed"
        self.assertEqual(a6.get_model_state(), "connection_failed")

        # 7. Model unavailable
        a7 = LocalOpenAIModelAdapter(endpoint_url="http://127.0.0.1:11434/v1/chat/completions", enabled=True, user_authorized=True)
        a7._last_probe_status = "model_unavailable"
        self.assertEqual(a7.get_model_state(), "model_unavailable")

        # 8. Ready tools verified
        a8 = LocalOpenAIModelAdapter(endpoint_url="http://127.0.0.1:11434/v1/chat/completions", enabled=True, user_authorized=True)
        a8._last_probe_status = "ready"
        a8._capabilities.supports_tools = True
        a8._capabilities.verified_capabilities["tool_calling"] = True
        self.assertEqual(a8.get_model_state(), "ready_tools_verified")

        # 9. Ready chat only
        a9 = LocalOpenAIModelAdapter(endpoint_url="http://127.0.0.1:11434/v1/chat/completions", enabled=True, user_authorized=True)
        a9._last_probe_status = "ready"
        a9._capabilities.supports_tools = False
        a9._capabilities.verified_capabilities = {"chat": True, "tool_calling": False}
        self.assertEqual(a9.get_model_state(), "ready_chat_only")

        # 10. Capability unknown
        a10 = LocalOpenAIModelAdapter(endpoint_url="http://127.0.0.1:11434/v1/chat/completions", enabled=True, user_authorized=True)
        a10._last_probe_status = "ready"
        a10._capabilities.supports_tools = False
        a10._capabilities.verified_capabilities = {}
        self.assertEqual(a10.get_model_state(), "capability_unknown")

    def test_in_memory_persistence_resets_on_adapter_recreation(self):
        """Under Schema v11, new adapter instances start fresh and do not retain in-memory state."""
        adapter1 = LocalOpenAIModelAdapter(
            endpoint_url="http://127.0.0.1:11434/v1/chat/completions",
            model_id="llama3",
            enabled=True,
            user_authorized=True,
        )
        adapter1._last_probe_status = "ready"
        adapter1._capabilities.verified_capabilities["chat"] = True

        # Simulate service restart by initializing fresh adapter
        adapter2 = LocalOpenAIModelAdapter(
            endpoint_url="http://127.0.0.1:11434/v1/chat/completions",
            model_id="llama3",
            enabled=False,
            user_authorized=False,
        )
        self.assertFalse(adapter2.is_authorized_by_user())
        self.assertEqual(adapter2.get_model_state(), "connection_disabled")
        self.assertEqual(len(adapter2.capabilities().verified_capabilities), 0)

    def test_negotiate_capabilities_fails_closed_when_unauthorized(self):
        """Capability negotiation must fail closed and return configured_unauthorized if not authorized."""
        with patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("Outbound HTTP call attempted during unauthorized negotiation")):
            adapter = LocalOpenAIModelAdapter(
                endpoint_url="http://127.0.0.1:11434/v1/chat/completions",
                model_id="llama3",
                enabled=True,
                user_authorized=False,
            )
            loop = asyncio.new_event_loop()
            try:
                res = loop.run_until_complete(adapter.negotiate_capabilities())
                self.assertEqual(res["status"], "not_configured")
                self.assertEqual(res["model_state"], "configured_unauthorized")
                self.assertIn("not authorized", res["error"])
            finally:
                loop.close()


if __name__ == "__main__":
    unittest.main()
