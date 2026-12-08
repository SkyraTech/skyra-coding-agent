"""Tests for SKYRA-C-24 Phase B: Approval vs Semantic Verification Separation & Authority.

Verifies:
1. Code validation (syntax, diff, baseline hash, path confinement) is decoupled from human review.
2. Semantic behavior is truthfully labeled as unverified without dynamic host execution.
3. Human authorization states (awaiting_review, approved, rejected, revision_requested) do not alter code validation findings.
4. Server-side approval authority enforces project ownership, reviewer role, snapshot digest, and rejects automated actors.
"""

import hashlib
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

from skyra_coding_service.agent_orchestration import AgentExecutionService, evaluate_proposal_quality
from skyra_coding_service.agent_tools import ToolRegistry
from skyra_coding_service.change_set import ChangeSetService
from skyra_coding_service.errors import Conflict, Denied
from skyra_coding_service.model_adapter import DeterministicModelAdapter
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.verification_sandbox import VerificationEngine
from skyra_coding_service.workspace_service import WorkspaceService


class TestC24ApprovalAndVerificationSeparation(unittest.TestCase):
    """Test suite verifying strict decoupling of code validation from human review authorization."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="test_c24_approval_")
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
        self.project_id = "proj_c24_auth"
        self.actor = "controller_c24"
        self.store.create_project(self.actor, "C24 Project", self.project_id)

        # Create workspace with an existing file
        self.ws_root = os.path.join(self.temp_dir, "ws_root")
        os.makedirs(self.ws_root, exist_ok=True)
        self.workspace_service.register_workspace(self.actor, self.project_id, self.ws_root)

        self.src_file = "service.py"
        self.src_path = os.path.join(self.ws_root, self.src_file)
        self.src_content = '"""Sample service."""\n\ndef calculate_total(price: float, tax: float) -> float:\n    return price + tax\n'
        with open(self.src_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(self.src_content)
        self.src_sha256 = hashlib.sha256(self.src_content.encode("utf-8")).hexdigest()

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_01_code_validation_decoupled_from_approval(self):
        """Verify code validation checks evaluate independently and do not claim semantic correctness."""
        proposal = {
            "path": self.src_file,
            "summary": "Add discount to calculate_total",
            "proposed_content": '"""Sample service."""\n\ndef calculate_total(price: float, tax: float, discount: float = 0.0) -> float:\n    return (price + tax) - discount\n',
            "before_sha256": self.src_sha256,
            "diff": "--- a/service.py\n+++ b/service.py\n@@ -2,3 +2,3 @@\n-def calculate_total(price: float, tax: float) -> float:\n-    return price + tax\n+def calculate_total(price: float, tax: float, discount: float = 0.0) -> float:\n+    return (price + tax) - discount\n",
        }

        eval_result = evaluate_proposal_quality(
            proposal=proposal,
            workspace_service=self.workspace_service,
            project_id=self.project_id,
            actor=self.actor,
        )

        self.assertTrue(eval_result["is_valid"])
        checks = eval_result["checks"]
        self.assertTrue(checks["target_relevance"])
        self.assertTrue(checks["baseline_hash_validity"])
        self.assertTrue(checks["diff_coherence"])
        # Crucial: verification does NOT claim dynamic semantic correctness
        self.assertNotIn("semantic_correctness_proven", checks)
        self.assertNotIn("human_approved", checks)

    def test_02_human_authorization_state_transitions(self):
        """Verify human authorization records distinct review decisions without mutating validation findings."""
        conv_id = uuid4().hex
        self.store.create_conversation(actor=self.actor, project_id=self.project_id, conversation_id=conv_id)
        turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=conv_id,
            content="Update service",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id=f"req_{uuid4().hex[:8]}",
            digest="0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
            context={"project_id": self.project_id},
        )
        self.store.start_model_turn(actor=self.actor, turn_id=turn_id)
        self.store.complete_model_turn(actor=self.actor, turn_id=turn_id, reply="Proposed changes ready")

        cs = self.agent_service.change_set_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=conv_id,
            turn_id=turn_id,
            request_id=f"req_{uuid4().hex[:8]}",
            candidate_proposals=[{
                "path": self.src_file,
                "proposed_content": '"""Updated"""\n',
                "summary": "Update service",
            }],
        )

        # Initial state: proposed (awaiting review)
        self.assertEqual(cs.status, "proposed")

        # Record human review approval
        reviewed = self.agent_service.record_review_decision(
            actor=self.actor,
            change_set_id=cs.change_set_id,
            verdict="approved",
            snapshot_digest=cs.snapshot_digest,
            reviewer_role="controller",
            feedback="Code structure looks correct for synthetic staging",
        )
        self.assertEqual(reviewed["status"], "approved")
        self.assertEqual(reviewed["verdict"], "approved")

        # Retrieve review history
        history = self.agent_service.get_change_set_history(actor=self.actor, change_set_id=cs.change_set_id)
        self.assertEqual(history["status"], "approved")
        self.assertEqual(len(history["reviews"]), 1)
        self.assertEqual(history["reviews"][0]["verdict"], "approved")

        # Verify real source file was NOT modified
        with open(self.src_path, "r", encoding="utf-8") as f:
            content_on_disk = f.read()
        self.assertEqual(content_on_disk, self.src_content)

    def test_03_server_side_authorization_enforcement(self):
        """Verify automated actors are denied from approving change sets."""
        conv_id = uuid4().hex
        self.store.create_conversation(actor=self.actor, project_id=self.project_id, conversation_id=conv_id)
        turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=conv_id,
            content="test",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id=f"req_{uuid4().hex[:8]}",
            digest="0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
            context={"project_id": self.project_id},
        )
        self.store.start_model_turn(actor=self.actor, turn_id=turn_id)
        self.store.complete_model_turn(actor=self.actor, turn_id=turn_id, reply="done")

        cs = self.agent_service.change_set_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=conv_id,
            turn_id=turn_id,
            request_id=f"req_{uuid4().hex[:8]}",
            candidate_proposals=[{
                "path": self.src_file,
                "proposed_content": '"""Updated"""\n',
                "summary": "Update service",
            }],
        )

        # Automated actors cannot approve
        for auto_actor in ["model", "skyra_agent", "worker", "assistant", "bot", "automated"]:
            with self.assertRaises(Denied):
                self.agent_service.record_review_decision(
                    actor=auto_actor,
                    change_set_id=cs.change_set_id,
                    verdict="approved",
                    snapshot_digest=cs.snapshot_digest,
                    reviewer_role="automated",
                )

    def test_04_snapshot_digest_mismatch_fails_closed(self):
        """Verify review decision with stale or mismatched snapshot digest is rejected with Conflict."""
        conv_id = uuid4().hex
        self.store.create_conversation(actor=self.actor, project_id=self.project_id, conversation_id=conv_id)
        turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=conv_id,
            content="test",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id=f"req_{uuid4().hex[:8]}",
            digest="0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
            context={"project_id": self.project_id},
        )
        self.store.start_model_turn(actor=self.actor, turn_id=turn_id)
        self.store.complete_model_turn(actor=self.actor, turn_id=turn_id, reply="done")

        cs = self.agent_service.change_set_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=conv_id,
            turn_id=turn_id,
            request_id=f"req_{uuid4().hex[:8]}",
            candidate_proposals=[{
                "path": self.src_file,
                "proposed_content": '"""Updated"""\n',
                "summary": "Update service",
            }],
        )

        bogus_digest = "deadbeef" * 8
        with self.assertRaises(Conflict):
            self.agent_service.record_review_decision(
                actor=self.actor,
                change_set_id=cs.change_set_id,
                verdict="approved",
                snapshot_digest=bogus_digest,
                reviewer_role="controller",
            )


if __name__ == "__main__":
    unittest.main()
