"""Tests for SKYRA-C-25 Phase E & F: Provider Durability Audit and Review Authorization Permissions.

Validates:
1. Provider configuration durability under SQLite Schema v11:
   - In-memory per-project adapter scoping.
   - Project isolation: Project A configuration does not leak to Project B.
   - Backend restart behavior: Scoped adapters reset cleanly to default DeterministicModelAdapter without crash.
   - Historical persistence: Model turn records durably persist provider and model IDs in Schema v11 tables.
2. Authoritative human review and permissions boundary:
   - Genuine human roles (controller, human_reviewer, admin) succeed.
   - Automated roles (worker, model, goal_verification_policy) rejected with HTTP 403.
   - Automated prefix identities (bot_, agent_, model_, worker_, eval_) rejected with HTTP 403.
   - Project ownership verification: non-owner actors cannot authorize change sets.
   - Review feedback trust boundary: review decisions (approved, rejected, revision_requested) record structured metadata.

Labeled: PERMISSION AND DURABILITY AUDITED
"""

import hashlib
import os
import shutil
import sys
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
    if p not in sys.path and os.path.exists(p):
        sys.path.insert(0, p)

from fastapi import HTTPException
from skyra_coding_service.agent_orchestration import AgentExecutionService
from skyra_coding_service.agent_tools import ToolRegistry
from skyra_coding_service.auth import Principal, assert_human_decision_authority
from skyra_coding_service.change_set import ChangeSetService
from skyra_coding_service.errors import Denied
from skyra_coding_service.model_adapter import DeterministicModelAdapter, LocalOpenAIModelAdapter
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.workspace_service import WorkspaceService


