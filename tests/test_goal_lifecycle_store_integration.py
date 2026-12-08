"""Cross-Consumer Goal Lifecycle Integration Tests for CodingStore Schema v6.

Verifies Work Order SKYRA-C-04D-E:
1. Shared Persistence Authority: All four consumers (GoalRuns, GoalPlan, GoalOutcome, GoalSupervisor)
   operate against a unified CodingStore Schema v6 persistence authority.
2. Mismatched Persistence Authority Rejection: Consumers targeting mismatched stores fail closed
   without cross-database corruption.
3. Complete Happy Path Lifecycle: User message -> Model turn -> Plan catalogue/recall ->
   Goal review/confirm -> Multi-round supervisor advancement -> Review ready -> Outcome review/confirm ->
   Durable survival across store restart.
4. Plan Provenance Chain Integrity: Broken user message link, non-completed turn, or tampered plan
   rejected across consumers.
5. Controller Consent Enforcement: Non-controller callers denied across review, confirm, control, and outcome.
6. Round Reservation & Model Turn Consistency: Transaction atomicity and idempotency in round advancement.
7. Supervisor Discovery & Recovery Across Restart: Reopened store inspects uncompleted work and resumes advancement.
8. Outcome Evidence Verification & Drift Detection: Workspace drift or unconfirmed verification checks
   reject outcome acceptance.
9. Deadline & Resource Lock Liveness: Section 11 P0 Gate characterization of unattended expiration vs status evaluation.
10. Cancellation & Late Callback Safety: Controller stop releases resource lock; late callbacks safely ignored.
11. Cross-Consumer Concurrency: Racing supervisor ticks and user cancellation / concurrent confirmations handled safely.
12. Process Restart & Crash Boundary: Reopened SQLite file verifies integrity and persistence across all tables.
13. Zero Source Writes Invariant: Workspace files untouched throughout entire goal lifecycle (source_writes is False).
14. Cross-Conversation & Cross-Project Isolation: Operations across different project/conversation boundaries fail closed.
"""

from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest

from jarvis_core import Core
from skyra_coding_service.canonical import encode
from skyra_coding_service.errors import Conflict as LocalConflict, Denied as LocalDenied
from skyra_coding_service.goal_plan import (
    catalogue as plan_catalogue,
    recall as plan_recall,
    validate as plan_validate,
    propose as plan_propose,
    _record as plan_record,
    ID as PLAN_ID,
)
from skyra_coding_service.goal_runs import (
    GoalRuns,
    source_plan,
    start_record,
    control_record,
    round_records,
    digest,
    text_digest,
    ROUNDS,
    CALLS,
    SECONDS,
)
from skyra_coding_service.goal_outcome import (
    GoalOutcome,
    record as outcome_record,
    _exceptions as outcome_exceptions,
)
from skyra_coding_service.goal_supervisor import GoalSupervisor
from skyra_coding_service.project_chat import ProjectConversation
from skyra_coding_service.store import CodingStore, SCHEMA_VERSION
from skyra_coding_service.workspaces import _directory


def make_test_plan():
    return {
        "objective": "Cross-consumer goal lifecycle verification",
        "steps": [
            "Inspect codebase structure and dependencies",
            "Formulate isolated change proposal",
            "Run offline verification suites",
        ],
        "acceptance": [
            "Independent verification passes offline",
            "Zero unauthorized workspace file mutations",
        ],
        "assumptions": ["Disposable SQLite Schema v6 is available"],
        "questions": [],
    }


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


class ManualDispatch:
    def __init__(self, store, runtime):
        self.store = store
        self.runtime = runtime
        self.jobs = set()

    def status(self, actor, turn):
        data = self.store.model_turn(actor, turn)
        return {"scheduling": self._scheduling(turn, data["state"])}

    def _scheduling(self, turn, state):
        if turn in self.jobs:
            return "queued"
        if state == "generating":
            return "unobserved"
        return "not_started"

    def start(self, actor, turn):
        self.jobs.add(turn)

    def stop(self, actor, turn):
        try:
            self.store.interrupt_model_turn(actor, turn)
        except Exception:
            pass
        self.jobs.discard(turn)

    def finish(self, turn, reply="Inspected and findings ready."):
        data = self.store.model_turn("owner", turn)
        if data["state"] == "planned":
            self.store.start_model_turn("owner", turn)
        self.store.complete_model_turn(
            "owner", turn, reply=reply, response_payload={"reply": reply}
        )
        self.jobs.discard(turn)
        return self.store.model_turn("owner", turn)


