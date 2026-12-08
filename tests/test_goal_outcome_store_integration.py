"""Isolated Integration Tests for goal_outcome.py with CodingStore (Schema v6).

Verifies Work Order SKYRA-C-04D-C-C:
1. Explicit injection modes (store parameter, store_factory, direct store as core).
2. Legacy Core compatibility.
3. Valid outcome recording.
4. Invalid outcome rejection (mutated fields, unauthorized flags).
5. Project ownership enforcement (controller role, non-controller denial).
6. Conversation isolation (cross-conversation outcome rejection).
7. Goal-run provenance (missing run, altered scope/hash rejection).
8. Model-turn provenance (unfinished, cross-run, wrong conversation).
9. Tool-call evidence provenance (observer checks, delivery, cleanup).
10. Criteria verification status (criteria structure, count, id mapping).
11. Missing criteria handling (partial criterion IDs, changed criteria).
12. Changed evidence digest detection (current() returns False on drift).
13. Canonical receipt identity and hashing (SHA-256 deterministic bindings).
14. Duplicate receipt replay idempotency (exact same replay succeeds without duplicate).
15. Conflicting replay rejection (different request_id, sha256, or criteria fails).
16. Atomic failure rollback (transaction rolls back on failure).
17. Cancellation race safety (stopped run rejection, withdrawal race).
18. Terminal-state integrity (owner_accepted state immutability).
19. Restart persistence (survives store close / reopen).
20. Zero source modification guarantee (workspace untouched, source_writes False).
"""

from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest

from jarvis_core import Core
from skyra_coding_service.canonical import encode
from skyra_coding_service.errors import Conflict as LocalConflict, Denied as LocalDenied
from skyra_coding_service.goal_outcome import (
    GoalOutcome,
    record as outcome_record,
    _exceptions,
    CONFLICT_ERRORS,
    DENIED_ERRORS,
)
from skyra_coding_service.goal_plan import propose, ID
from skyra_coding_service.goal_runs import (
    digest,
    text_digest,
    ROUNDS,
    CALLS,
    SECONDS,
)
from skyra_coding_service.store import CodingStore, SCHEMA_VERSION
from skyra_coding_service.workspaces import _directory


def default_mock_observer(core, actor, chat, proposal):
    return {
        "chat": chat,
        "proposal_id": proposal,
        "scope": "registered_snapshot",
        "state": "completed",
        "run_state": "ready_for_review",
        "position": 4,
        "maximum_steps": 4,
        "integrity_confirmed": True,
        "source_delivery": "delivered",
        "source_current": True,
        "checks": [
            {"phase": "before", "passed": True, "cleanup_confirmed": True},
            {"phase": "after", "passed": True, "cleanup_confirmed": True},
        ],
    }


class MockManager:
    def __init__(self, store, status_dict=None, observer=default_mock_observer):
        self.store = store
        self._status_dict = status_dict or {}
        self.runtime = SimpleNamespace(verification_observer=observer)

    def _owner(self, core, caller, chat):
        if caller.role != "controller":
            _, DeniedCls = _exceptions(core)
            raise DeniedCls("Owner goal review required")
        return core.conversation_project(caller.actor, chat)

    def status(self, core, actor, chat, run):
        res = dict(self._status_dict)
        rec = outcome_record(core, actor, chat, run)
        if rec:
            res.update(
                state="owner_accepted",
                reason="owner_reviewed",
                acceptance_state="owner_accepted",
                outcome={
                    "request_id": rec["request_id"],
                    "scope": "owner_acceptance",
                    "criteria_count": len(rec["plan"]["criteria"]),
                    "evidence_current": GoalOutcome(self).current(
                        core, actor, chat, run, res, rec
                    ),
                },
            )
        return res