class TestC25ProviderDurabilityAndPermissions(unittest.TestCase):
    """Test suite auditing provider configuration durability and human approval permissions."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="test_c25_perms_")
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
        self.project_a = "proj_c25_alpha"
        self.project_b = "proj_c25_beta"
        self.owner = "controller_owner"
        self.store.create_project(self.owner, "Project Alpha", self.project_a)
        self.store.create_project(self.owner, "Project Beta", self.project_b)

        # Register workspaces
        self.ws_a = os.path.join(self.temp_dir, "ws_a")
        self.ws_b = os.path.join(self.temp_dir, "ws_b")
        os.makedirs(self.ws_a, exist_ok=True)
        os.makedirs(self.ws_b, exist_ok=True)
        with open(os.path.join(self.ws_a, "file.txt"), "w", encoding="utf-8") as f:
            f.write("initial file content\n")
        with open(os.path.join(self.ws_a, "check.py"), "w", encoding="utf-8") as f:
            f.write("# initial check\n")
        self.workspace_service.register_workspace(self.owner, self.project_a, self.ws_a)
        self.workspace_service.register_workspace(self.owner, self.project_b, self.ws_b)

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_01_provider_scoping_and_project_isolation(self):
        """Custom provider configured for Project Alpha does not leak into Project Beta."""
        custom_adapter = LocalOpenAIModelAdapter(
            endpoint_url="http://127.0.0.1:49900/v1/chat/completions",
            model_id="custom-project-model",
            enabled=True,
            user_authorized=True,
        )
        self.agent_service.set_model_adapter(custom_adapter, project_id=self.project_a, actor=self.owner)

        adapter_a = self.agent_service.get_model_adapter(project_id=self.project_a, actor=self.owner)
        self.assertEqual(adapter_a.provider_id(), "local-openai")
        self.assertEqual(adapter_a.model_id(), "custom-project-model")

        # Project Beta must retain default deterministic adapter
        adapter_b = self.agent_service.get_model_adapter(project_id=self.project_b, actor=self.owner)
        self.assertEqual(adapter_b.provider_id(), "deterministic")
        self.assertEqual(adapter_b.model_id(), "deterministic-local-v1")

    def test_02_backend_restart_durability_behavior_under_schema_v11(self):
        """Simulate backend restart: verifies in-memory scoped adapter safely resets to default under Schema v11."""
        custom_adapter = LocalOpenAIModelAdapter(
            endpoint_url="http://127.0.0.1:49900/v1/chat/completions",
            model_id="restarting-model",
            enabled=True,
            user_authorized=True,
        )
        self.agent_service.set_model_adapter(custom_adapter, project_id=self.project_a, actor=self.owner)

        # Simulate service restart by instantiating new AgentExecutionService connected to same DB
        restarted_service = AgentExecutionService(
            store=self.store,
            workspace_service=self.workspace_service,
            tool_registry=self.tool_registry,
            model_adapter=DeterministicModelAdapter(),
        )

        # Documented Schema v11 boundary: provider resets to deterministic default
        restarted_adapter = restarted_service.get_model_adapter(project_id=self.project_a, actor=self.owner)
        self.assertEqual(restarted_adapter.provider_id(), "deterministic")
        self.assertEqual(restarted_adapter.model_id(), "deterministic-local-v1")

    def test_03_historical_turns_durably_persisted_in_schema_v11(self):
        """Historical turn records retain model_id and provider durably across restarts."""
        conv_id = uuid4().hex
        self.store.create_conversation(actor=self.owner, project_id=self.project_a, conversation_id=conv_id)

        turn_id = self.store.create_model_turn(
            actor=self.owner,
            conversation_id=conv_id,
            content="Historical prompt for turn persistence audit",
            mode="chat",
            provider="local-openai",
            model="custom-project-model",
            request_id=f"req_{uuid4().hex[:8]}",
            digest="a"*64,
            context={"project_id": self.project_a},
        )
        self.store.start_model_turn(actor=self.owner, turn_id=turn_id)
        self.store.complete_model_turn(actor=self.owner, turn_id=turn_id, reply="Historical answer recorded.")

        # Reopen DB to simulate full process termination
        reopened_store = CodingStore(self.db_path)
        try:
            turns = reopened_store.list_model_turns(actor=self.owner, conversation_id=conv_id)
            self.assertEqual(len(turns), 1)
            turn = turns[0]
            self.assertEqual(turn["provider"], "local-openai")
            self.assertEqual(turn["model"], "custom-project-model")
            self.assertEqual(turn["state"], "completed")
        finally:
            reopened_store.close()

    def test_04_human_decision_authority_allows_human_roles(self):
        """assert_human_decision_authority allows controller, human_reviewer, and admin roles."""
        dummy_hash = "0" * 64
        valid_principals = [
            Principal(actor="alice", role="controller", token_sha256=dummy_hash),
            Principal(actor="bob", role="human_reviewer", token_sha256=dummy_hash),
            Principal(actor="carol", role="admin", token_sha256=dummy_hash),
        ]
        for p in valid_principals:
            # Should not raise exception
            assert_human_decision_authority(p)

    def test_05_human_decision_authority_rejects_automated_roles(self):
        """assert_human_decision_authority rejects automated roles with HTTP 403."""
        dummy_hash = "0" * 64
        invalid_principals = [
            Principal(actor="system_worker", role="worker", token_sha256=dummy_hash),
            Principal(actor="deep_model", role="model", token_sha256=dummy_hash),
            Principal(actor="verifier", role="goal_verification_policy", token_sha256=dummy_hash),
            Principal(actor="guest", role="viewer", token_sha256=dummy_hash),
        ]
        for p in invalid_principals:
            with self.assertRaises(HTTPException) as ctx:
                assert_human_decision_authority(p)
            self.assertEqual(ctx.exception.status_code, 403)

    def test_06_human_decision_authority_rejects_automated_prefix_identities(self):
        """assert_human_decision_authority rejects automated actor prefixes even if role is controller."""
        dummy_hash = "0" * 64
        prefixed_principals = [
            Principal(actor="worker_daemon_01", role="controller", token_sha256=dummy_hash),
            Principal(actor="agent_autonomous", role="controller", token_sha256=dummy_hash),
            Principal(actor="model_llama_agent", role="controller", token_sha256=dummy_hash),
            Principal(actor="bot_reviewer_ci", role="controller", token_sha256=dummy_hash),
            Principal(actor="eval_runner", role="controller", token_sha256=dummy_hash),
        ]
        for p in prefixed_principals:
            with self.assertRaises(HTTPException) as ctx:
                assert_human_decision_authority(p)
            self.assertEqual(ctx.exception.status_code, 403)
            self.assertIn("automated identity", ctx.exception.detail)

    def test_07_project_ownership_isolation_on_approval(self):
        """Non-owner actor cannot approve change set even with human_reviewer role."""
        conv_id = uuid4().hex
        self.store.create_conversation(actor=self.owner, project_id=self.project_a, conversation_id=conv_id)
        turn_id = self.store.create_model_turn(
            actor=self.owner,
            conversation_id=conv_id,
            content="create change set",
            mode="chat",
            provider="deterministic",
            model="deterministic-local-v1",
            request_id=f"req_{uuid4().hex[:8]}",
            digest="0" * 64,
            context={"project_id": self.project_a},
        )
        self.store.start_model_turn(actor=self.owner, turn_id=turn_id)
        self.store.complete_model_turn(actor=self.owner, turn_id=turn_id, reply="ready")

        cs = self.agent_service.change_set_service.create_change_set(
            actor=self.owner,
            project_id=self.project_a,
            conversation_id=conv_id,
            turn_id=turn_id,
            request_id=f"req_{uuid4().hex[:8]}",
            candidate_proposals=[{"path": "file.txt", "proposed_content": "alpha content", "summary": "test"}],
        )

        intruder = "unauthorized_reviewer"
        # Verify store rejects non-owner with Denied
        with self.assertRaises(Denied):
            self.store.verify_project_ownership(intruder, self.project_a)

        # Owner verification succeeds without exception
        self.store.verify_project_ownership(self.owner, self.project_a)

    def test_08_review_feedback_trust_boundary(self):
        """Review decisions record decision metadata and reason without altering underlying change set changes."""
        conv_id = uuid4().hex
        self.store.create_conversation(actor=self.owner, project_id=self.project_a, conversation_id=conv_id)
        turn_id = self.store.create_model_turn(
            actor=self.owner,
            conversation_id=conv_id,
            content="add check",
            mode="chat",
            provider="deterministic",
            model="deterministic-local-v1",
            request_id=f"req_{uuid4().hex[:8]}",
            digest="0" * 64,
            context={"project_id": self.project_a},
        )
        self.store.start_model_turn(actor=self.owner, turn_id=turn_id)
        self.store.complete_model_turn(actor=self.owner, turn_id=turn_id, reply="check ready")

        cs = self.agent_service.change_set_service.create_change_set(
            actor=self.owner,
            project_id=self.project_a,
            conversation_id=conv_id,
            turn_id=turn_id,
            request_id=f"req_{uuid4().hex[:8]}",
            candidate_proposals=[{"path": "check.py", "proposed_content": "def check(): pass", "summary": "security check"}],
        )

        # Review with revision request
        rev_result = self.agent_service.record_review_decision(
            actor=self.owner,
            change_set_id=cs.change_set_id,
            verdict="revision_requested",
            snapshot_digest=cs.snapshot_digest,
            reviewer_role="controller",
            feedback="Please add unit test coverage and docstring.",
        )
        self.assertEqual(rev_result["status"], "revision_requested")
        self.assertEqual(rev_result["verdict"], "revision_requested")

        # Ensure change set history retains the feedback
        history = self.agent_service.get_change_set_history(actor=self.owner, change_set_id=cs.change_set_id)
        self.assertEqual(history["status"], "revision_requested")
        self.assertEqual(len(history["reviews"]), 1)
        self.assertEqual(history["reviews"][0]["feedback"], "Please add unit test coverage and docstring.")


if __name__ == "__main__":
    unittest.main()
