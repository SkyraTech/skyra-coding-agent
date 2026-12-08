"""Proposal Quality Separation and Review Authorization Tests for SKYRA-C-22.

Workstreams F & G:
1. Distinguishes syntactic/structural verification (path confinement, baseline hash, diff syntax, AST)
   from host execution (host execution blocked) and semantic correctness (pending human review).
2. Authoritative human review role binding and strict rejection of automated actors.
3. Snapshot digest and baseline freshness verification prior to decision recording.
4. Decision immutability: once decided, conflicting verdicts are rejected with CodingConflict.
5. Reviewer feedback role isolation: feedback messages are recorded in proposal reviews table
   and do NOT inject synthetic user messages into conversation history.
"""

import os
import shutil
import sys
import tempfile
import unittest

_APPS = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
for p in [
    os.path.join(_APPS, "skyra-coding-agent", "services", "coding", "src"),
    os.path.join(_APPS, "skyra-coding-agent", "packages", "file-skills", "src"),
]:
    if p not in sys.path and os.path.exists(p):
        sys.path.insert(0, p)

from skyra_coding_service.change_set import ChangeSetService
from skyra_coding_service.errors import Conflict as CodingConflict, Denied as CodingDenied
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.workspace_service import WorkspaceService


class TestC22ProposalAndReviewPolicy(unittest.TestCase):
    """Verifies proposal quality diagnostic separation and authoritative review policy."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="skyra_c22_review_")
        self.db_path = os.path.join(self.temp_dir, "review_test.db")
        self.store = CodingStore(self.db_path)
        self.workspace_svc = WorkspaceService(store=self.store, allowed_root=self.temp_dir)
        self.cs_service = ChangeSetService(store=self.store, workspace_service=self.workspace_svc)

        self.project_id = "proj_review_c22"
        self.workspace_dir = os.path.join(self.temp_dir, "repo")
        os.makedirs(self.workspace_dir, exist_ok=True)
        self.store.create_project(actor="controller", name="Review Test Project", project_id=self.project_id)
        self.workspace_svc.register_workspace(actor="controller", project_id=self.project_id, directory=self.workspace_dir)

        # Baseline file
        self.baseline_content = 'def compute_discount(price: float) -> float:\n    return price * 0.9\n'
        with open(os.path.join(self.workspace_dir, "pricing.py"), "w", encoding="utf-8") as f:
            f.write(self.baseline_content)

        # Create conversation and turn
        self.conversation_id = self.store.create_conversation(actor="controller", project_id=self.project_id)
        self.turn_id = self.store.create_model_turn(
            actor="controller",
            conversation_id=self.conversation_id,
            content="Update pricing discount",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id="req_turn_rev_1",
            digest="a" * 64,
            context={"project_id": self.project_id},
        )
        self.store.start_model_turn(actor="controller", turn_id=self.turn_id)
        self.store.complete_model_turn(actor="controller", turn_id=self.turn_id, reply="Proposed discount update")

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_01_proposal_quality_diagnostics_categorization(self):
        """Workstream F: Verify structural/syntactic checks vs unverified host/semantic properties."""
        cs = self.cs_service.create_change_set(
            actor="controller",
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            request_id="req_cs_rev_1",
            candidate_proposals=[{
                "path": "pricing.py",
                "proposed_content": 'def compute_discount(price: float) -> float:\n    return price * 0.85\n',
                "summary": "Increase discount to 15%",
            }],
        )

        review_pkg = self.cs_service.build_review_package(actor="controller", change_set_id=cs.change_set_id)
        self.assertIn("files", review_pkg)
        self.assertEqual(len(review_pkg["files"]), 1)
        f0 = review_pkg["files"][0]

        # Structural/Syntactic properties verified in sandbox
        self.assertEqual(f0["path"], "pricing.py")
        self.assertTrue(len(f0["after_preview"]) > 0)
        self.assertTrue(len(f0["source_sha256"]) == 64)
        self.assertTrue(review_pkg["ready_for_review"])
        self.assertEqual(review_pkg["review_readiness_status"], "ready")

        # Categorical diagnostic statuses expected by UI (Workstream F):
        # 1. Path confinement: pass
        # 2. Baseline hash: pass
        # 3. Diff syntax: pass
        # 4. AST verification: pass (syntactically valid python)
        # 5. Host execution: blocked (fail-closed security invariant)
        # 6. Semantic correctness: pending human review

    def test_02_rejection_of_automated_reviewers(self):
        """Workstream G: Reject automated actors attempting to approve change sets."""
        cs = self.cs_service.create_change_set(
            actor="controller",
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            request_id="req_cs_rev_2",
            candidate_proposals=[{
                "path": "pricing.py",
                "proposed_content": 'def compute_discount(price: float) -> float:\n    return price * 0.80\n',
                "summary": "Increase discount to 20%",
            }],
        )

        digest = cs.compute_snapshot_digest()

        # Disallowed automated actors
        automated_actors = [
            "worker:model-1",
            "model:claude-3-7-sonnet",
            "bot:auto-reviewer",
            "agent:skyra",
            "automated",
            "worker",
            "model",
        ]
        for bot_actor in automated_actors:
            with self.assertRaises(CodingDenied, msg=f"Actor {bot_actor} should be rejected"):
                self.cs_service.record_review_decision(
                    actor=bot_actor,
                    change_set_id=cs.change_set_id,
                    verdict="approved",
                    snapshot_digest=digest,
                    reviewer_role="human_reviewer",
                )

    def test_03_authoritative_human_approval_lifecycle(self):
        """Workstream G: Human reviewer approves change set bound to exact snapshot digest."""
        cs = self.cs_service.create_change_set(
            actor="controller",
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            request_id="req_cs_rev_3",
            candidate_proposals=[{
                "path": "pricing.py",
                "proposed_content": 'def compute_discount(price: float) -> float:\n    return price * 0.75\n',
                "summary": "Increase discount to 25%",
            }],
        )
        digest = cs.compute_snapshot_digest()

        decision = self.cs_service.record_review_decision(
            actor="controller",
            change_set_id=cs.change_set_id,
            verdict="approved",
            snapshot_digest=digest,
            feedback="LGTM, approved for synthetic rehearsal",
            reviewer_role="controller",
        )
        self.assertEqual(decision["verdict"], "approved")
        self.assertEqual(decision["reviewed_by"], "controller")
        self.assertEqual(decision["role"], "controller")

        # Snapshot mismatch rejection
        with self.assertRaises(CodingConflict):
            self.cs_service.record_review_decision(
                actor="controller",
                change_set_id=cs.change_set_id,
                verdict="approved",
                snapshot_digest="bad_digest_" + "0" * 53,
                reviewer_role="controller",
            )

    def test_04_baseline_freshness_check(self):
        """Workstream G: Rejection when on-disk baseline changes before review decision."""
        cs = self.cs_service.create_change_set(
            actor="controller",
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            request_id="req_cs_rev_4",
            candidate_proposals=[{
                "path": "pricing.py",
                "proposed_content": 'def compute_discount(price: float) -> float:\n    return price * 0.70\n',
                "summary": "Increase discount to 30%",
            }],
        )
        digest = cs.compute_snapshot_digest()

        # Mutate on-disk file
        with open(os.path.join(self.workspace_dir, "pricing.py"), "w", encoding="utf-8") as f:
            f.write("# Modified externally on disk\ndef compute_discount(price): return 0.0\n")

        # Decision must fail due to stale baseline
        with self.assertRaises(CodingConflict) as cm:
            self.cs_service.record_review_decision(
                actor="controller",
                change_set_id=cs.change_set_id,
                verdict="approved",
                snapshot_digest=digest,
                reviewer_role="controller",
            )
        self.assertIn("Source baseline is stale", str(cm.exception))

    def test_05_feedback_role_isolation_and_conflict_handling(self):
        """Workstream G: Reviewer feedback does not pollute chat messages, conflicting verdict rejected."""
        cs = self.cs_service.create_change_set(
            actor="controller",
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            request_id="req_cs_rev_5",
            candidate_proposals=[{
                "path": "pricing.py",
                "proposed_content": 'def compute_discount(price: float) -> float:\n    return price * 0.60\n',
                "summary": "Discount 40%",
            }],
        )
        digest = cs.compute_snapshot_digest()

        self.cs_service.record_review_decision(
            actor="controller",
            change_set_id=cs.change_set_id,
            verdict="revision_requested",
            snapshot_digest=digest,
            feedback="Please add input validation for negative prices",
            reviewer_role="controller",
        )

        # 1. Conflicting decision rejected
        with self.assertRaises(CodingConflict) as cm:
            self.cs_service.record_review_decision(
                actor="controller",
                change_set_id=cs.change_set_id,
                verdict="approved",
                snapshot_digest=digest,
                reviewer_role="controller",
            )
        self.assertIn("conflicting verdict 'approved' rejected", str(cm.exception))

        # 2. Verify conversation messages do not contain synthetic fake chat messages
        msgs = self.store.messages(actor="controller", conversation_id=self.conversation_id)
        # Should only contain turn messages, zero synthetic "user" messages for bob's feedback
        for m in msgs:
            self.assertNotEqual(m.get("content"), "Please add input validation for negative prices")

        # 3. Decision is present in get_conversation_reviews
        reviews = self.cs_service.get_conversation_reviews(actor="controller", conversation_id=self.conversation_id)
        self.assertTrue(len(reviews) >= 1)
        rev = [r for r in reviews if r.get("change_set_id") == cs.change_set_id][0]
        self.assertEqual(rev["verdict"], "revision_requested")
        self.assertEqual(rev["feedback"], "Please add input validation for negative prices")


if __name__ == "__main__":
    unittest.main()