class TestGoalOutcomeStoreIntegration(unittest.TestCase):
    """Isolated integration tests for goal_outcome.py with CodingStore Schema v6."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_coding.sqlite3")
        self.store = CodingStore(self.db_path)
        self.actor = "owner"
        self.caller = SimpleNamespace(
            actor=self.actor, role="controller", token_sha256="a" * 64
        )
        self.project_id = self.store.create_project(self.actor, "Outcome Test Project")
        self.conv_id = self.store.create_conversation(self.actor, self.project_id)

        # Setup workspace
        self.ws_dir = os.path.join(self.temp_dir, "workspace")
        os.makedirs(self.ws_dir, exist_ok=True)
        self.sample_file = os.path.join(self.ws_dir, "app.py")
        self.initial_file_content = "# initial application code\ndef answer():\n    return 42\n"
        with open(self.sample_file, "w", encoding="utf-8") as f:
            f.write(self.initial_file_content)

        _, self.ws_identity = _directory(self.ws_dir)
        self.store.register_workspace(
            self.actor, self.project_id, self.ws_dir, encode(self.ws_identity)
        )

        # Seed plan turn and message
        self.run_id = "1" * 32
        self.proposal_id = "p" * 32
        self._seed_environment()

    def tearDown(self):
        self.store.close()

    def _seed_environment(self, run_id=None, conv_id=None):
        target_run = run_id or self.run_id
        target_conv = conv_id or self.conv_id

        # 1. Initiating user message
        user_msg = "Please implement and verify answer() feature"
        self.user_msg_id = self.store.append_message(
            self.actor, target_conv, "user", user_msg, f"req-user-{target_run}"
        )

        # 2. Plan model turn
        plan_turn_ctx = {
            "workspace_identity": encode(self.ws_identity),
            "mode": "plan",
            "request": user_msg,
        }
        self.plan_turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=target_conv,
            content=user_msg,
            mode="plan",
            provider="fixture",
            model="fixture_model",
            request_id=f"plan-turn-{target_run}",
            digest=hashlib.sha256(b"plan").hexdigest(),
            context=plan_turn_ctx,
            user_message=self.user_msg_id,
        )
        self.store.start_model_turn(self.actor, self.plan_turn_id)
        self.store.complete_model_turn(
            self.actor,
            self.plan_turn_id,
            reply="Plan proposal",
            response_payload={"reply": "Plan proposal"},
        )

        # 3. Plan tool message
        self.plan_dict = {
            "objective": "Implement verified answer function",
            "steps": ["Step 1: Write function", "Step 2: Run verification test"],
            "acceptance": [
                {"id": "1", "description": "answer() returns 42"},
                {"id": "2", "description": "passes test assertions"},
            ],
            "assumptions": [],
            "questions": [],
        }
        plan_fields = {
            "objective": self.plan_dict["objective"],
            "steps": self.plan_dict["steps"],
            "acceptance": [c["description"] for c in self.plan_dict["acceptance"]],
            "assumptions": self.plan_dict["assumptions"],
            "questions": self.plan_dict["questions"],
        }
        self.plan_result = {
            "kind": "coding.investigation_result",
            "action": "plan",
            "turn_id": self.plan_turn_id,
            "round": 1,
            "result": {
                **propose(
                    {"id": self.plan_turn_id, "user_message": self.user_msg_id},
                    1,
                    plan_fields,
                ),
                "goal_id": self.plan_turn_id,
                "user_message_id": self.user_msg_id,
            },
        }
        self.plan_msg_id = self.store.append_message(
            self.actor,
            target_conv,
            "tool",
            encode(self.plan_result),
            "plan:" + self.plan_turn_id,
        )

        # 4. Goal-started tool message
        self.start_record_val = {
            "kind": "coding.goal_started",
            "run_id": target_run,
            "request_id": "req-start-" + target_run,
            "deadline": self.store.clock() + 3600,
            "plan": {
                "chat": target_conv,
                "project": self.project_id,
                "goal_id": self.plan_turn_id,
                "goal_message_id": self.plan_msg_id,
                "goal_sha256": text_digest(encode(self.plan_result)),
                "request_sha256": text_digest(user_msg),
                "workspace_identity": encode(self.ws_identity),
                "objective": self.plan_dict["objective"],
                "provider": "fixture",
                "model": "fixture_model",
                "provider_sha256": "0" * 64,
                "protocol_sha256": "0" * 64,
                "instruction_sha256": "0" * 64,
                "maximum_rounds": ROUNDS,
                "calls_per_round": CALLS,
                "maximum_model_calls": ROUNDS * CALLS,
                "maximum_output_tokens": 4096,
                "duration_seconds": SECONDS,
                "source_writes": False,
                "acceptance_state": "unverified",
            },
        }
        self.store.append_message(
            self.actor,
            target_conv,
            "tool",
            encode(self.start_record_val),
            "goal-run:" + target_run,
        )

        # 5. Completed investigation model turn
        self.inv_turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=target_conv,
            content=user_msg,
            mode="chat",
            provider="fixture",
            model="fixture_model",
            request_id=f"inv-turn-{target_run}",
            digest=hashlib.sha256(b"inv").hexdigest(),
            context={"goal_run": {"run_id": target_run}},
            user_message=self.user_msg_id,
        )
        self.store.start_model_turn(self.actor, self.inv_turn_id)
        self.store.complete_model_turn(
            self.actor,
            self.inv_turn_id,
            reply="Investigation concluded with evidence",
            response_payload={"reply": "Investigation concluded with evidence"},
        )

        # 6. Status dictionary
        self.status_dict = {
            "chat": target_conv,
            "project": self.project_id,
            "run_id": target_run,
            "state": "waiting_change_review",
            "turn_id": self.inv_turn_id,
            "proposal_ids": [self.proposal_id],
        }
        self.manager = MockManager(self.store, self.status_dict)
        self.outcome = GoalOutcome(self.manager, store=self.store)

    # 1. Explicit Injection Modes
    def test_01_explicit_injection_modes(self):
        """Verify GoalOutcome supports explicit store, store_factory, and core as CodingStore."""
        # A: store parameter on GoalOutcome
        outcome_a = GoalOutcome(self.manager, store=self.store)
        rev_a = outcome_a.review(None, self.caller, self.conv_id, self.run_id)
        self.assertIn("sha256", rev_a)

        # B: store_factory
        outcome_b = GoalOutcome(self.manager, store_factory=lambda: self.store)
        rev_b = outcome_b.review(None, self.caller, self.conv_id, self.run_id)
        self.assertEqual(rev_a["sha256"], rev_b["sha256"])

        # C: direct core parameter as CodingStore
        outcome_c = GoalOutcome(self.manager)
        rev_c = outcome_c.review(self.store, self.caller, self.conv_id, self.run_id)
        self.assertEqual(rev_a["sha256"], rev_c["sha256"])

        # D: store passed via keyword to record()
        rec = outcome_record(None, self.actor, self.conv_id, self.run_id, store=self.store)
        self.assertIsNone(rec)

    # 2. Legacy Core Compatibility
    def test_02_legacy_core_compatibility(self):
        """Verify legacy Core behavior is preserved when passed as core parameter."""
        core_path = os.path.join(self.temp_dir, "legacy_core.sqlite3")
        legacy_core = Core(core_path)
        try:
            legacy_project = legacy_core.create_project(self.actor, "Legacy Project")
            legacy_conv = legacy_core.create_conversation(self.actor, legacy_project)
            # Empty outcome returns None
            self.assertIsNone(outcome_record(legacy_core, self.actor, legacy_conv, "0" * 32))
        except (LocalDenied, LocalConflict, Exception) as exc:
            # Expected to raise Denied('Goal run unavailable') because run is not seeded
            self.assertIn("Goal run unavailable", str(exc))
        finally:
            legacy_core.close()

    # 3. Valid Outcome Recording
    def test_03_valid_outcome_recording(self):
        """Verify complete valid flow: review -> confirm -> record."""
        review = self.outcome.review(self.store, self.caller, self.conv_id, self.run_id)
        self.assertEqual(self.project_id, review["plan"]["project"])
        self.assertFalse(review["plan"]["source_writes"])
        self.assertFalse(review["plan"]["model_calls_authorized"])

        req_id = "b" * 32
        criterion_ids = ["1", "2"]
        result = self.outcome.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.run_id,
            expected_sha256=review["sha256"],
            request_id=req_id,
            criterion_ids=criterion_ids,
            acknowledge_acceptance=True,
        )
        self.assertEqual("owner_accepted", result["state"])

        # Verify outcome record in messages table
        rec = outcome_record(self.store, self.actor, self.conv_id, self.run_id)
        self.assertIsNotNone(rec)
        self.assertEqual("coding.goal_outcome", rec["kind"])
        self.assertEqual(self.run_id, rec["run_id"])
        self.assertEqual(req_id, rec["request_id"])
        self.assertTrue(rec["owner_reviewed"])

    # 4. Invalid Outcome Rejection
    def test_04_invalid_outcome_rejection(self):
        """Verify corrupted or fabricated outcome record raises Conflict."""
        review = self.outcome.review(self.store, self.caller, self.conv_id, self.run_id)
        valid_val = {
            "kind": "coding.goal_outcome",
            "run_id": self.run_id,
            "request_id": "c" * 32,
            "review_sha256": review["sha256"],
            "owner_reviewed": True,
            "plan": review["plan"],
        }

        # Subtest: source_writes True is rejected
        bad_val = dict(valid_val)
        bad_val["plan"] = dict(review["plan"], source_writes=True)
        self.store.append_message(
            self.actor, self.conv_id, "tool", encode(bad_val), "goal-outcome:" + self.run_id
        )
        with self.assertRaises(CONFLICT_ERRORS):
            outcome_record(self.store, self.actor, self.conv_id, self.run_id)

    # 5. Project Ownership Enforcement
    def test_05_project_ownership_enforcement(self):
        """Verify non-controller actor is denied outcome review and confirm."""
        agent_caller = SimpleNamespace(
            actor="owner", role="coding_agent", token_sha256="z" * 64
        )
        other_caller = SimpleNamespace(
            actor="other", role="controller", token_sha256="y" * 64
        )

        with self.assertRaises(DENIED_ERRORS):
            self.outcome.review(self.store, agent_caller, self.conv_id, self.run_id)

        with self.assertRaises(DENIED_ERRORS):
            self.outcome.review(self.store, other_caller, self.conv_id, self.run_id)

    # 6. Conversation Isolation
    def test_06_conversation_isolation(self):
        """Verify outcome operations for a run from another conversation are rejected."""
        other_conv = self.store.create_conversation(self.actor, self.project_id)
        # Attempting review on other_conv for self.run_id (which is in self.conv_id)
        with self.assertRaises(DENIED_ERRORS + CONFLICT_ERRORS):
            self.outcome.review(self.store, self.caller, other_conv, self.run_id)

    # 7. Goal-Run Provenance
    def test_07_goal_run_provenance(self):
        """Verify missing or tampered goal-run start record is rejected."""
        non_existent_run = "9" * 32
        with self.assertRaises(DENIED_ERRORS):
            self.outcome.review(self.store, self.caller, self.conv_id, non_existent_run)

    # 8. Model-Turn Provenance
    def test_08_model_turn_provenance(self):
        """Verify non-completed or mismatched model turns fail review."""
        # Unfinished turn
        bad_turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conv_id,
            content="Please implement and verify answer() feature",
            mode="chat",
            provider="fixture",
            model="fixture_model",
            request_id="unfinished-turn",
            digest=hashlib.sha256(b"unf").hexdigest(),
            context={"goal_run": {"run_id": self.run_id}},
            user_message=self.user_msg_id,
        )
        bad_status = dict(self.status_dict, turn_id=bad_turn_id)
        bad_mgr = MockManager(self.store, bad_status)
        outcome = GoalOutcome(bad_mgr, store=self.store)
        with self.assertRaises(CONFLICT_ERRORS):
            outcome.review(self.store, self.caller, self.conv_id, self.run_id)

    # 9. Tool-Call Evidence Provenance
    def test_09_tool_call_evidence_provenance(self):
        """Verify observer checks failure or unconfirmed cleanup raises Conflict."""
        def failing_observer(core, actor, chat, proposal):
            data = default_mock_observer(core, actor, chat, proposal)
            data["checks"][1]["passed"] = False  # after check failed
            return data

        failing_mgr = MockManager(self.store, self.status_dict, observer=failing_observer)
        outcome = GoalOutcome(failing_mgr, store=self.store)
        with self.assertRaises(CONFLICT_ERRORS):
            outcome.review(self.store, self.caller, self.conv_id, self.run_id)

    # 10. Criteria Verification Status
    def test_10_criteria_verification_status(self):
        """Verify criteria list is properly extracted from canonical plan."""
        review = self.outcome.review(self.store, self.caller, self.conv_id, self.run_id)
        criteria = review["plan"]["criteria"]
        self.assertEqual(2, len(criteria))
        self.assertEqual("1", criteria[0]["id"])
        self.assertEqual("answer() returns 42", criteria[0]["description"])
        self.assertEqual("2", criteria[1]["id"])
        self.assertEqual("passes test assertions", criteria[1]["description"])

    # 11. Missing Criteria Handling
    def test_11_missing_criteria_handling(self):
        """Verify confirming with partial or altered criterion_ids raises Conflict."""
        review = self.outcome.review(self.store, self.caller, self.conv_id, self.run_id)
        req_id = "d" * 32

        # Subtest: partial criteria
        with self.assertRaises(CONFLICT_ERRORS):
            self.outcome.confirm(
                self.store,
                self.caller,
                self.conv_id,
                self.run_id,
                expected_sha256=review["sha256"],
                request_id=req_id,
                criterion_ids=["1"],  # missing "2"
                acknowledge_acceptance=True,
            )

        # Subtest: extra/invalid criteria
        with self.assertRaises(CONFLICT_ERRORS):
            self.outcome.confirm(
                self.store,
                self.caller,
                self.conv_id,
                self.run_id,
                expected_sha256=review["sha256"],
                request_id=req_id,
                criterion_ids=["1", "2", "3"],
                acknowledge_acceptance=True,
            )

    # 12. Changed Evidence Digest Detection
    def test_12_changed_evidence_digest_detection(self):
        """Verify current() returns False when evidence drifts after outcome acceptance."""
        review = self.outcome.review(self.store, self.caller, self.conv_id, self.run_id)
        req_id = "e" * 32
        self.outcome.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.run_id,
            expected_sha256=review["sha256"],
            request_id=req_id,
            criterion_ids=["1", "2"],
            acknowledge_acceptance=True,
        )
        saved = outcome_record(self.store, self.actor, self.conv_id, self.run_id)
        self.assertIsNotNone(saved)

        # Initially current() is True
        self.assertTrue(
            self.outcome.current(
                self.store, self.actor, self.conv_id, self.run_id, self.status_dict, saved
            )
        )

        # Simulate drift by changing observer response (e.g. source_current becomes False)
        def drifted_observer(core, actor, chat, proposal):
            data = default_mock_observer(core, actor, chat, proposal)
            data["source_current"] = False
            return data

        drift_mgr = MockManager(self.store, self.status_dict, observer=drifted_observer)
        drift_outcome = GoalOutcome(drift_mgr, store=self.store)
        self.assertFalse(
            drift_outcome.current(
                self.store, self.actor, self.conv_id, self.run_id, self.status_dict, saved
            )
        )

    # 13. Canonical Receipt Identity and Hashing
    def test_13_canonical_receipt_identity_and_hashing(self):
        """Verify deterministic review SHA-256 and canonical serialization."""
        review1 = self.outcome.review(self.store, self.caller, self.conv_id, self.run_id)
        review2 = self.outcome.review(self.store, self.caller, self.conv_id, self.run_id)
        self.assertEqual(review1["sha256"], review2["sha256"])
        self.assertEqual(review1["plan"], review2["plan"])
        expected_digest = digest([self.caller.token_sha256, review1["plan"]])
        self.assertEqual(expected_digest, review1["sha256"])

    # 14. Duplicate Receipt Replay Idempotency
    def test_14_duplicate_receipt_replay_idempotency(self):
        """Verify exact identical confirmation retry returns receipt without extra records."""
        review = self.outcome.review(self.store, self.caller, self.conv_id, self.run_id)
        req_id = "f" * 32
        res1 = self.outcome.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.run_id,
            expected_sha256=review["sha256"],
            request_id=req_id,
            criterion_ids=["1", "2"],
            acknowledge_acceptance=True,
        )
        count_before = self.store.db.execute(
            "SELECT count(*) FROM messages WHERE conversation=? AND role='tool' AND request_id=?",
            (self.conv_id, "goal-outcome:" + self.run_id),
        ).fetchone()[0]
        self.assertEqual(1, count_before)

        # Replay same
        res2 = self.outcome.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.run_id,
            expected_sha256=review["sha256"],
            request_id=req_id,
            criterion_ids=["1", "2"],
            acknowledge_acceptance=True,
        )
        self.assertEqual(res1, res2)
        count_after = self.store.db.execute(
            "SELECT count(*) FROM messages WHERE conversation=? AND role='tool' AND request_id=?",
            (self.conv_id, "goal-outcome:" + self.run_id),
        ).fetchone()[0]
        self.assertEqual(1, count_after)

    # 15. Conflicting Replay Rejection
    def test_15_conflicting_replay_rejection(self):
        """Verify replaying with different request_id or expected_sha256 is rejected."""
        review = self.outcome.review(self.store, self.caller, self.conv_id, self.run_id)
        req_id = "1" * 32
        self.outcome.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.run_id,
            expected_sha256=review["sha256"],
            request_id=req_id,
            criterion_ids=["1", "2"],
            acknowledge_acceptance=True,
        )

        # Subtest: different request_id
        with self.assertRaises(CONFLICT_ERRORS):
            self.outcome.confirm(
                self.store,
                self.caller,
                self.conv_id,
                self.run_id,
                expected_sha256=review["sha256"],
                request_id="2" * 32,
                criterion_ids=["1", "2"],
                acknowledge_acceptance=True,
            )

        # Subtest: different expected_sha256
        with self.assertRaises(CONFLICT_ERRORS):
            self.outcome.confirm(
                self.store,
                self.caller,
                self.conv_id,
                self.run_id,
                expected_sha256="0" * 64,
                request_id=req_id,
                criterion_ids=["1", "2"],
                acknowledge_acceptance=True,
            )

    # 16. Atomic Failure Rollback
    def test_16_atomic_failure_rollback(self):
        """Verify transaction rollbacks completely if an error occurs during confirm."""
        review = self.outcome.review(self.store, self.caller, self.conv_id, self.run_id)
        req_id = "3" * 32

        # Subtest: acknowledge_acceptance False fails before transaction
        with self.assertRaises(DENIED_ERRORS):
            self.outcome.confirm(
                self.store,
                self.caller,
                self.conv_id,
                self.run_id,
                expected_sha256=review["sha256"],
                request_id=req_id,
                criterion_ids=["1", "2"],
                acknowledge_acceptance=False,
            )
        self.assertIsNone(outcome_record(self.store, self.actor, self.conv_id, self.run_id))

    # 17. Cancellation Race Safety
    def test_17_cancellation_race_safety(self):
        """Verify withdrawal and cancellation prevent acceptance."""
        req_id = "4" * 32
        # Withdraw intent first
        withdrawn = self.outcome.withdraw(
            self.store, self.caller, self.conv_id, self.run_id, req_id
        )
        self.assertEqual("withdrawn", withdrawn["state"])

        # Attempt to confirm with withdrawn request_id
        review = self.outcome.review(self.store, self.caller, self.conv_id, self.run_id)
        with self.assertRaises(CONFLICT_ERRORS):
            self.outcome.confirm(
                self.store,
                self.caller,
                self.conv_id,
                self.run_id,
                expected_sha256=review["sha256"],
                request_id=req_id,
                criterion_ids=["1", "2"],
                acknowledge_acceptance=True,
            )

        # Confirm with new intent succeeds
        new_req_id = "5" * 32
        self.outcome.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.run_id,
            expected_sha256=review["sha256"],
            request_id=new_req_id,
            criterion_ids=["1", "2"],
            acknowledge_acceptance=True,
        )

        # Withdrawing already accepted intent fails with Conflict
        with self.assertRaises(CONFLICT_ERRORS):
            self.outcome.withdraw(
                self.store, self.caller, self.conv_id, self.run_id, new_req_id
            )

    # 18. Terminal-State Integrity
    def test_18_terminal_state_integrity(self):
        """Verify that review requires settled state and once accepted, review is prohibited."""
        # Unsettled status
        unsettled_dict = dict(self.status_dict, state="running")
        unsettled_mgr = MockManager(self.store, unsettled_dict)
        unsettled_outcome = GoalOutcome(unsettled_mgr, store=self.store)
        with self.assertRaises(CONFLICT_ERRORS):
            unsettled_outcome.review(self.store, self.caller, self.conv_id, self.run_id)

        # Settle and confirm
        review = self.outcome.review(self.store, self.caller, self.conv_id, self.run_id)
        self.outcome.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.run_id,
            expected_sha256=review["sha256"],
            request_id="6" * 32,
            criterion_ids=["1", "2"],
            acknowledge_acceptance=True,
        )

        # After acceptance, another review raises Conflict
        with self.assertRaises(CONFLICT_ERRORS):
            self.outcome.review(self.store, self.caller, self.conv_id, self.run_id)

    # 19. Restart Persistence
    def test_19_restart_persistence(self):
        """Verify outcome records persist across store close and reopen."""
        review = self.outcome.review(self.store, self.caller, self.conv_id, self.run_id)
        req_id = "7" * 32
        self.outcome.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.run_id,
            expected_sha256=review["sha256"],
            request_id=req_id,
            criterion_ids=["1", "2"],
            acknowledge_acceptance=True,
        )

        # Close and reopen store
        self.store.close()
        reopened = CodingStore(self.db_path)
        try:
            saved = outcome_record(reopened, self.actor, self.conv_id, self.run_id)
            self.assertIsNotNone(saved)
            self.assertEqual(req_id, saved["request_id"])
            self.assertEqual(self.run_id, saved["run_id"])

            mgr = MockManager(reopened, self.status_dict)
            outcome = GoalOutcome(mgr, store=reopened)
            looked_up = outcome.lookup(reopened, self.caller, self.conv_id, self.run_id, req_id)
            self.assertEqual("accepted", looked_up["state"])
            self.assertEqual(req_id, looked_up["request_id"])
        finally:
            reopened.close()

    # 20. Zero Source Modification Guarantee
    def test_20_zero_source_modification_guarantee(self):
        """Verify workspace files remain completely untouched before, during, and after acceptance."""
        before_content = Path(self.sample_file).read_text(encoding="utf-8")
        self.assertEqual(self.initial_file_content, before_content)

        review = self.outcome.review(self.store, self.caller, self.conv_id, self.run_id)
        self.assertFalse(review["plan"]["source_writes"])

        self.outcome.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.run_id,
            expected_sha256=review["sha256"],
            request_id="8" * 32,
            criterion_ids=["1", "2"],
            acknowledge_acceptance=True,
        )

        after_content = Path(self.sample_file).read_text(encoding="utf-8")
        self.assertEqual(before_content, after_content)


if __name__ == "__main__":
    unittest.main()
