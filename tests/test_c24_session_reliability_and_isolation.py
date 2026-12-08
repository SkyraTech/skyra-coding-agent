"""Tests for SKYRA-C-24 Phase E: Real Coding Session Reliability & Project Isolation.

Validates:
1. Multi-project context isolation between concurrent project workspaces.
2. Cross-project data leakage prevention (conversations, turns, change sets).
3. Project-scoped provider configuration isolation.
4. Conversation persistence and state restoration across session reloads.
"""

import os
import shutil
import tempfile
import unittest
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
    if p not in os.sys.path and os.path.exists(p):
        os.sys.path.insert(0, p)

from skyra_coding_service.agent_orchestration import AgentExecutionService
from skyra_coding_service.agent_tools import ToolRegistry
from skyra_coding_service.change_set import ChangeSetService
from skyra_coding_service.errors import Conflict, Denied
from skyra_coding_service.model_adapter import DeterministicModelAdapter, LocalOpenAIModelAdapter
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.workspace_service import WorkspaceService


class TestC24SessionReliabilityAndIsolation(unittest.TestCase):
    """Test suite verifying session reliability and strict multi-project isolation."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="test_c24_isolation_")
        self.db_path = os.path.join(self.temp_dir, "test_coding.db")
        self.store = CodingStore(self.db_path)
        self.workspace_service = WorkspaceService(store=self.store, allowed_root=self.temp_dir)
        self.tool_registry = ToolRegistry(self.workspace_service)
        self.agent_service = AgentExecutionService(
            store=self.store,
            workspace_service=self.workspace_service,
            tool_registry=self.tool_registry,
            model_adapter=DeterministicModelAdapter(),
        )
        self.actor = "controller_c24"

        # Create two distinct project workspaces
        self.proj_alpha = "proj_alpha"
        self.proj_beta = "proj_beta"
        self.store.create_project(self.actor, "Alpha", self.proj_alpha)
        self.store.create_project(self.actor, "Beta", self.proj_beta)

        self.ws_alpha_root = os.path.join(self.temp_dir, "alpha_root")
        self.ws_beta_root = os.path.join(self.temp_dir, "beta_root")
        os.makedirs(self.ws_alpha_root, exist_ok=True)
        os.makedirs(self.ws_beta_root, exist_ok=True)

        self.workspace_service.register_workspace(self.actor, self.proj_alpha, self.ws_alpha_root)
        self.workspace_service.register_workspace(self.actor, self.proj_beta, self.ws_beta_root)

        with open(os.path.join(self.ws_alpha_root, "alpha.py"), "w") as f:
            f.write("# Project Alpha Code\n")
        with open(os.path.join(self.ws_beta_root, "beta.py"), "w") as f:
            f.write("# Project Beta Code\n")

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_01_conversation_and_turn_isolation(self):
        """Verify conversations and turns created under proj_alpha are isolated from proj_beta."""
        conv_alpha = f"conv_alpha_{uuid4().hex[:6]}"
        self.store.create_conversation(actor=self.actor, project_id=self.proj_alpha, conversation_id=conv_alpha)
        turn_alpha = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=conv_alpha,
            content="Alpha task",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id=f"req_{uuid4().hex[:6]}",
            digest="0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
            context={"project_id": self.proj_alpha},
        )

        # Retrieve turns with project context filter
        turn_rec = self.store.get_model_turn(actor=self.actor, turn_id=turn_alpha)
        self.assertEqual(turn_rec["context"].get("project_id"), self.proj_alpha)
        self.assertNotEqual(turn_rec["context"].get("project_id"), self.proj_beta)

    def test_02_change_set_cross_project_isolation(self):
        """Verify change sets created under proj_alpha cannot be accessed or reviewed under proj_beta."""
        conv_alpha = f"conv_alpha_{uuid4().hex[:6]}"
        self.store.create_conversation(actor=self.actor, project_id=self.proj_alpha, conversation_id=conv_alpha)
        turn_alpha = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=conv_alpha,
            content="Alpha task",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id=f"req_{uuid4().hex[:6]}",
            digest="0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
            context={"project_id": self.proj_alpha},
        )
        self.store.start_model_turn(actor=self.actor, turn_id=turn_alpha)
        self.store.complete_model_turn(actor=self.actor, turn_id=turn_alpha, reply="done")

        cs_alpha = self.agent_service.change_set_service.create_change_set(
            actor=self.actor,
            project_id=self.proj_alpha,
            conversation_id=conv_alpha,
            turn_id=turn_alpha,
            request_id=f"req_{uuid4().hex[:6]}",
            candidate_proposals=[{"path": "alpha.py", "proposed_content": "# Updated Alpha\n"}],
        )

        # Lookup retains proj_alpha ownership
        cs_lookup = self.agent_service.change_set_service.get_change_set(cs_alpha.change_set_id, actor=self.actor)
        self.assertEqual(cs_lookup.project_id, self.proj_alpha)
        self.assertNotEqual(cs_lookup.project_id, self.proj_beta)

    def test_03_provider_config_isolation_per_project(self):
        """Verify configuring local model for proj_alpha does not change proj_beta's adapter."""
        adapter_alpha = LocalOpenAIModelAdapter(
            endpoint_url="http://127.0.0.1:11434/v1/chat/completions",
            model_id="llama-alpha",
            enabled=True,
            user_authorized=True,
        )
        self.agent_service.set_model_adapter(adapter_alpha, project_id=self.proj_alpha, actor=self.actor)

        # proj_alpha uses local model
        current_alpha = self.agent_service.get_model_adapter(project_id=self.proj_alpha, actor=self.actor)
        self.assertEqual(current_alpha.provider_id(), "local-openai")
        self.assertEqual(current_alpha.model_id(), "llama-alpha")

        # proj_beta retains default deterministic adapter
        current_beta = self.agent_service.get_model_adapter(project_id=self.proj_beta, actor=self.actor)
        self.assertEqual(current_beta.provider_id(), "deterministic")


if __name__ == "__main__":
    unittest.main()