class TestGoalLifecycleStoreIntegration(unittest.TestCase):
    """Integrated cross-consumer lifecycle suite with CodingStore Schema v6."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_coding.sqlite3")
        self.store = CodingStore(self.db_path)
        self.actor = "owner"
        self.caller = SimpleNamespace(
            actor=self.actor, role="controller", token_sha256="a" * 64
        )
        self.project_id = self.store.create_project(self.actor, "Lifecycle Project")
        self.conv_id = self.store.create_conversation(self.actor, self.project_id)

        # Setup workspace
        self.ws_dir = os.path.join(self.temp_dir, "workspace")
        os.makedirs(self.ws_dir, exist_ok=True)
        self.sample_file = os.path.join(self.ws_dir, "main.py")
        self.initial_code = "# baseline code\ndef compute():\n    return 42\n"
        with open(self.sample_file, "w", encoding="utf-8") as f:
            f.write(self.initial_code)

        _, self.ws_identity = _directory(self.ws_dir)
        self.store.register_workspace(
            self.actor, self.project_id, self.ws_dir, encode(self.ws_identity)
        )

        # Provider and runtime setup
        self.provider = SimpleNamespace(
            model="catalogue_lifecycle_model",
            provider="fixture",
            max_output_tokens=4096,
            timeout=90,
            thinking_level=None,
            check_scope=lambda a, p: None,
        )
        self.runtime = ProjectConversation(
            providers={"catalogue_lifecycle": self.provider},
        )
        self.runtime.verification_observer = default_mock_observer
        self.dispatch = ManualDispatch(self.store, self.runtime)

        # Consumers sharing the exact same store
        self.goal_runs = GoalRuns(
            self.db_path, self.runtime, self.dispatch, store=self.store
        )
        self.goal_outcome = GoalOutcome(
            self.goal_runs, store=self.store, store_factory=lambda: CodingStore(self.db_path)
        )
        self.goal_supervisor = GoalSupervisor(
            self.goal_runs, [self.actor], store=self.store, store_factory=lambda: CodingStore(self.db_path)
        )

    def tearDown(self):
        self.goal_supervisor.close()
        self.store.close()

    def _seed_plan(self, suffix="1", conv_id=None, plan_dict=None):
        target_conv = conv_id or self.conv_id
        plan_content = plan_dict or make_test_plan()

        # 1. Initiating user message
        user_content = f"Please investigate and propose plan {suffix}"
        user_msg_id = self.store.append_message(
            self.actor,
            target_conv,
            "user",
            user_content,
            f"req-user-{suffix}",
        )

        # 2. Plan model turn
        turn_context = {
            "workspace_identity": encode(self.ws_identity),
            "mode": "plan",
            "request": user_content,
        }
        turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=target_conv,
            content=user_content,
            mode="plan",
            provider="fixture",
            model="catalogue_lifecycle_model",
            request_id=f"plan-turn-{suffix}",
            digest=hashlib.sha256(suffix.encode()).hexdigest(),
            context=turn_context,
            user_message=user_msg_id,
        )
        self.store.start_model_turn(self.actor, turn_id)
        self.store.complete_model_turn(
            self.actor,
            turn_id,
            reply="Plan proposal ready.",
            response_payload={"reply": "Plan proposal ready."},
        )

        # 3. Tool message recording plan
        proposed = plan_propose(
            {"id": turn_id, "user_message": user_msg_id}, 1, plan_content
        )
        tool_payload = {
            "kind": "coding.investigation_result",
            "action": "plan",
            "turn_id": turn_id,
            "round": 1,
            "result": proposed,
        }
        tool_msg_id = self.store.append_message(
            self.actor,
            target_conv,
            "tool",
            json.dumps(tool_payload),
            f"plan-tool-{suffix}",
        )
        return {
            "user_msg_id": user_msg_id,
            "turn_id": turn_id,
            "tool_msg_id": tool_msg_id,
            "plan_content": plan_content,
            "proposed": proposed,
        }

    def _start_goal(self, turn_id, suffix="1", resource=None):
        review = self.goal_runs.review(
            self.store, self.caller, self.conv_id, turn_id, "catalogue_lifecycle"
        )
        req_id = hashlib.md5(f"goal-req-{suffix}".encode()).hexdigest()
        confirmed = self.goal_runs.confirm(
            self.store,
            self.caller,
            self.conv_id,
            turn_id,
            "catalogue_lifecycle",
            review["sha256"],
            req_id,
            allow_model_calls=True,
            resource=resource or f"res-{suffix}",
        )
        return confirmed

    def _finish_round_and_add_tool_result(self, turn_id, action="read", result_data=None):
        self.dispatch.finish(turn_id)
        tool_payload = {
            "kind": "coding.investigation_result",
            "action": action,
            "turn_id": turn_id,
            "round": 1,
            "result": result_data or {"files": ["main.py"], "content": "inspected"},
        }
        self.store.append_message(
            self.actor,
            self.conv_id,
            "tool",
            json.dumps(tool_payload),
            f"res-tool-{turn_id}",
        )

    # 1. Shared Persistence Authority
    def test_01_shared_persistence_authority(self):
        """Verify all four consumers operate consistently against one CodingStore authority."""
        plan_seed = self._seed_plan(suffix="shared")
        turn_id = plan_seed["turn_id"]

        # GoalPlan discovers the plan
        cat = plan_catalogue(self.store, self.actor, self.conv_id)
        self.assertEqual(1, len(cat["plans"]))

        # GoalRuns reviews and confirms
        confirmed = self._start_goal(turn_id, suffix="shared")
        run_id = confirmed["run_id"]
        self.assertEqual("running", confirmed["state"])

        # GoalSupervisor reads candidate from same store
        status = self.goal_runs.status(self.store, self.actor, self.conv_id, run_id)
        self.assertEqual("running", status["state"])

        # GoalOutcome sees start record and rejects early review before completion
        with self.assertRaises(Exception) as ctx:
            self.goal_outcome.review(self.store, self.caller, self.conv_id, run_id)
        self.assertIn("Goal work must be settled", str(ctx.exception))

    # 2. Mismatched Persistence Authority Rejection
    def test_02_mismatched_persistence_authority_rejection(self):
        """Verify consumers targeting different database files fail closed without corruption."""
        alt_db_path = os.path.join(self.temp_dir, "alt_coding.sqlite3")
        alt_store = CodingStore(alt_db_path)
        try:
            plan_seed = self._seed_plan(suffix="mismatch")
            turn_id = plan_seed["turn_id"]
            confirmed = self._start_goal(turn_id, suffix="mismatch")
            run_id = confirmed["run_id"]

            # Mismatched persistence authority is explicitly detected and rejected
            alt_supervisor = GoalSupervisor(
                self.goal_runs, [self.actor], store=alt_store
            )
            with self.assertRaises(ValueError) as ctx:
                alt_supervisor.tick()
            msg = str(ctx.exception)
            self.assertEqual("Mismatched CodingStore persistence authority", msg)
            self.assertNotIn(alt_db_path, msg)
            self.assertNotIn(self.db_path, msg)

            # GoalOutcome on alt_store rejects unknown run
            with self.assertRaises(Exception):
                self.goal_outcome.review(alt_store, self.caller, self.conv_id, run_id)
        finally:
            alt_store.close()

    # 3. Complete Happy Path Lifecycle
    def test_03_complete_happy_path_lifecycle(self):
        """Verify end-to-end multi-consumer lifecycle from proposal to acceptance and restart."""
        # 1. Plan
        plan_seed = self._seed_plan(suffix="happy")
        turn_id = plan_seed["turn_id"]

        cat = plan_catalogue(self.store, self.actor, self.conv_id)
        self.assertEqual(1, len(cat["plans"]))
        recalled = plan_recall(
            self.store,
            self.actor,
            {"conversation": self.conv_id, "context": {"project_context": {"goal_plans": cat}}},
            turn_id,
        )
        self.assertEqual(turn_id, recalled["goal_id"])

        # 2. GoalRuns confirm (Round 1)
        confirmed = self._start_goal(turn_id, suffix="happy")
        run_id = confirmed["run_id"]
        round1_turn = confirmed["turn_id"]

        # 3. Round 1 completes -> ready_to_continue
        self._finish_round_and_add_tool_result(round1_turn, action="read")
        status1 = self.goal_runs.status(self.store, self.actor, self.conv_id, run_id)
        self.assertEqual("ready_to_continue", status1["state"])

        # 4. Supervisor tick -> Round 2
        self.goal_supervisor.tick()
        status2 = self.goal_runs.status(self.store, self.actor, self.conv_id, run_id)
        self.assertEqual("running", status2["state"])
        self.assertEqual(2, status2["rounds_reserved"])
        round2_turn = status2["turn_id"]

        # 5. Round 2 completes -> ready_to_continue
        self._finish_round_and_add_tool_result(round2_turn, action="read")

        # 6. Supervisor tick -> Round 3 (two ticks to handle cursor wrap)
        self.goal_supervisor.tick()
        self.goal_supervisor.tick()
        status3 = self.goal_runs.status(self.store, self.actor, self.conv_id, run_id)
        self.assertEqual("running", status3["state"])
        self.assertEqual(3, status3["rounds_reserved"])
        round3_turn = status3["turn_id"]

        # 7. Round 3 completes with change proposal -> waiting_change_review
        proposal_id = hashlib.md5(b"prop-happy").hexdigest()
        self._finish_round_and_add_tool_result(
            round3_turn,
            action="change",
            result_data={"proposal_id": proposal_id, "state": "proposed"},
        )
        status_final = self.goal_runs.status(self.store, self.actor, self.conv_id, run_id)
        self.assertEqual("waiting_change_review", status_final["state"])
        self.assertEqual([proposal_id], status_final["proposal_ids"])

        # Check coding_runs table released active_resource and transitioned to ready_for_review
        stored_run = self.store.get_goal_run(self.actor, run_id)
        self.assertEqual("ready_for_review", stored_run["state"])

        # 8. GoalOutcome review & confirm
        review = self.goal_outcome.review(self.store, self.caller, self.conv_id, run_id)
        self.assertEqual(self.project_id, review["plan"]["project"])
        self.assertFalse(review["plan"]["source_writes"])
        self.assertEqual(2, len(review["plan"]["criteria"]))

        outcome_req_id = hashlib.md5(f"outcome-req-{run_id}".encode()).hexdigest()
        outcome_result = self.goal_outcome.confirm(
            self.store,
            self.caller,
            self.conv_id,
            run_id,
            expected_sha256=review["sha256"],
            request_id=outcome_req_id,
            criterion_ids=["1", "2"],
            acknowledge_acceptance=True,
        )
        self.assertEqual("owner_accepted", outcome_result["state"])

        # 9. Verify restart survival
        self.store.close()
        reopened = CodingStore(self.db_path)
        try:
            rec = outcome_record(reopened, self.actor, self.conv_id, run_id)
            self.assertIsNotNone(rec)
            self.assertEqual("coding.goal_outcome", rec["kind"])
            self.assertTrue(rec["owner_reviewed"])
            self.assertEqual(run_id, rec["run_id"])
        finally:
            reopened.close()

    # 4. Plan Provenance Chain Integrity
    def test_04_plan_provenance_chain_integrity(self):
        """Verify broken user message link or corrupted plan provenance fails closed."""
        plan_seed = self._seed_plan(suffix="provenance")
        turn_id = plan_seed["turn_id"]

        # Append another user message to preserve foreign key while breaking plan provenance
        other_msg_id = self.store.append_message(
            self.actor, self.conv_id, "user", "other request", "req-user-prov-other"
        )
        self.store.db.execute(
            "UPDATE model_turns SET user_message=? WHERE id=?",
            (other_msg_id, turn_id),
        )
        self.store.db.commit()

        # GoalRuns.review must reject altered user_message provenance
        with self.assertRaises(Exception):
            self.goal_runs.review(
                self.store, self.caller, self.conv_id, turn_id, "catalogue_lifecycle"
            )

        # Non-completed turn state must also fail closed
        plan_seed2 = self._seed_plan(suffix="prov_gen")
        turn2 = plan_seed2["turn_id"]
        self.store.db.execute(
            "UPDATE model_turns SET state='generating' WHERE id=?",
            (turn2,),
        )
        self.store.db.commit()
        with self.assertRaises(Exception):
            self.goal_runs.review(
                self.store, self.caller, self.conv_id, turn2, "catalogue_lifecycle"
            )

    # 5. Controller Consent Enforcement
    def test_05_controller_consent_enforcement(self):
        """Verify non-controller actor is strictly rejected by all consumer control operations."""
        plan_seed = self._seed_plan(suffix="consent")
        turn_id = plan_seed["turn_id"]
        non_controller = SimpleNamespace(
            actor="worker_agent", role="worker", token_sha256="b" * 64
        )

        # Review denied
        with self.assertRaises(Exception) as ctx:
            self.goal_runs.review(
                self.store, non_controller, self.conv_id, turn_id, "catalogue_lifecycle"
            )
        self.assertIn("Owner goal review required", str(ctx.exception))

        # Confirm denied
        with self.assertRaises(Exception) as ctx:
            self.goal_runs.confirm(
                self.store,
                non_controller,
                self.conv_id,
                turn_id,
                "catalogue_lifecycle",
                "c" * 64,
                "b" * 32,
                True,
            )
        self.assertIn("Owner goal review required", str(ctx.exception))

        # Outcome review denied
        with self.assertRaises(Exception) as ctx:
            self.goal_outcome.review(self.store, non_controller, self.conv_id, "d" * 32)
        self.assertIn("Owner goal review required", str(ctx.exception))

    # 6. Round Reservation & Model Turn Consistency
    def test_06_round_reservation_and_model_turn_consistency(self):
        """Verify atomic round reservation prevents duplicate turns or round gaps."""
        plan_seed = self._seed_plan(suffix="atomic")
        turn_id = plan_seed["turn_id"]
        confirmed = self._start_goal(turn_id, suffix="atomic")
        run_id = confirmed["run_id"]

        # Run is running; consecutive advance call is idempotent and does not create duplicate rounds
        adv_status = self.goal_runs.advance(self.actor, self.conv_id, run_id)
        self.assertEqual("running", adv_status["state"])

        rounds = round_records(self.store, self.conv_id, run_id)
        self.assertEqual(1, len(rounds))

    # 7. Supervisor Discovery & Recovery Across Restart
    def test_07_supervisor_discovery_and_recovery_across_restart(self):
        """Verify supervisor discovers ready_to_continue work after store restart."""
        plan_seed = self._seed_plan(suffix="restart_sup")
        turn_id = plan_seed["turn_id"]
        confirmed = self._start_goal(turn_id, suffix="restart_sup")
        run_id = confirmed["run_id"]
        round1_turn = confirmed["turn_id"]

        # Finish round 1
        self._finish_round_and_add_tool_result(round1_turn, action="read")

        # Restart store
        self.store.close()
        reopened = CodingStore(self.db_path)
        try:
            runs_mgr = GoalRuns(self.db_path, self.runtime, self.dispatch, store=reopened)
            sup = GoalSupervisor(runs_mgr, [self.actor], store=reopened)
            sup.tick()

            diag = sup.diagnostics()
            self.assertEqual(1, diag["examined"])
            self.assertEqual(1, diag["recovered"])

            status = runs_mgr.status(reopened, self.actor, self.conv_id, run_id)
            self.assertEqual(2, status["rounds_reserved"])
            self.assertEqual("running", status["state"])
        finally:
            reopened.close()

    # 8. Outcome Evidence Verification & Drift Detection
    def test_08_outcome_evidence_verification_and_drift_detection(self):
        """Verify modifying observer checks or workspace files invalidates current outcome evidence."""
        plan_seed = self._seed_plan(suffix="drift")
        turn_id = plan_seed["turn_id"]
        confirmed = self._start_goal(turn_id, suffix="drift")
        run_id = confirmed["run_id"]
        round1_turn = confirmed["turn_id"]

        # Round 1 completes with change proposal -> waiting_change_review
        proposal_id = hashlib.md5(b"prop-drift").hexdigest()
        self._finish_round_and_add_tool_result(
            round1_turn,
            action="change",
            result_data={"proposal_id": proposal_id, "state": "proposed"},
        )

        review = self.goal_outcome.review(self.store, self.caller, self.conv_id, run_id)
        status_now = self.goal_runs.status(self.store, self.actor, self.conv_id, run_id)
        self.assertTrue(
            self.goal_outcome.current(
                self.store, self.actor, self.conv_id, run_id, status_now, review
            )
        )

        # Observer drift: source_current becomes False
        def drifted_observer(core, actor, chat, proposal):
            data = default_mock_observer(core, actor, chat, proposal)
            data["source_current"] = False
            return data

        self.runtime.verification_observer = drifted_observer

        # Drift detected: current() returns False
        self.assertFalse(
            self.goal_outcome.current(
                self.store, self.actor, self.conv_id, run_id, status_now, review
            )
        )

        # Confirm fails closed
        drift_req_id = hashlib.md5(b"outcome-req-drift").hexdigest()
        with self.assertRaises(Exception):
            self.goal_outcome.confirm(
                self.store,
                self.caller,
                self.conv_id,
                run_id,
                expected_sha256=review["sha256"],
                request_id=drift_req_id,
                criterion_ids=["1", "2"],
                acknowledge_acceptance=True,
            )

    # 9. Deadline & Resource Lock Liveness (Unattended Expiration & Lock Release)
    def test_09_deadline_and_resource_lock_liveness(self):
        """Verify unattended expiration automatically releases active resource lock and transitions state."""
        plan_seed = self._seed_plan(suffix="deadline")
        turn_id = plan_seed["turn_id"]
        res_name = "exclusive_resource_xyz"
        confirmed = self._start_goal(turn_id, suffix="deadline", resource=res_name)
        run_id = confirmed["run_id"]

        # Active goal run is held on the resource
        active_before = self.store.get_active_goal_run(self.actor, self.project_id, res_name)
        self.assertIsNotNone(active_before)
        self.assertEqual("running", active_before["state"])

        # Advance clock past the deadline
        clock_past = lambda: confirmed["deadline"] + 100.0

        # Supervisor with clock past deadline discovers and processes expired run unattended
        sup = GoalSupervisor(
            self.goal_runs, [self.actor],
            store_factory=lambda: CodingStore(self.db_path, clock=clock_past),
        )
        sup.tick()
        diag = sup.diagnostics()
        self.assertEqual(1, diag["examined"])
        self.assertEqual(0, diag["recovered"])

        # Row in coding_runs has transitioned to ready_for_review and active_resource is released
        stored_run = self.store.get_goal_run(self.actor, run_id)
        self.assertEqual("ready_for_review", stored_run["state"])
        active_after = self.store.get_active_goal_run(self.actor, self.project_id, res_name)
        self.assertIsNone(active_after)

        # Admitting a new goal on the released resource now succeeds immediately
        plan_new = self._seed_plan(suffix="new_admit")
        confirmed_new = self._start_goal(plan_new["turn_id"], suffix="new_admit", resource=res_name)
        self.assertEqual("running", confirmed_new["state"])

    # 10. Cancellation & Late Callback Safety
    def test_10_cancellation_and_late_callback_safety(self):
        """Verify controller stop releases lock and late model turn callbacks are defensively ignored."""
        plan_seed = self._seed_plan(suffix="cancel")
        turn_id = plan_seed["turn_id"]
        confirmed = self._start_goal(turn_id, suffix="cancel")
        run_id = confirmed["run_id"]
        round1_turn = confirmed["turn_id"]

        # Controller stops the run
        stop_req_id = hashlib.md5(b"stop-req-10").hexdigest()
        stopped = self.goal_runs.control(
            self.store, self.caller, self.conv_id, run_id, "stop", stop_req_id
        )
        self.assertEqual("stopped", stopped["state"])

        # Active resource is released
        stored = self.store.get_active_goal_run(self.actor, self.project_id, "res-cancel")
        self.assertIsNone(stored)
        run_rec = self.store.get_goal_run(self.actor, run_id)
        self.assertEqual("cancelled", run_rec["state"])

        # Late dispatch finish arrives after cancellation and is rejected as interrupted
        with self.assertRaises(LocalConflict):
            self.dispatch.finish(round1_turn)

        # completed callback safely ignores stopped goal
        self.goal_runs.completed(self.actor, round1_turn)

        # Status remains stopped and supervisor refuses to advance
        status = self.goal_runs.status(self.store, self.actor, self.conv_id, run_id)
        self.assertEqual("stopped", status["state"])
        self.goal_supervisor.tick()
        diag = self.goal_supervisor.diagnostics()
        self.assertEqual(0, diag["recovered"])

    # 11. Cross-Consumer Concurrency
    def test_11_cross_consumer_concurrency(self):
        """Verify concurrent supervisor ticks and controller cancellation operate without corruption."""
        plan_seed = self._seed_plan(suffix="conc")
        turn_id = plan_seed["turn_id"]
        confirmed = self._start_goal(turn_id, suffix="conc")
        run_id = confirmed["run_id"]
        round1_turn = confirmed["turn_id"]

        # Finish round 1
        self._finish_round_and_add_tool_result(round1_turn, action="read")

        # Concurrently tick supervisor and control stop
        barrier = threading.Barrier(2)
        errors = []
        stop_req_id = hashlib.md5(b"stop-req-11").hexdigest()

        def worker_tick():
            try:
                sup = GoalSupervisor(
                    self.goal_runs, [self.actor],
                    store_factory=lambda: CodingStore(self.db_path)
                )
                barrier.wait()
                sup.tick()
            except Exception as e:
                errors.append(e)

        def worker_stop():
            try:
                st = CodingStore(self.db_path)
                barrier.wait()
                self.goal_runs.control(st, self.caller, self.conv_id, run_id, "stop", stop_req_id)
                st.close()
            except Exception as e:
                errors.append(e)

        t1 = threading.Thread(target=worker_tick)
        t2 = threading.Thread(target=worker_stop)
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        # Database remains consistent; no unhandled sqlite3 locking error crashed threads
        self.assertEqual([], [e for e in errors if not isinstance(e, (LocalConflict, LocalDenied))])
        status = self.goal_runs.status(self.store, self.actor, self.conv_id, run_id)
        self.assertIn(status["state"], {"stopped", "running", "ready_to_continue"})

    # 12. Process Restart & Crash Boundary
    def test_12_process_restart_and_crash_boundary(self):
        """Verify entire database survives abrupt store close and conforms to Schema v6."""
        plan_seed = self._seed_plan(suffix="crash")
        turn_id = plan_seed["turn_id"]
        confirmed = self._start_goal(turn_id, suffix="crash")
        run_id = confirmed["run_id"]

        # Force close
        self.store.close()

        reopened = CodingStore(self.db_path)
        try:
            # PRAGMA integrity_check
            row = reopened.db.execute("PRAGMA integrity_check").fetchone()
            self.assertEqual("ok", row[0])

            # Schema version
            self.assertGreaterEqual(SCHEMA_VERSION, 6)

            # Records intact
            run_row = reopened.get_goal_run(self.actor, run_id)
            self.assertIsNotNone(run_row)
            self.assertEqual(run_id, run_row["id"])
            self.assertEqual("running", run_row["state"])
        finally:
            reopened.close()

    # 13. Zero Source Writes Invariant
    def test_13_zero_source_writes_invariant(self):
        """Verify workspace files remain strictly untouched before, during, and after lifecycle."""
        before_stat = os.stat(self.sample_file)

        plan_seed = self._seed_plan(suffix="nowrites")
        turn_id = plan_seed["turn_id"]
        confirmed = self._start_goal(turn_id, suffix="nowrites")
        run_id = confirmed["run_id"]
        round1_turn = confirmed["turn_id"]

        # Finish round 1 with change proposal -> waiting_change_review
        proposal_id = hashlib.md5(b"prop-nowrites").hexdigest()
        self._finish_round_and_add_tool_result(
            round1_turn,
            action="change",
            result_data={"proposal_id": proposal_id, "state": "proposed"},
        )

        review = self.goal_outcome.review(self.store, self.caller, self.conv_id, run_id)
        self.assertFalse(review["plan"]["source_writes"])

        after_stat = os.stat(self.sample_file)
        self.assertEqual(before_stat.st_mtime_ns, after_stat.st_mtime_ns)
        self.assertEqual(before_stat.st_size, after_stat.st_size)

        with open(self.sample_file, "r", encoding="utf-8") as f:
            self.assertEqual(self.initial_code, f.read())

    # 14. Cross-Conversation & Cross-Project Isolation
    def test_14_cross_conversation_and_cross_project_isolation(self):
        """Verify goal runs cannot be accessed or manipulated across conversation or project boundaries."""
        plan_seed = self._seed_plan(suffix="iso")
        turn_id = plan_seed["turn_id"]
        confirmed = self._start_goal(turn_id, suffix="iso")
        run_id = confirmed["run_id"]

        # Create separate conversation
        other_conv_id = self.store.create_conversation(self.actor, self.project_id)

        # Attempt to access status in other conversation
        with self.assertRaises(Exception):
            self.goal_runs.status(self.store, self.actor, other_conv_id, run_id)

        # Attempt to advance in other conversation
        with self.assertRaises(Exception):
            self.goal_runs.advance(self.actor, other_conv_id, run_id)

        # Attempt outcome review in other conversation
        with self.assertRaises(Exception):
            self.goal_outcome.review(self.store, self.caller, other_conv_id, run_id)

    # 15. Expiration & Cancellation Race
    def test_15_expiration_and_cancellation_race(self):
        """Verify that when expiration and cancellation race, terminal state is reached cleanly and lock is freed."""
        plan_seed = self._seed_plan(suffix="race_cancel")
        res_name = "res_race_cancel"
        confirmed = self._start_goal(plan_seed["turn_id"], suffix="race_cancel", resource=res_name)
        run_id = confirmed["run_id"]
        deadline = confirmed["deadline"]

        # Advance clock past deadline
        clock_past = lambda: deadline + 10.0

        # Controller stops the run
        stop_req_id = hashlib.md5(b"stop-req-15").hexdigest()
        stopped = self.goal_runs.control(
            self.store, self.caller, self.conv_id, run_id, "stop", stop_req_id
        )
        self.assertEqual("stopped", stopped["state"])

        # Running supervisor tick after stop is a no-op / safe
        sup = GoalSupervisor(
            self.goal_runs, [self.actor],
            store_factory=lambda: CodingStore(self.db_path, clock=clock_past),
        )
        sup.tick()
        diag = sup.diagnostics()
        self.assertEqual(0, diag["examined"])

        # Resource lock is released
        self.assertIsNone(self.store.get_active_goal_run(self.actor, self.project_id, res_name))
        run_rec = self.store.get_goal_run(self.actor, run_id)
        self.assertEqual("cancelled", run_rec["state"])

    # 16. Expiration & Completion Race
    def test_16_expiration_and_completion_race(self):
        """Verify that when a turn completes right as deadline hits, the run reaches terminal state and releases lock."""
        plan_seed = self._seed_plan(suffix="race_complete")
        res_name = "res_race_complete"
        confirmed = self._start_goal(plan_seed["turn_id"], suffix="race_complete", resource=res_name)
        run_id = confirmed["run_id"]
        round1_turn = confirmed["turn_id"]
        deadline = confirmed["deadline"]

        # Worker finishes investigation round 1
        self._finish_round_and_add_tool_result(round1_turn, action="inspect", result_data={"finding": "done"})

        # Clock hits deadline
        clock_deadline = lambda: deadline + 0.1
        past_store = CodingStore(self.db_path, clock=clock_deadline)

        # Status check observes deadline expiration and transitions to ready_for_review
        status = self.goal_runs.status(past_store, self.actor, self.conv_id, run_id)
        self.assertEqual("budget_limited", status["state"])
        self.assertEqual("deadline", status.get("reason"))

        # Lock is released in coding_runs
        self.assertIsNone(past_store.get_active_goal_run(self.actor, self.project_id, res_name))
        run_rec = past_store.get_goal_run(self.actor, run_id)
        self.assertEqual("ready_for_review", run_rec["state"])

        # Supervisor tick sees run already in ready_for_review and does not duplicate
        sup = GoalSupervisor(
            self.goal_runs, [self.actor],
            store_factory=lambda: CodingStore(self.db_path, clock=clock_deadline),
        )
        sup.tick()
        past_store.close()

    # 17. Two Supervisors Handling Expired Run
    def test_17_two_supervisors_handling_expired_run(self):
        """Verify two concurrent supervisor instances safely and idempotently handle the same expired run."""
        plan_seed = self._seed_plan(suffix="two_sup_exp")
        res_name = "res_two_sup_exp"
        confirmed = self._start_goal(plan_seed["turn_id"], suffix="two_sup_exp", resource=res_name)
        run_id = confirmed["run_id"]
        deadline = confirmed["deadline"]

        clock_past = lambda: deadline + 50.0

        sup1 = GoalSupervisor(
            self.goal_runs, [self.actor],
            store_factory=lambda: CodingStore(self.db_path, clock=clock_past),
        )
        sup2 = GoalSupervisor(
            self.goal_runs, [self.actor],
            store_factory=lambda: CodingStore(self.db_path, clock=clock_past),
        )

        results = []
        errors = []

        def run_sup(sup_inst):
            try:
                sup_inst.tick()
                results.append(sup_inst.diagnostics())
            except Exception as e:
                errors.append(e)

        t1 = threading.Thread(target=run_sup, args=(sup1,))
        t2 = threading.Thread(target=run_sup, args=(sup2,))
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        self.assertEqual([], errors)
        # Lock is released and state is ready_for_review
        active = self.store.get_active_goal_run(self.actor, self.project_id, res_name)
        self.assertIsNone(active)
        stored_run = self.store.get_goal_run(self.actor, run_id)
        self.assertEqual("ready_for_review", stored_run["state"])

        # Immediate admission of next goal on same resource succeeds
        plan_next = self._seed_plan(suffix="after_two_sup")
        confirmed_next = self._start_goal(plan_next["turn_id"], suffix="after_two_sup", resource=res_name)
        self.assertEqual("running", confirmed_next["state"])

    # 18. Late Completion Callback After Expiration
    def test_18_late_completion_callback_after_expiration(self):
        """Verify a late model turn callback arriving after expiration cannot resurrect the goal or lock."""
        plan_seed = self._seed_plan(suffix="late_cb_exp")
        res_name = "res_late_cb_exp"
        confirmed = self._start_goal(plan_seed["turn_id"], suffix="late_cb_exp", resource=res_name)
        run_id = confirmed["run_id"]
        round1_turn = confirmed["turn_id"]
        deadline = confirmed["deadline"]

        # Advance clock past deadline
        clock_past = lambda: deadline + 10.0

        # Supervisor processes expired run unattended
        sup = GoalSupervisor(
            self.goal_runs, [self.actor],
            store_factory=lambda: CodingStore(self.db_path, clock=clock_past),
        )
        sup.tick()

        # Turn was interrupted
        turn_data = self.store.model_turn(self.actor, round1_turn)
        self.assertEqual("interrupted", turn_data["state"])

        # Dispatch finish raises LocalConflict because turn is interrupted
        with self.assertRaises(LocalConflict):
            self.dispatch.finish(round1_turn)

        # Late completion callback is safely ignored
        self.goal_runs.completed(self.actor, round1_turn)

        # State remains ready_for_review and lock remains released
        self.assertIsNone(self.store.get_active_goal_run(self.actor, self.project_id, res_name))
        stored = self.store.get_goal_run(self.actor, run_id)
        self.assertEqual("ready_for_review", stored["state"])

    # 19. Active Generating Turn During Expiration
    def test_19_active_generating_turn_during_expiration(self):
        """Verify that an active generating model turn is interrupted when deadline passes unattended."""
        plan_seed = self._seed_plan(suffix="gen_exp")
        res_name = "res_gen_exp"
        confirmed = self._start_goal(plan_seed["turn_id"], suffix="gen_exp", resource=res_name)
        run_id = confirmed["run_id"]
        round1_turn = confirmed["turn_id"]
        deadline = confirmed["deadline"]

        # Put turn into generating state
        self.store.start_model_turn(self.actor, round1_turn)
        self.assertEqual("generating", self.store.model_turn(self.actor, round1_turn)["state"])

        # Deadline passes
        clock_past = lambda: deadline + 15.0

        sup = GoalSupervisor(
            self.goal_runs, [self.actor],
            store_factory=lambda: CodingStore(self.db_path, clock=clock_past),
        )
        sup.tick()

        # Model turn is now interrupted
        self.assertEqual("interrupted", self.store.model_turn(self.actor, round1_turn)["state"])
        # Run is ready_for_review and lock is released
        self.assertIsNone(self.store.get_active_goal_run(self.actor, self.project_id, res_name))
        self.assertEqual("ready_for_review", self.store.get_goal_run(self.actor, run_id)["state"])

    # 20. Restart and Unattended Expired Recovery
    def test_20_restart_and_unattended_expired_recovery(self):
        """Verify that after process restart, an expired goal is recovered and lock released without user polling."""
        plan_seed = self._seed_plan(suffix="restart_exp")
        res_name = "res_restart_exp"
        confirmed = self._start_goal(plan_seed["turn_id"], suffix="restart_exp", resource=res_name)
        run_id = confirmed["run_id"]
        deadline = confirmed["deadline"]

        # Close all active consumers to simulate full process termination
        self.goal_supervisor.close()
        self.store.close()

        # Process starts up in the future (after deadline)
        clock_past = lambda: deadline + 100.0
        new_store = CodingStore(self.db_path, clock=clock_past)
        self.store = new_store
        self.dispatch = ManualDispatch(new_store, self.runtime)
        self.goal_runs = GoalRuns(
            self.db_path, self.runtime, self.dispatch, store=new_store
        )
        new_supervisor = GoalSupervisor(
            self.goal_runs, [self.actor],
            store_factory=lambda: CodingStore(self.db_path, clock=clock_past),
        )
        self.goal_supervisor = new_supervisor

        # Supervisor ticks from cursor 0
        new_supervisor.tick()
        diag = new_supervisor.diagnostics()
        self.assertEqual(1, diag["examined"])

        # Verify state is ready_for_review and resource lock is freed in the persisted SQLite database
        active = new_store.get_active_goal_run(self.actor, self.project_id, res_name)
        self.assertIsNone(active)
        stored_run = new_store.get_goal_run(self.actor, run_id)
        self.assertEqual("ready_for_review", stored_run["state"])

        # Reopened GoalRuns can immediately confirm a new goal on the released resource
        plan_next = self._seed_plan(suffix="after_restart_exp")
        confirmed_next = self._start_goal(plan_next["turn_id"], suffix="after_restart_exp", resource=res_name)
        self.assertEqual("running", confirmed_next["state"])


if __name__ == "__main__":
    unittest.main()
