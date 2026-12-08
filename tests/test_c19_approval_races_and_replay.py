"""Authoritative Approval Enforcement and Replay Protection Test Suite (SKYRA-C-19 Phase C).

Architecture Gates & Invariants:
- DEC-03 strictly OPEN: Zero production persistence cutover.
- DEC-08 strictly OPEN: Zero touches to skyra-jarvis or skyra-log-hub.
- Source of truth is SQLite coding_proposal_reviews, not client status or memory cache.
- 10-point revalidation at rehearsal time: principal, ownership, digest match, decider,
  reviewer role, freshness, non-superseded state, synthetic destination confinement.
- Fail-closed against races, replays, and unauthorized approvals.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from skyra_coding_service.change_set import ChangeSetService
from skyra_coding_service.delivery_coordinator import DeliveryCoordinator
from skyra_coding_service.errors import Conflict as CodingConflict, Denied as CodingDenied
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.synthetic_rehearsal import SyntheticRehearsalService
from skyra_coding_service.workspace_service import WorkspaceService


class TestC19ApprovalRacesAndReplay(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="skyra_c19_approval_"))
        self.db_path = self.temp_dir / "coding.sqlite3"
        self.synth_root = self.temp_dir / "synthetic"
        self.synth_root.mkdir(parents=True, exist_ok=True)
        self.ws_dir = self.synth_root / "workspace"
        self.ws_dir.mkdir(parents=True, exist_ok=True)
        self.evidence_dir = self.temp_dir / "evidence"
        self.evidence_dir.mkdir(parents=True, exist_ok=True)

        self.store = CodingStore(self.db_path)
        self.actor = "human_developer_alice"
        self.project_id = "proj_c19_appr"
        self.conv_id = uuid4().hex

        self.store.create_project(
            actor=self.actor,
            project_id=self.project_id,
            name="C19 Approval Project",
        )
        self.store.set_policy(
            actor=self.actor,
            project_id=self.project_id,
            mode="full",
            resources=["calculator.py", "test_calculator.py"],
        )
        self.store.create_conversation(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
        )

        (self.ws_dir / "calculator.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
        (self.ws_dir / "test_calculator.py").write_text("def test_add(): pass\n", encoding="utf-8")

        self.ws_service = WorkspaceService(store=self.store, allowed_root=str(self.synth_root))
        self.ws_service.register_workspace(actor=self.actor, project_id=self.project_id, directory=str(self.ws_dir))
        self.cs_service = ChangeSetService(store=self.store, workspace_service=self.ws_service)
        self.delivery_coordinator = DeliveryCoordinator(store=self.store, evidence_root=self.evidence_dir)
        self.rehearsal_service = SyntheticRehearsalService(
            store=self.store,
            change_set_service=self.cs_service,
            delivery_coordinator=self.delivery_coordinator,
            synthetic_root=self.synth_root,
        )

        # Create model turn
        self.turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conv_id,
            content="Initial code change request",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id="req_turn_01",
            digest="a" * 64,
            context={"project_id": self.project_id},
        )
        self.store.start_model_turn(actor=self.actor, turn_id=self.turn_id)
        self.store.complete_model_turn(actor=self.actor, turn_id=self.turn_id, reply="Proposed change set")

    def tearDown(self) -> None:
        try:
            self.store.close()
        except Exception:
            pass
        if os.path.exists(self.temp_dir):
            shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_01_rehearsal_rejects_in_memory_status_spoofing(self) -> None:
        """Rehearsal queries SQLite store directly; spoofing cs.status in memory fails closed."""
        cs = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=self.turn_id,
            request_id="req_cs_spoof",
            candidate_proposals=[
                {"path": "calculator.py", "proposed_content": "def add(a: int, b: int) -> int:\n    return a + b\n"}
            ],
        )
        # Attempt bypass by modifying memory state
        cs.status = "approved"

        with self.assertRaises(CodingDenied) as ctx:
            self.rehearsal_service.rehearse(
                actor=self.actor,
                change_set_id=cs.change_set_id,
                target_workspace=self.ws_dir,
            )
        self.assertIn("approved", str(ctx.exception).lower())
        self.assertIn("authoritative", str(ctx.exception).lower())

    def test_02_rehearsal_rejects_automated_decider_principals(self) -> None:
        """Automated agents, workers, and models cannot authorize rehearsal."""
        cs = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=self.turn_id,
            request_id="req_cs_bot",
            candidate_proposals=[
                {"path": "calculator.py", "proposed_content": "def add(a: int, b: int) -> int:\n    return a + b\n"}
            ],
        )

        # Directly insert review record with automated reviewer into store
        plan = {
            "change_set_id": cs.change_set_id,
            "snapshot_digest": cs.snapshot_digest,
            "verdict": "approved",
            "feedback": "auto approval",
        }
        self.store.create_proposal_review(
            actor=self.actor,
            conversation_id=self.conv_id,
            proposal_id=cs.files[0].proposal_id,
            reviewer="worker:agent_bot",
            role="controller",
            request_id=f"rev_bot_{cs.change_set_id}",
            review_sha256=cs.snapshot_digest,
            plan=plan,
            state="approved",
        )

        with self.assertRaises(CodingDenied) as ctx:
            self.rehearsal_service.rehearse(
                actor=self.actor,
                change_set_id=cs.change_set_id,
                target_workspace=self.ws_dir,
            )
        self.assertIn("automated", str(ctx.exception).lower())

    def test_03_rehearsal_rejects_invalid_reviewer_role(self) -> None:
        """Reviewers with unauthorized roles cannot approve rehearsal."""
        cs = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=self.turn_id,
            request_id="req_cs_role",
            candidate_proposals=[
                {"path": "calculator.py", "proposed_content": "def add(a: int, b: int) -> int:\n    return a + b\n"}
            ],
        )

        with self.assertRaises(CodingDenied):
            self.cs_service.record_review_decision(
                actor=self.actor,
                change_set_id=cs.change_set_id,
                verdict="approved",
                snapshot_digest=cs.snapshot_digest,
                reviewer_role="unauthorized_role",
            )

    def test_04_rehearsal_blocked_if_superseded_by_subsequent_revision(self) -> None:
        """Superseded change set cannot be rehearsed even if previously approved."""
        cs1 = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=self.turn_id,
            request_id="req_cs_rev1",
            candidate_proposals=[
                {"path": "calculator.py", "proposed_content": "def add(a: int, b: int) -> int:\n    return a + b\n"}
            ],
        )

        self.cs_service.record_review_decision(
            actor=self.actor,
            change_set_id=cs1.change_set_id,
            verdict="revision_requested",
            snapshot_digest=cs1.snapshot_digest,
            feedback="Add float conversion",
        )

        # Turn 2
        turn2_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conv_id,
            content="Revise candidate",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id="req_turn_02",
            digest="b" * 64,
            context={"project_id": self.project_id},
        )
        self.store.start_model_turn(actor=self.actor, turn_id=turn2_id)
        self.store.complete_model_turn(actor=self.actor, turn_id=turn2_id, reply="Done")

        cs2 = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=turn2_id,
            request_id="req_cs_rev2",
            candidate_proposals=[
                {"path": "calculator.py", "proposed_content": "def add(a: float, b: float) -> float:\n    return float(a + b)\n"}
            ],
        )
        self.assertEqual(cs2.supersedes_change_set_id, cs1.change_set_id)

        # Attempt to rehearse superseded CS1 -> BLOCKED
        with self.assertRaises((CodingDenied, CodingConflict)):
            self.rehearsal_service.rehearse(
                actor=self.actor,
                change_set_id=cs1.change_set_id,
                target_workspace=self.ws_dir,
            )

    def test_05_rehearsal_blocked_if_source_baseline_drifts_after_approval(self) -> None:
        """Source baseline drift between approval and rehearsal blocks rehearsal (409 conflict)."""
        cs = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=self.turn_id,
            request_id="req_cs_drift",
            candidate_proposals=[
                {"path": "calculator.py", "proposed_content": "def add(a: int, b: int) -> int:\n    return a + b\n"}
            ],
        )

        self.cs_service.record_review_decision(
            actor=self.actor,
            change_set_id=cs.change_set_id,
            verdict="approved",
            snapshot_digest=cs.snapshot_digest,
            feedback="Approved",
        )

        # Mutate baseline file on disk
        (self.ws_dir / "calculator.py").write_text("# CONCURRENT MODIFICATION #\n", encoding="utf-8")

        with self.assertRaises(CodingConflict) as ctx:
            self.rehearsal_service.rehearse(
                actor=self.actor,
                change_set_id=cs.change_set_id,
                target_workspace=self.ws_dir,
            )
        self.assertIn("baseline", str(ctx.exception).lower())

    def test_06_rehearsal_succeeds_under_authoritative_approval(self) -> None:
        """Authoritative approved review record allows successful synthetic rehearsal."""
        cs = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=self.turn_id,
            request_id="req_cs_success",
            candidate_proposals=[
                {"path": "calculator.py", "proposed_content": "def add(a: int, b: int) -> int:\n    return a + b\n"}
            ],
        )

        decision = self.cs_service.record_review_decision(
            actor=self.actor,
            change_set_id=cs.change_set_id,
            verdict="approved",
            snapshot_digest=cs.snapshot_digest,
            feedback="Approved for rehearsal",
            reviewer_role="controller",
        )
        self.assertEqual(decision["verdict"], "approved")

        result = self.rehearsal_service.rehearse(
            actor=self.actor,
            change_set_id=cs.change_set_id,
            target_workspace=self.ws_dir,
        )
        self.assertEqual(result["state"], "delivered")
        self.assertTrue(result["verified"])
        applied = (self.ws_dir / "calculator.py").read_text(encoding="utf-8")
        self.assertIn("def add(a: int, b: int) -> int:", applied)


if __name__ == "__main__":
    unittest.main()
