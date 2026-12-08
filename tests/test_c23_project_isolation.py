"""Tests for SKYRA-C-23: Multi-Project Workspace Isolation and Event Correlation."""

import asyncio
import json
import os
import shutil
import sys
import tempfile
import unittest
from uuid import uuid4

_APPS = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
for p in [
    os.path.join(_APPS, "skyra-coding-agent", "services", "coding", "src"),
    os.path.join(_APPS, "skyra-coding-agent", "packages", "file-skills", "src"),
]:
    if p not in sys.path and os.path.exists(p):
        sys.path.insert(0, p)

from skyra_coding_service.agent_orchestration import AgentExecutionService, AgentProgressEvent
from skyra_coding_service.agent_tools import ToolRegistry
from skyra_coding_service.errors import Conflict, Denied
from skyra_coding_service.model_adapter import DeterministicModelAdapter, LocalOpenAIModelAdapter
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.workspace_service import WorkspaceService


class TestC23ProjectIsolation(unittest.TestCase):
    """Verifies strict project isolation, scoped model configuration, and event correlation."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="skyra_c23_iso_")
        self.db_path = os.path.join(self.temp_dir, "test_coding.db")
        self.store = CodingStore(self.db_path)
        self.ws_service = WorkspaceService(store=self.store, allowed_root=self.temp_dir)
        self.tools = ToolRegistry(self.ws_service)
        self.agent_service = AgentExecutionService(
            store=self.store,
            workspace_service=self.ws_service,
            tool_registry=self.tools,
        )

        self.actor = "test_developer"
        self.proj_alpha = "proj_alpha_" + uuid4().hex[:12]
        self.proj_beta = "proj_beta_" + uuid4().hex[:12]

        # Register projects in store & workspace service
        self.dir_alpha = os.path.join(self.temp_dir, "ws_alpha")
        os.makedirs(self.dir_alpha, exist_ok=True)
        self.store.create_project(self.actor, "Project Alpha", self.proj_alpha)
        self.ws_service.register_workspace(self.actor, self.proj_alpha, self.dir_alpha)

        self.dir_beta = os.path.join(self.temp_dir, "ws_beta")
        os.makedirs(self.dir_beta, exist_ok=True)
        self.store.create_project(self.actor, "Project Beta", self.proj_beta)
        self.ws_service.register_workspace(self.actor, self.proj_beta, self.dir_beta)

        # Seed files
        with open(os.path.join(self.dir_alpha, "alpha.py"), "w") as f:
            f.write("def alpha(): return 1\n")
        with open(os.path.join(self.dir_beta, "beta.py"), "w") as f:
            f.write("def beta(): return 2\n")

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _create_turn(self, conv_id: str, proj_id: str) -> str:
        req_id = "req_turn_" + uuid4().hex[:16]
        turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=conv_id,
            content="Generate proposal",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id=req_id,
            digest="a" * 64,
            context={"project_id": proj_id},
        )
        self.store.start_model_turn(self.actor, turn_id)
        self.store.complete_model_turn(self.actor, turn_id, reply="Done")
        return turn_id

    def test_model_adapter_scoping_per_project(self):
        """Configuring model adapter for project alpha does not affect project beta."""
        adapter_alpha = DeterministicModelAdapter(model_id="deterministic-alpha")
        adapter_beta = LocalOpenAIModelAdapter(
            endpoint_url="http://127.0.0.1:11434/v1/chat/completions",
            model_id="llama-beta",
            enabled=False,
            user_authorized=False,
        )

        self.agent_service.set_model_adapter(adapter_alpha, project_id=self.proj_alpha, actor=self.actor)
        self.agent_service.set_model_adapter(adapter_beta, project_id=self.proj_beta, actor=self.actor)

        retrieved_alpha = self.agent_service.get_model_adapter(project_id=self.proj_alpha, actor=self.actor)
        retrieved_beta = self.agent_service.get_model_adapter(project_id=self.proj_beta, actor=self.actor)

        self.assertEqual(retrieved_alpha.model_id(), "deterministic-alpha")
        self.assertEqual(retrieved_beta.model_id(), "llama-beta")
        self.assertEqual(retrieved_alpha.provider_id(), "deterministic")
        self.assertEqual(retrieved_beta.provider_id(), "local-openai")

    def test_event_correlation_contains_project_and_conversation(self):
        """Emitted AgentProgressEvent instances must carry project_id, conversation_id, and request_id."""
        conv_id = self.store.create_conversation(self.actor, self.proj_alpha)
        req_id = "req_" + uuid4().hex[:8]

        run = asyncio.run(self.agent_service.execute_run(
            project_id=self.proj_alpha,
            conversation_id=conv_id,
            actor=self.actor,
            user_message="Explain calculator module",
            request_id=req_id,
        ))

        self.assertGreater(len(run.events), 0)
        for ev in run.events:
            self.assertEqual(ev.project_id, self.proj_alpha)
            self.assertEqual(ev.conversation_id, conv_id)
            self.assertEqual(ev.request_id, req_id)

            # Verify JSON serialization includes correlation fields
            json_str = ev.to_json()
            data = json.loads(json_str)
            self.assertEqual(data["project_id"], self.proj_alpha)
            self.assertEqual(data["conversation_id"], conv_id)
            self.assertEqual(data["request_id"], req_id)

    def test_change_set_isolation_across_projects(self):
        """Change sets belonging to proj_alpha cannot be listed or accessed by proj_beta queries."""
        conv_alpha = self.store.create_conversation(self.actor, self.proj_alpha)
        cs_service = self.agent_service.change_set_service

        cs_alpha = cs_service.create_change_set(
            actor=self.actor,
            project_id=self.proj_alpha,
            conversation_id=conv_alpha,
            turn_id=self._create_turn(conv_alpha, self.proj_alpha),
            request_id="req_1",
            candidate_proposals=[{
                "path": "alpha.py",
                "proposed_content": "def alpha(): return 100\n",
                "summary": "Update alpha return",
            }],
        )

        # Listing for proj_alpha must contain cs_alpha
        sets_alpha = cs_service.list_change_sets(self.actor, self.proj_alpha)
        self.assertEqual(len(sets_alpha), 1)
        self.assertEqual(sets_alpha[0].change_set_id, cs_alpha.change_set_id)

        # Listing for proj_beta must be empty
        sets_beta = cs_service.list_change_sets(self.actor, self.proj_beta)
        self.assertEqual(len(sets_beta), 0)

    def test_synthetic_rehearsal_isolated_within_project(self):
        """Synthetic rehearsal operates in synthetic sandbox and preserves real workspace files."""
        conv_alpha = self.store.create_conversation(self.actor, self.proj_alpha)
        cs_service = self.agent_service.change_set_service

        cs = cs_service.create_change_set(
            actor=self.actor,
            project_id=self.proj_alpha,
            conversation_id=conv_alpha,
            turn_id=self._create_turn(conv_alpha, self.proj_alpha),
            request_id="req_2",
            candidate_proposals=[{
                "path": "alpha.py",
                "proposed_content": "def alpha(): return 999\n",
                "summary": "Update alpha to 999",
            }],
        )

        # Approve change set
        cs_service.record_review_decision(
            actor=self.actor,
            change_set_id=cs.change_set_id,
            verdict="approved",
            snapshot_digest=cs.snapshot_digest,
            reviewer_role="controller",
        )

        # Rehearse in a disposable synthetic clone
        synth_ws = os.path.join(self.temp_dir, "disposable_synth")
        shutil.copytree(self.dir_alpha, synth_ws)

        res = self.agent_service.rehearse_delivery(
            actor=self.actor,
            change_set_id=cs.change_set_id,
            target_workspace=synth_ws,
        )
        self.assertEqual(res["state"], "delivered")

        # Synthetic workspace received update
        with open(os.path.join(synth_ws, "alpha.py"), "r") as f:
            self.assertEqual(f.read(), "def alpha(): return 999\n")

        # Real file in workspace alpha must remain completely untouched (still return 1)
        with open(os.path.join(self.dir_alpha, "alpha.py"), "r") as f:
            real_content = f.read()
        self.assertEqual(real_content, "def alpha(): return 1\n")


if __name__ == "__main__":
    unittest.main()
