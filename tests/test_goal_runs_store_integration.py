"""Isolated Integration Tests for goal_runs.py with CodingStore (Schema v6).

Verifies Work Order SKYRA-C-04D-C-A:
1. Explicit test-only CodingStore injection against disposable SQLite.
2. Legacy Core behavior preservation.
3. Authorized goal admission and ownership checks.
4. Cross-owner denial.
5. Resource conflict on (project, resource) and release on terminal state.
6. Request idempotency replay.
7. Conflicting request replay.
8. Goal state machine persistence (planned -> running -> ready_for_review).
9. Tool-message provenance and fidelity (goal-run, goal-round, goal-turn-record).
10. Result persistence in coding_runs.results.
11. Cancellation and terminal lock release.
12. Failure and terminal lock release.
13. Timeout / deadline budget limits.
14. Concurrent goal resource admission serialization.
15. Transaction rollback on failure injection.
16. Restart persistence across store close / reopen.
17. Task dependency barrier (tasks table does not exist; fails closed).
18. Approval dependency barrier (approvals table does not exist; source_writes False).
19. Read-only execution guarantee (zero workspace file mutations).
20. Zero production database access.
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
from skyra_coding_service.project_chat import ProjectConversation
from skyra_coding_service.canonical import encode
from skyra_coding_service.errors import Conflict as LocalConflict, Denied as LocalDenied
from skyra_coding_service.goal_plan import propose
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
from skyra_coding_service.store import CodingStore, SCHEMA_VERSION
from skyra_coding_service.workspaces import _directory


def make_test_plan():
    return {
        "objective": "Add synthetic feature and verify behaviour",
        "steps": [
            "Inspect existing codebase conventions",
            "Identify required changes and dependencies",
            "Formulate detailed change proposal",
        ],
        "acceptance": ["Independent verification passes"],
        "assumptions": [],
        "questions": ["Which target environment?"],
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
        self.store.interrupt_model_turn(actor, turn)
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


class TestGoalRunsStoreIntegration(unittest.TestCase):
    """Integration test suite for goal_runs.py with independent CodingStore Schema v6."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_coding.sqlite3")
        self.store = CodingStore(self.db_path)
        self.actor = "owner"
        self.caller = SimpleNamespace(
            actor=self.actor, role="controller", token_sha256="a" * 64
        )
        self.project_id = self.store.create_project(self.actor, "Integration Project")
        self.conv_id = self.store.create_conversation(self.actor, self.project_id)

        # Create workspace directory with a sample file
        self.ws_dir = os.path.join(self.temp_dir, "workspace")
        os.makedirs(self.ws_dir, exist_ok=True)
        self.sample_file = os.path.join(self.ws_dir, "main.py")
        with open(self.sample_file, "w", encoding="utf-8") as f:
            f.write("# baseline code\n")

        _, self.ws_identity = _directory(self.ws_dir)
        self.store.register_workspace(
            self.actor, self.project_id, self.ws_dir, encode(self.ws_identity)
        )

        # Provider setup
        self.provider = SimpleNamespace(
            model="catalogue_test_model",
            provider="fixture",
            max_output_tokens=4096,
            timeout=90,
            thinking_level=None,
            check_scope=lambda a, p: None,
        )
        self.runtime = ProjectConversation(
            providers={"catalogue_test": self.provider},
        )
        self.dispatch = ManualDispatch(self.store, self.runtime)
        self.manager = GoalRuns(
            self.db_path, self.runtime, self.dispatch, store=self.store
        )

        # Seed initial completed plan turn
        self.turn_id, self.goal_plan = self._seed_goal_plan(suffix="init")

    def tearDown(self):
        self.store.close()

    def _seed_goal_plan(self, suffix="seed", conv_id=None):
        target_conv = conv_id or self.conv_id
        user_msg_id = self.store.append_message(
            self.actor,
            target_conv,
            "user",
            f"Plan feature investigation {suffix}",
            f"req-{suffix}-user",
        )
        turn_context = {
            "workspace_identity": encode(self.ws_identity),
            "mode": "plan",
            "request": f"Plan feature investigation {suffix}",
        }
        turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=target_conv,
            content=f"Plan feature investigation {suffix}",
            mode="plan",
            provider="catalogue_test",
            model="catalogue_test_model",
            request_id=f"model-turn-{suffix}",
            digest=hashlib.sha256(suffix.encode()).hexdigest(),
            context=turn_context,
            user_message=user_msg_id,
        )
        self.store.start_model_turn(self.actor, turn_id)
        self.store.complete_model_turn(
            self.actor,
            turn_id,
            reply="Proposed plan",
            response_payload={"reply": "Proposed plan"},
        )

        raw_plan = make_test_plan()
        goal_plan = propose(
            {"id": turn_id, "user_message": user_msg_id}, 2, raw_plan
        )
        tool_content = {
            "kind": "coding.investigation_result",
            "action": "plan",
            "turn_id": turn_id,
            "round": 2,
            "result": goal_plan,
        }
        self.store.append_message(
            self.actor,
            target_conv,
            "tool",
            encode(tool_content),
            f"tool-plan-{suffix}",
        )
        return turn_id, goal_plan

    # 1. Explicit test-only dependency injection
    def test_explicit_test_only_dependency_injection(self):
        # Passed via explicit store parameter
        mgr1 = GoalRuns(self.db_path, self.runtime, self.dispatch, store=self.store)
        self.assertIs(mgr1.store, self.store)

        # Passed via database parameter as CodingStore instance
        mgr2 = GoalRuns(self.store, self.runtime, self.dispatch)
        self.assertIs(mgr2.store, self.store)

        # Legacy instantiation with path string leaves store as None
        mgr3 = GoalRuns(self.db_path, self.runtime, self.dispatch)
        self.assertIsNone(mgr3.store)

    # 2. Legacy Core behavior preservation
    def test_legacy_behavior_preservation(self):
        # Create a real legacy Core database
        legacy_db = os.path.join(self.temp_dir, "legacy_core.sqlite3")
        with closing(Core(legacy_db)) as legacy_core:
            legacy_core.create_project("alice", "Legacy Project")
        # Ensure that Core-backed instantiation works without error
        mgr = GoalRuns(legacy_db, self.runtime, self.dispatch)
        self.assertIsNone(mgr.store)

    # 3. Authorized goal admission and ownership checks
    def test_authorized_goal_admission(self):
        review = self.manager.review(
            self.store, self.caller, self.conv_id, self.turn_id, "catalogue_test"
        )
        self.assertTrue(review["available"])
        self.assertEqual(review["reason"], "review_required")

        req_id = "a" * 32
        confirmed = self.manager.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.turn_id,
            "catalogue_test",
            review["sha256"],
            req_id,
            True,
        )
        run_id = confirmed["run_id"]
        self.assertTrue(len(run_id) == 32)
        self.assertEqual(confirmed["state"], "running")

        # Verify record in coding_runs table
        stored_run = self.store.get_goal_run(self.actor, run_id)
        self.assertEqual(stored_run["id"], run_id)
        self.assertEqual(stored_run["project"], self.project_id)
        self.assertEqual(stored_run["state"], "running")
        self.assertEqual(stored_run["position"], 1)

        # Verify audit events emitted
        events = self.store.events(self.actor, self.project_id)
        kinds = [e["kind"] for e in events]
        self.assertIn("coding_run.created", kinds)
        self.assertIn("coding_run.running", kinds)

    # 4. Cross-owner denial
    def test_cross_owner_denial(self):
        mallory = SimpleNamespace(
            actor="mallory", role="controller", token_sha256="m" * 64
        )
        with self.assertRaises(LocalDenied):
            self.manager.review(
                self.store, mallory, self.conv_id, self.turn_id, "catalogue_test"
            )

        with self.assertRaises(LocalDenied):
            self.manager.confirm(
                self.store,
                mallory,
                self.conv_id,
                self.turn_id,
                "catalogue_test",
                "h" * 64,
                "b" * 32,
                True,
            )

    # 5. Resource conflict on (project, resource)
    def test_resource_conflict(self):
        review = self.manager.review(
            self.store, self.caller, self.conv_id, self.turn_id, "catalogue_test"
        )
        self.manager.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.turn_id,
            "catalogue_test",
            review["sha256"],
            "1" * 32,
            True,
            resource="workspace:shared",
        )

        # Seed a second independent goal plan for the competing run in a fresh conversation
        conv2 = self.store.create_conversation(self.actor, self.project_id)
        turn2, _ = self._seed_goal_plan(suffix="conflict2", conv_id=conv2)
        review2 = self.manager.review(
            self.store, self.caller, conv2, turn2, "catalogue_test"
        )

        # Second run targeting the same resource in same project must Conflict
        with self.assertRaises(LocalConflict) as cm:
            self.manager.confirm(
                self.store,
                self.caller,
                conv2,
                turn2,
                "catalogue_test",
                review2["sha256"],
                "2" * 32,
                True,
                resource="workspace:shared",
            )
        self.assertIn("Resource already has an active coding run", str(cm.exception))

        # Different resource in same project succeeds
        conv3 = self.store.create_conversation(self.actor, self.project_id)
        turn3, _ = self._seed_goal_plan(suffix="isolated3", conv_id=conv3)
        review3 = self.manager.review(
            self.store, self.caller, conv3, turn3, "catalogue_test"
        )
        diff_resource = self.manager.confirm(
            self.store,
            self.caller,
            conv3,
            turn3,
            "catalogue_test",
            review3["sha256"],
            "3" * 32,
            True,
            resource="workspace:isolated",
        )
        self.assertEqual(diff_resource["state"], "running")

    # 6. Request idempotency replay
    def test_request_replay_idempotency(self):
        review = self.manager.review(
            self.store, self.caller, self.conv_id, self.turn_id, "catalogue_test"
        )
        req_id = "4" * 32
        first = self.manager.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.turn_id,
            "catalogue_test",
            review["sha256"],
            req_id,
            True,
            resource="workspace:idempotent",
        )
        # Replaying exact request ID returns identical run
        replay = self.manager.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.turn_id,
            "catalogue_test",
            review["sha256"],
            req_id,
            True,
            resource="workspace:idempotent",
        )
        self.assertEqual(first["run_id"], replay["run_id"])
        self.assertEqual(first["turn_id"], replay["turn_id"])

    # 7. Conflicting request replay
    def test_conflicting_replay(self):
        review = self.manager.review(
            self.store, self.caller, self.conv_id, self.turn_id, "catalogue_test"
        )
        req_id = "5" * 32
        self.manager.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.turn_id,
            "catalogue_test",
            review["sha256"],
            req_id,
            True,
            resource="workspace:r1",
        )

        # Same request ID with changed resource on the same goal plan raises Conflict
        with self.assertRaises(LocalConflict) as cm:
            self.manager.confirm(
                self.store,
                self.caller,
                self.conv_id,
                self.turn_id,
                "catalogue_test",
                review["sha256"],
                req_id,
                True,
                resource="workspace:r2",
            )
        self.assertIn("reused with changed plan or resource", str(cm.exception))

        # Reusing the request ID in a different conversation with changed resource raises Conflict
        conv_other = self.store.create_conversation(self.actor, self.project_id)
        turn_other, _ = self._seed_goal_plan(suffix="replay_other", conv_id=conv_other)
        review_other = self.manager.review(
            self.store, self.caller, conv_other, turn_other, "catalogue_test"
        )
        with self.assertRaises(LocalConflict) as cm2:
            self.manager.confirm(
                self.store,
                self.caller,
                conv_other,
                turn_other,
                "catalogue_test",
                review_other["sha256"],
                req_id,
                True,
                resource="workspace:r1",
            )
        self.assertIn("reused with changed plan or resource", str(cm2.exception))

    # 8. Goal state machine persistence
    def test_goal_state_persistence(self):
        review = self.manager.review(
            self.store, self.caller, self.conv_id, self.turn_id, "catalogue_test"
        )
        state = self.manager.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.turn_id,
            "catalogue_test",
            review["sha256"],
            "6" * 32,
            True,
        )
        run_id = state["run_id"]
        self.assertEqual(state["state"], "running")

        # Finish turn 1 with a tool read result to indicate next step available
        turn1 = state["turn_id"]
        res_content = {
            "kind": "coding.investigation_result",
            "action": "read",
            "turn_id": turn1,
            "result": {"path": "main.py", "lines": 1},
        }
        self.store.append_message(
            self.actor, self.conv_id, "tool", encode(res_content), f"res:{turn1}"
        )
        self.dispatch.finish(turn1)
        self.manager.completed(self.actor, turn1)

        # Check advance to round 2
        state2 = self.manager.status(self.store, self.actor, self.conv_id, run_id)
        stored_run = self.store.get_goal_run(self.actor, run_id)
        self.assertEqual(stored_run["position"], 2)
        self.assertEqual(stored_run["state"], "running")

    # 9. Tool-message provenance and fidelity
    def test_tool_message_provenance_and_fidelity(self):
        review = self.manager.review(
            self.store, self.caller, self.conv_id, self.turn_id, "catalogue_test"
        )
        state = self.manager.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.turn_id,
            "catalogue_test",
            review["sha256"],
            "7" * 32,
            True,
        )
        run_id = state["run_id"]

        # Verify tool messages in store
        msgs = self.store.messages(self.actor, self.conv_id)
        req_ids = [m["request_id"] for m in msgs]
        self.assertIn(f"goal-run:{run_id}", req_ids)
        self.assertIn(f"goal-round:{run_id}:1", req_ids)
        self.assertIn(f"goal-turn-record:{run_id}:1", req_ids)

    # 10. Result persistence
    def test_result_persistence(self):
        review = self.manager.review(
            self.store, self.caller, self.conv_id, self.turn_id, "catalogue_test"
        )
        state = self.manager.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.turn_id,
            "catalogue_test",
            review["sha256"],
            "8" * 32,
            True,
        )
        run_id = state["run_id"]
        turn = state["turn_id"]

        # When model finishes with answer (no further tool progress needed), findings_ready transitions run to ready_for_review
        self.dispatch.finish(turn, reply="Investigation findings complete.")
        final_status = self.manager.status(self.store, self.actor, self.conv_id, run_id)
        self.assertEqual(final_status["state"], "findings_ready")
        stored_run = self.store.get_goal_run(self.actor, run_id)
        self.assertEqual(stored_run["state"], "ready_for_review")

    # 11. Cancellation and terminal lock release
    def test_cancellation_and_terminal_lock_release(self):
        review = self.manager.review(
            self.store, self.caller, self.conv_id, self.turn_id, "catalogue_test"
        )
        state = self.manager.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.turn_id,
            "catalogue_test",
            review["sha256"],
            "9" * 32,
            True,
            resource="workspace:cancellable",
        )
        run_id = state["run_id"]

        # Cancel the goal run
        stopped = self.manager.control(
            self.store, self.caller, self.conv_id, run_id, "stop", "a" * 32
        )
        self.assertEqual(stopped["state"], "stopped")

        # Verify coding_runs transitioned to cancelled
        stored = self.store.get_goal_run(self.actor, run_id)
        self.assertEqual(stored["state"], "cancelled")

        # Cannot resume or resurrect terminal run
        with self.assertRaises(LocalConflict):
            self.manager.control(
                self.store, self.caller, self.conv_id, run_id, "resume", "b" * 32
            )

        # Resource lock is released: new run on same resource succeeds
        conv2 = self.store.create_conversation(self.actor, self.project_id)
        turn2, _ = self._seed_goal_plan(suffix="after_cancel", conv_id=conv2)
        review2 = self.manager.review(
            self.store, self.caller, conv2, turn2, "catalogue_test"
        )
        new_run = self.manager.confirm(
            self.store,
            self.caller,
            conv2,
            turn2,
            "catalogue_test",
            review2["sha256"],
            "c" * 32,
            True,
            resource="workspace:cancellable",
        )
        self.assertEqual(new_run["state"], "running")

    # 12. Failure and terminal lock release
    def test_failure_and_terminal_lock_release(self):
        review = self.manager.review(
            self.store, self.caller, self.conv_id, self.turn_id, "catalogue_test"
        )
        state = self.manager.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.turn_id,
            "catalogue_test",
            review["sha256"],
            "d" * 32,
            True,
            resource="workspace:failable",
        )
        run_id = state["run_id"]
        turn = state["turn_id"]

        # Fail the model turn
        self.store.fail_model_turn(self.actor, turn, error_code="generation_failed")
        status = self.manager.status(self.store, self.actor, self.conv_id, run_id)
        self.assertEqual(status["state"], "blocked")
        self.assertEqual(status["reason"], "turn_failed")

        stored = self.store.get_goal_run(self.actor, run_id)
        self.assertEqual(stored["state"], "failed")

        # Resource lock is released upon failure
        conv2 = self.store.create_conversation(self.actor, self.project_id)
        turn2, _ = self._seed_goal_plan(suffix="after_fail", conv_id=conv2)
        review2 = self.manager.review(
            self.store, self.caller, conv2, turn2, "catalogue_test"
        )
        new_run = self.manager.confirm(
            self.store,
            self.caller,
            conv2,
            turn2,
            "catalogue_test",
            review2["sha256"],
            "e" * 32,
            True,
            resource="workspace:failable",
        )
        self.assertEqual(new_run["state"], "running")

    # 13. Timeout / deadline budget limits
    def test_deadline_timeout_budget_limited(self):
        review = self.manager.review(
            self.store, self.caller, self.conv_id, self.turn_id, "catalogue_test"
        )
        state = self.manager.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.turn_id,
            "catalogue_test",
            review["sha256"],
            "f" * 32,
            True,
        )
        run_id = state["run_id"]

        # Advance clock beyond deadline
        self.store.clock = lambda: state["deadline"] + 10
        status = self.manager.status(self.store, self.actor, self.conv_id, run_id)
        self.assertEqual(status["state"], "budget_limited")
        self.assertEqual(status["reason"], "deadline")

    # 14. Concurrent goal resource admission serialization
    def test_concurrent_admission_serialization(self):
        conv1 = self.store.create_conversation(self.actor, self.project_id)
        conv2 = self.store.create_conversation(self.actor, self.project_id)
        turn1, _ = self._seed_goal_plan(suffix="conc1", conv_id=conv1)
        turn2, _ = self._seed_goal_plan(suffix="conc2", conv_id=conv2)

        review1 = self.manager.review(
            self.store, self.caller, conv1, turn1, "catalogue_test"
        )
        review2 = self.manager.review(
            self.store, self.caller, conv2, turn2, "catalogue_test"
        )

        results = []
        errors = []

        def worker(conv, turn, review, idx):
            store_inst = CodingStore(self.db_path)
            mgr = GoalRuns(store_inst, self.runtime, self.dispatch)
            try:
                res = mgr.confirm(
                    store_inst,
                    self.caller,
                    conv,
                    turn,
                    "catalogue_test",
                    review["sha256"],
                    f"{idx:032x}",
                    True,
                    resource="workspace:concurrent_lock",
                )
                results.append(res)
            except LocalConflict as e:
                errors.append(e)
            finally:
                store_inst.close()

        threads = [
            threading.Thread(target=worker, args=(conv1, turn1, review1, 1)),
            threading.Thread(target=worker, args=(conv2, turn2, review2, 2)),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(len(results), 1)
        self.assertEqual(len(errors), 1)
        self.assertIn("Resource already has an active coding run", str(errors[0]))

    # 15. Transaction rollback on failure injection
    def test_transaction_rollback_on_failure(self):
        review = self.manager.review(
            self.store, self.caller, self.conv_id, self.turn_id, "catalogue_test"
        )
        # Attempt to confirm with invalid allow_model_calls
        with self.assertRaises(LocalDenied):
            self.manager.confirm(
                self.store,
                self.caller,
                self.conv_id,
                self.turn_id,
                "catalogue_test",
                review["sha256"],
                "1" * 32,
                False,
            )
        # Verify no run was committed
        runs = self.store.list_goal_runs(self.actor, self.project_id)
        self.assertEqual(len(runs), 0)

    # 16. Restart persistence across store close / reopen
    def test_restart_persistence(self):
        review = self.manager.review(
            self.store, self.caller, self.conv_id, self.turn_id, "catalogue_test"
        )
        req_id = "2" * 32
        confirmed = self.manager.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.turn_id,
            "catalogue_test",
            review["sha256"],
            req_id,
            True,
        )
        run_id = confirmed["run_id"]

        # Close and reopen store
        self.store.close()
        reopened_store = CodingStore(self.db_path)
        try:
            stored = reopened_store.get_goal_run(self.actor, run_id)
            self.assertEqual(stored["id"], run_id)
            self.assertEqual(stored["state"], "running")
            self.assertEqual(stored["position"], 1)
        finally:
            reopened_store.close()
            # Reopen self.store for tearDown
            self.store = CodingStore(self.db_path)

    # 17. Task dependency barrier (tasks table does not exist; fails closed)
    def test_task_dependency_barrier(self):
        # Verify tasks table does NOT exist in CodingStore
        row = self.store.db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='tasks'"
        ).fetchone()
        self.assertIsNone(row)

        # Attempting to verify or query a task directly fails closed
        with self.assertRaises(sqlite3.OperationalError):
            self.store.db.execute("SELECT * FROM tasks WHERE id='fake-task'")

    # 18. Approval dependency barrier
    def test_approval_dependency_barrier(self):
        # Verify approvals table does NOT exist in CodingStore
        row = self.store.db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='approvals'"
        ).fetchone()
        self.assertIsNone(row)

        review = self.manager.review(
            self.store, self.caller, self.conv_id, self.turn_id, "catalogue_test"
        )
        self.assertFalse(review["plan"]["source_writes"])

    # 19. Read-only execution guarantee (zero workspace file mutations)
    def test_read_only_guarantee_no_source_mutation(self):
        with open(self.sample_file, "rb") as f:
            before_bytes = f.read()

        review = self.manager.review(
            self.store, self.caller, self.conv_id, self.turn_id, "catalogue_test"
        )
        self.manager.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.turn_id,
            "catalogue_test",
            review["sha256"],
            "3" * 32,
            True,
        )

        with open(self.sample_file, "rb") as f:
            after_bytes = f.read()

        self.assertEqual(before_bytes, after_bytes)

    # 20. Zero production database access
    def test_no_production_database_access(self):
        self.assertTrue(self.db_path.startswith(self.temp_dir))
        self.assertNotIn("core.sqlite3", self.db_path)
        user_version = self.store.db.execute("PRAGMA user_version").fetchone()[0]
        self.assertGreaterEqual(user_version, 6)
        self.assertGreaterEqual(SCHEMA_VERSION, 6)

    # 21. Transaction atomicity failure rollback
    def test_transaction_atomicity_failure_rollback(self):
        review = self.manager.review(
            self.store, self.caller, self.conv_id, self.turn_id, "catalogue_test"
        )
        req_id = "f" * 32

        # Inject failure into append_message right after create_goal_run
        original_append = self.store.append_message

        def failing_append(actor, conversation_id, role, content, request_id):
            if request_id and request_id.startswith("goal-run:"):
                raise RuntimeError("Injected crash during goal-run message persistence")
            return original_append(actor, conversation_id, role, content, request_id)

        self.store.append_message = failing_append
        try:
            with self.assertRaises(RuntimeError):
                self.manager.confirm(
                    self.store,
                    self.caller,
                    self.conv_id,
                    self.turn_id,
                    "catalogue_test",
                    review["sha256"],
                    req_id,
                    True,
                )
        finally:
            self.store.append_message = original_append

        # Verify atomic rollback: no run committed, no messages, no active locks
        runs = self.store.list_goal_runs(self.actor, self.project_id)
        self.assertEqual(len(runs), 0)
        row = self.store.db.execute(
            "SELECT count(*) FROM messages WHERE request_id LIKE 'goal-run:%'"
        ).fetchone()[0]
        self.assertEqual(row, 0)

    # 22. Advance atomicity & preparing recovery
    def test_advance_atomicity_preparing_recovery(self):
        review = self.manager.review(
            self.store, self.caller, self.conv_id, self.turn_id, "catalogue_test"
        )
        req_id = "e" * 32

        # In advance, simulate a crash after round 1 is reserved but before model turn creation
        original_create = self.runtime.create

        def failing_create(*args, **kwargs):
            raise RuntimeError("Injected crash during model turn dispatch creation")

        self.runtime.create = failing_create
        try:
            with self.assertRaises(RuntimeError):
                self.manager.confirm(
                    self.store,
                    self.caller,
                    self.conv_id,
                    self.turn_id,
                    "catalogue_test",
                    review["sha256"],
                    req_id,
                    True,
                )
        finally:
            self.runtime.create = original_create

        # Verify round reservation exists in preparing state
        stored_run = self.store.db.execute(
            "SELECT id FROM coding_runs WHERE request_id=?", (req_id,)
        ).fetchone()
        self.assertIsNotNone(stored_run)
        run_id = stored_run["id"]

        r_records = round_records(self.store, self.conv_id, run_id)
        self.assertEqual(len(r_records), 1)
        self.assertEqual(r_records[0]["round"], 1)
        self.assertEqual(r_records[0]["state"], "preparing")

        # Explicit advance now recovers the preparing round without duplicate reservations
        recovered = self.manager.advance(self.actor, self.conv_id, run_id)
        self.assertEqual(recovered["state"], "running")
        self.assertEqual(recovered["rounds_reserved"], 1)
        r_records_after = round_records(self.store, self.conv_id, run_id)
        self.assertEqual(len(r_records_after), 1)
        self.assertEqual(r_records_after[0]["state"], "planned")

    # 23. Withdrawal versus confirmation
    def test_withdrawal_versus_confirmation(self):
        req_id = "d" * 32
        # Withdraw the intent prior to confirmation
        withdrawn_res = self.manager.withdraw(
            self.store, self.caller, self.conv_id, self.turn_id, req_id
        )
        self.assertEqual(withdrawn_res["state"], "withdrawn")

        # Attempt to confirm after withdrawal must raise Conflict
        review = self.manager.review(
            self.store, self.caller, self.conv_id, self.turn_id, "catalogue_test"
        )
        with self.assertRaises(LocalConflict) as cm:
            self.manager.confirm(
                self.store,
                self.caller,
                self.conv_id,
                self.turn_id,
                "catalogue_test",
                review["sha256"],
                req_id,
                True,
            )
        self.assertIn("Goal intent withdrawn", str(cm.exception))

        # Verify no coding run was created
        runs = self.store.list_goal_runs(self.actor, self.project_id)
        self.assertEqual(len(runs), 0)

    # 24. Withdrawal after accepted conflict
    def test_withdrawal_after_accepted_conflict(self):
        review = self.manager.review(
            self.store, self.caller, self.conv_id, self.turn_id, "catalogue_test"
        )
        req_id = "c" * 32
        confirmed = self.manager.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.turn_id,
            "catalogue_test",
            review["sha256"],
            req_id,
            True,
        )
        self.assertEqual(confirmed["state"], "running")

        # Attempt to withdraw an accepted run must raise Conflict
        with self.assertRaises(LocalConflict) as cm:
            self.manager.withdraw(
                self.store, self.caller, self.conv_id, self.turn_id, req_id
            )
        self.assertIn("Accepted goal must be stopped, not withdrawn", str(cm.exception))

        req_status = self.manager.request(
            self.store, self.caller, self.conv_id, self.turn_id, req_id
        )
        self.assertEqual(req_status["state"], "accepted")

    # 25. Round budget exhaustion
    def test_round_budget_exhaustion(self):
        review = self.manager.review(
            self.store, self.caller, self.conv_id, self.turn_id, "catalogue_test"
        )
        req_id = "b" * 32
        state = self.manager.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.turn_id,
            "catalogue_test",
            review["sha256"],
            req_id,
            True,
        )
        run_id = state["run_id"]

        # Run 1: finish with read result -> advances to round 2
        turn1 = state["turn_id"]
        res1 = {
            "kind": "coding.investigation_result",
            "action": "read",
            "turn_id": turn1,
            "result": {"path": "main.py", "lines": 1},
        }
        self.store.append_message(
            self.actor, self.conv_id, "tool", encode(res1), f"res:{turn1}"
        )
        self.dispatch.finish(turn1)
        self.manager.completed(self.actor, turn1)

        # Run 2: finish with search result -> advances to round 3
        state2 = self.manager.status(self.store, self.actor, self.conv_id, run_id)
        turn2 = state2["turn_id"]
        res2 = {
            "kind": "coding.investigation_result",
            "action": "search",
            "turn_id": turn2,
            "result": {"matches": 1},
        }
        self.store.append_message(
            self.actor, self.conv_id, "tool", encode(res2), f"res:{turn2}"
        )
        self.dispatch.finish(turn2)
        self.manager.completed(self.actor, turn2)

        # Run 3: finish with list result -> round limit reached (ROUNDS = 3)
        state3 = self.manager.status(self.store, self.actor, self.conv_id, run_id)
        turn3 = state3["turn_id"]
        res3 = {
            "kind": "coding.investigation_result",
            "action": "list",
            "turn_id": turn3,
            "result": {"files": ["main.py"]},
        }
        self.store.append_message(
            self.actor, self.conv_id, "tool", encode(res3), f"res:{turn3}"
        )
        self.dispatch.finish(turn3)
        self.manager.completed(self.actor, turn3)

        # Verify state is budget_limited due to round_limit
        final_state = self.manager.status(self.store, self.actor, self.conv_id, run_id)
        self.assertEqual(final_state["state"], "budget_limited")
        self.assertEqual(final_state["reason"], "round_limit")
        self.assertEqual(final_state["rounds_reserved"], 3)

        # Attempt to advance further returns budget_limited without adding round 4
        after_advance = self.manager.advance(self.actor, self.conv_id, run_id)
        self.assertEqual(after_advance["state"], "budget_limited")
        self.assertEqual(len(round_records(self.store, self.conv_id, run_id)), 3)

    # 26. Late completion callback after cancellation
    def test_late_completion_callback_after_cancellation(self):
        review = self.manager.review(
            self.store, self.caller, self.conv_id, self.turn_id, "catalogue_test"
        )
        req_id = "a" * 32
        state = self.manager.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.turn_id,
            "catalogue_test",
            review["sha256"],
            req_id,
            True,
        )
        run_id = state["run_id"]
        turn1 = state["turn_id"]

        # Owner cancels the run
        stopped = self.manager.control(
            self.store, self.caller, self.conv_id, run_id, "stop", "9" * 32
        )
        self.assertEqual(stopped["state"], "stopped")

        # Verify run is marked cancelled in CodingStore
        stored = self.store.get_goal_run(self.actor, run_id)
        self.assertEqual(stored["state"], "cancelled")

        # Now simulate a late completion callback arriving from the provider
        self.manager.completed(self.actor, turn1)

        # Verify terminal state remains cancelled and no round 2 is reserved
        stored_after = self.store.get_goal_run(self.actor, run_id)
        self.assertEqual(stored_after["state"], "cancelled")
        self.assertEqual(len(round_records(self.store, self.conv_id, run_id)), 1)

    # 27. Duplicate completion callback ignored
    def test_duplicate_completion_callback_ignored(self):
        review = self.manager.review(
            self.store, self.caller, self.conv_id, self.turn_id, "catalogue_test"
        )
        req_id = "8" * 32
        state = self.manager.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.turn_id,
            "catalogue_test",
            review["sha256"],
            req_id,
            True,
        )
        run_id = state["run_id"]
        turn1 = state["turn_id"]

        # Finish turn 1 with read result
        res1 = {
            "kind": "coding.investigation_result",
            "action": "read",
            "turn_id": turn1,
            "result": {"path": "main.py", "lines": 1},
        }
        self.store.append_message(
            self.actor, self.conv_id, "tool", encode(res1), f"res:{turn1}"
        )
        self.dispatch.finish(turn1)

        # First callback advances to round 2
        self.manager.completed(self.actor, turn1)
        r_records = round_records(self.store, self.conv_id, run_id)
        self.assertEqual(len(r_records), 2)

        # Duplicate callback for turn1 must be safely ignored
        self.manager.completed(self.actor, turn1)
        r_records_after = round_records(self.store, self.conv_id, run_id)
        self.assertEqual(len(r_records_after), 2)

    # 28. Pause and resume position preservation
    def test_pause_and_resume_position_preservation(self):
        review = self.manager.review(
            self.store, self.caller, self.conv_id, self.turn_id, "catalogue_test"
        )
        req_id = "7" * 32
        state = self.manager.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.turn_id,
            "catalogue_test",
            review["sha256"],
            req_id,
            True,
        )
        run_id = state["run_id"]

        # Pause the run
        paused = self.manager.control(
            self.store, self.caller, self.conv_id, run_id, "pause", "e" * 32
        )
        self.assertEqual(paused["state"], "paused")
        stored_paused = self.store.get_goal_run(self.actor, run_id)
        self.assertEqual(stored_paused["state"], "blocked")
        self.assertEqual(stored_paused["position"], 1)

        # Resume the run
        resumed = self.manager.control(
            self.store, self.caller, self.conv_id, run_id, "resume", "f" * 32
        )
        self.assertEqual(resumed["state"], "running")
        stored_resumed = self.store.get_goal_run(self.actor, run_id)
        self.assertEqual(stored_resumed["state"], "running")
        self.assertEqual(stored_resumed["position"], 2)

    # 29. SQLite thread confinement
    def test_sqlite_thread_confinement_dispatcher_callback(self):
        review = self.manager.review(
            self.store, self.caller, self.conv_id, self.turn_id, "catalogue_test"
        )
        req_id = "6" * 32
        state = self.manager.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.turn_id,
            "catalogue_test",
            review["sha256"],
            req_id,
            True,
        )
        run_id = state["run_id"]
        turn1 = state["turn_id"]

        res1 = {
            "kind": "coding.investigation_result",
            "action": "read",
            "turn_id": turn1,
            "result": {"path": "main.py", "lines": 1},
        }
        self.store.append_message(
            self.actor, self.conv_id, "tool", encode(res1), f"res:{turn1}"
        )
        self.dispatch.finish(turn1)

        # Trigger completed callback from a separate worker thread
        worker_error = []

        def worker_thread():
            try:
                self.manager.completed(self.actor, turn1)
            except Exception as e:
                worker_error.append(e)
            finally:
                store = getattr(self.manager._local, "store", None)
                if store is not None:
                    store.close()

        t = threading.Thread(target=worker_thread)
        t.start()
        t.join()

        self.assertEqual(len(worker_error), 0)
        # Verify that round 2 was reserved cleanly by the worker thread
        r_records = round_records(self.store, self.conv_id, run_id)
        self.assertEqual(len(r_records), 2)

    # 30. Task and approval deliberate rejection
    def test_task_and_approval_deliberate_rejection(self):
        # 1. Caller with task_id claim rejected upfront before DB side effects
        task_caller = SimpleNamespace(
            actor=self.actor,
            role="controller",
            token_sha256="a" * 64,
            task_id="task-fake-123",
        )
        with self.assertRaises(LocalDenied) as cm1:
            self.manager.review(
                self.store, task_caller, self.conv_id, self.turn_id, "catalogue_test"
            )
        self.assertIn(
            "Autonomous task execution and write approvals are not supported",
            str(cm1.exception),
        )
        with self.assertRaises(LocalDenied):
            self.manager.confirm(
                self.store,
                task_caller,
                self.conv_id,
                self.turn_id,
                "catalogue_test",
                "0" * 64,
                "5" * 32,
                True,
            )

        # 2. Caller with approval_id claim rejected upfront
        appr_caller = SimpleNamespace(
            actor=self.actor,
            role="controller",
            token_sha256="a" * 64,
            approval_id="appr-fake-123",
        )
        with self.assertRaises(LocalDenied) as cm2:
            self.manager.review(
                self.store, appr_caller, self.conv_id, self.turn_id, "catalogue_test"
            )
        self.assertIn(
            "Autonomous task execution and write approvals are not supported",
            str(cm2.exception),
        )
        with self.assertRaises(LocalDenied):
            self.manager.confirm(
                self.store,
                appr_caller,
                self.conv_id,
                self.turn_id,
                "catalogue_test",
                "0" * 64,
                "5" * 32,
                True,
            )

        # 3. Plan attempting source_writes=True rejected upfront in confirm
        orig_review = self.manager.review
        def write_review(*args, **kwargs):
            res = orig_review(*args, **kwargs)
            res["plan"]["source_writes"] = True
            return res

        self.manager.review = write_review
        try:
            mock_res = write_review(self.store, self.caller, self.conv_id, self.turn_id, "catalogue_test")
            with self.assertRaises(LocalDenied) as cm3:
                self.manager.confirm(
                    self.store,
                    self.caller,
                    self.conv_id,
                    self.turn_id,
                    "catalogue_test",
                    mock_res["sha256"],
                    "5" * 32,
                    True,
                )
            self.assertIn("Autonomous source writes are not permitted", str(cm3.exception))
        finally:
            self.manager.review = orig_review

        # 4. Tampered expected_sha256 raises Conflict
        review = self.manager.review(
            self.store, self.caller, self.conv_id, self.turn_id, "catalogue_test"
        )
        with self.assertRaises(LocalConflict) as cm4:
            self.manager.confirm(
                self.store,
                self.caller,
                self.conv_id,
                self.turn_id,
                "catalogue_test",
                "tampered_sha256_" + "0" * 48,
                "5" * 32,
                True,
            )
        self.assertIn("Review the current goal and selected model", str(cm4.exception))

        # Verify zero runs created in coding_runs
        runs = self.store.list_goal_runs(self.actor, self.project_id)
        self.assertEqual(len(runs), 0)


if __name__ == "__main__":
    unittest.main()
