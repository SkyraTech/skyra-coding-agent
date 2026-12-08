"""Isolated Integration Tests for goal_supervisor.py with CodingStore (Schema v6).

Verifies Work Order SKYRA-C-04D-C-D:
1. Explicit test-only injection (store parameter, store_factory, manager.store).
2. Legacy Core default preservation (disposable legacy Core database).
3. One valid active goal (recovers ready_to_continue work, advances round).
4. No eligible goal (empty or terminal database, cursor resets, zero examined).
5. Expired goal (deadline exceeded, excluded from candidates query).
6. Completed goal (budget_limited terminal state is not recovered).
7. Cancelled goal (stopped / cancelled state is not recovered).
8. Review-ready goal (waiting_change_review without policy is not advanced).
9. Missing start evidence (unparseable / missing run_id increments unavailable).
10. Corrupt evidence (poisoned record advances cursor safely).
11. Deadline boundary (exact boundary semantics, deadline > clock evaluated).
12. Repeated tick idempotency (consecutive ticks do not duplicate rounds).
13. Concurrent supervisors (dual instances operate safely without duplicate advance).
14. Supervisor-versus-controller cancellation (cancellation stops advance).
15. Supervisor-versus-completion race (completed turn handled cleanly).
16. Transaction rollback (adapter error during advance preserves canonical state).
17. Restart after interruption (reopened store inspects uncompleted work from cursor 0).
18. SQLite thread confinement (background thread with store_factory avoids ProgrammingError).
19. Graceful shutdown (close stops thread, joins within timeout, closed=True).
20. No source mutation (workspace files untouched before, during, and after supervision).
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
from unittest.mock import patch

from jarvis_core import Core
from skyra_coding_service.canonical import encode
from skyra_coding_service.errors import Conflict as LocalConflict, Denied as LocalDenied
from skyra_coding_service.goal_plan import propose
from skyra_coding_service.goal_runs import (
    GoalRuns,
    digest,
    text_digest,
    ROUNDS,
    CALLS,
    SECONDS,
)
from skyra_coding_service.goal_supervisor import GoalSupervisor, install_goal_supervisor
from skyra_coding_service.project_chat import ProjectConversation
from skyra_coding_service.store import CodingStore, SCHEMA_VERSION
from skyra_coding_service.workspaces import _directory


def make_test_plan():
    return {
        "objective": "Supervision test plan",
        "steps": [
            "Step 1: Check inputs",
            "Step 2: Execute task",
            "Step 3: Verify results",
        ],
        "acceptance": ["All tests pass"],
        "assumptions": [],
        "questions": [],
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

    def finish(self, turn, reply="Inspected and findings ready.", tool_action="read", proposal_id=None):
        data = self.store.model_turn("owner", turn)
        if data["state"] == "planned":
            self.store.start_model_turn("owner", turn)
        self.store.complete_model_turn(
            "owner", turn, reply=reply, response_payload={"reply": reply}
        )
        if tool_action:
            if tool_action == "change":
                result_val = {
                    "kind": "coding.investigation_result",
                    "turn_id": turn,
                    "action": "change",
                    "result": {
                        "proposal_id": proposal_id or ("p" * 32),
                        "state": "proposed",
                    },
                }
            else:
                result_val = {
                    "kind": "coding.investigation_result",
                    "turn_id": turn,
                    "action": tool_action,
                    "result": {"content": "sample content"},
                }
            self.store.append_message(
                "owner",
                data["conversation"],
                "tool",
                encode(result_val),
                f"tool-result-{turn}",
            )
        self.jobs.discard(turn)
        return self.store.model_turn("owner", turn)


class TestGoalSupervisorStoreIntegration(unittest.TestCase):
    """Integration test suite for goal_supervisor.py with CodingStore Schema v6."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_coding.sqlite3")
        self.store = CodingStore(self.db_path)
        self.actor = "owner"
        self.caller = SimpleNamespace(
            actor=self.actor, role="controller", token_sha256="a" * 64
        )
        self.project_id = self.store.create_project(self.actor, "Supervisor Project")
        self.conv_id = self.store.create_conversation(self.actor, self.project_id)

        # Setup workspace
        self.ws_dir = os.path.join(self.temp_dir, "workspace")
        os.makedirs(self.ws_dir, exist_ok=True)
        self.sample_file = os.path.join(self.ws_dir, "app.py")
        self.initial_file_content = "# baseline app code\n"
        with open(self.sample_file, "w", encoding="utf-8") as f:
            f.write(self.initial_file_content)

        _, self.ws_identity = _directory(self.ws_dir)
        self.store.register_workspace(
            self.actor, self.project_id, self.ws_dir, encode(self.ws_identity)
        )

        # Provider and runtime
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

        # Seed plan and start a goal run
        self.turn_id, self.goal_plan = self._seed_goal_plan()

    def tearDown(self):
        self.store.close()

    def _seed_goal_plan(self, suffix="seed", conv_id=None):
        target_conv = conv_id or self.conv_id
        user_msg = f"Plan feature investigation {suffix}"
        user_msg_id = self.store.append_message(
            self.actor, target_conv, "user", user_msg, f"req-{suffix}-user"
        )
        turn_context = {
            "workspace_identity": encode(self.ws_identity),
            "mode": "plan",
            "request": user_msg,
        }
        turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=target_conv,
            content=user_msg,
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
        plan_dict = make_test_plan()
        plan_data = {
            "objective": plan_dict["objective"],
            "steps": plan_dict["steps"],
            "acceptance": plan_dict["acceptance"],
            "assumptions": plan_dict["assumptions"],
            "questions": plan_dict["questions"],
        }
        result_plan = {
            "kind": "coding.investigation_result",
            "action": "plan",
            "turn_id": turn_id,
            "round": 1,
            "result": {
                **propose(
                    {"id": turn_id, "user_message": user_msg_id}, 1, plan_data
                ),
                "goal_id": turn_id,
                "user_message_id": user_msg_id,
            },
        }
        self.store.append_message(
            self.actor,
            target_conv,
            "tool",
            encode(result_plan),
            f"plan-tool-{suffix}",
        )
        return turn_id, result_plan

    def _start_goal_run(self, suffix="1", req_id=None):
        request_id = req_id or hashlib.md5(f"req-{suffix}".encode()).hexdigest()
        review = self.manager.review(
            self.store, self.caller, self.conv_id, self.turn_id, "catalogue_test"
        )
        return self.manager.confirm(
            self.store,
            self.caller,
            self.conv_id,
            self.turn_id,
            "catalogue_test",
            review["sha256"],
            request_id,
            allow_model_calls=True,
            resource=f"resource-{suffix}",
        )

    # 1. Explicit Test-Only Injection
    def test_01_explicit_test_only_injection(self):
        """Verify GoalSupervisor supports explicit store, store_factory, and manager.store."""
        # A: explicit store parameter
        sup_a = GoalSupervisor(self.manager, ["owner"], store=self.store)
        self.assertIs(sup_a.store, self.store)
        sup_a.tick()

        # B: explicit store_factory parameter
        sup_b = GoalSupervisor(
            self.manager, ["owner"], store_factory=lambda: CodingStore(self.db_path)
        )
        self.assertTrue(callable(sup_b.store_factory))
        sup_b.tick()

        # C: inferred from manager.store
        sup_c = GoalSupervisor(self.manager, ["owner"])
        self.assertIs(sup_c.store, self.store)
        sup_c.tick()

    # 2. Legacy Core Default Preservation
    def test_02_legacy_default_preservation(self):
        """Verify supervisor operates against legacy Core when store is None and database is path."""
        legacy_path = os.path.join(self.temp_dir, "legacy_core.sqlite3")
        with closing(Core(legacy_path)) as core:
            core.create_project(self.actor, "Legacy Project")
        mock_mgr = SimpleNamespace(database=legacy_path)
        sup = GoalSupervisor(mock_mgr, ["owner"])
        # Runs tick against legacy Core without error
        sup.tick()
        self.assertEqual(0, sup.diagnostics()["examined"])

    # 3. One Valid Active Goal
    def test_03_one_valid_active_goal(self):
        """Verify supervisor discovers ready_to_continue run and advances it to running."""
        run = self._start_goal_run(suffix="active")
        # Finish first round to make state 'ready_to_continue'
        self.dispatch.finish(run["turn_id"])
        status = self.manager.status(self.store, self.actor, self.conv_id, run["run_id"])
        self.assertEqual("ready_to_continue", status["state"])

        supervisor = GoalSupervisor(self.manager, ["owner"], store=self.store)
        supervisor.tick()

        # Goal is recovered and advanced to round 2
        diag = supervisor.diagnostics()
        self.assertEqual(1, diag["examined"])
        self.assertEqual(1, diag["recovered"])
        updated = self.manager.status(self.store, self.actor, self.conv_id, run["run_id"])
        self.assertEqual("running", updated["state"])
        self.assertEqual(2, updated["rounds_reserved"])

    # 4. No Eligible Goal
    def test_04_no_eligible_goal(self):
        """Verify tick resets cursor and does not recover when no goals exist."""
        supervisor = GoalSupervisor(self.manager, ["owner"], store=self.store)
        supervisor.tick()
        diag = supervisor.diagnostics()
        self.assertEqual(0, diag["examined"])
        self.assertEqual(0, diag["recovered"])
        self.assertEqual(0, supervisor.cursor)

    # 5. Expired Goal
    def test_05_expired_goal(self):
        """Verify goal with deadline <= clock is discovered, processed, and not recovered."""
        run = self._start_goal_run(suffix="expired")
        self.dispatch.finish(run["turn_id"])

        # Patch clock to exceed deadline
        clock_past = lambda: run["deadline"] + 10
        supervisor = GoalSupervisor(
            self.manager,
            ["owner"],
            store_factory=lambda: CodingStore(self.db_path, clock=clock_past),
        )
        supervisor.tick()
        self.assertEqual(1, supervisor.diagnostics()["examined"])
        self.assertEqual(0, supervisor.diagnostics()["recovered"])

        # Run is now ready_for_review and resource released
        stored_run = self.store.get_goal_run(self.actor, run["run_id"])
        self.assertEqual("ready_for_review", stored_run["state"])
        active = self.store.get_active_goal_run(self.actor, self.project_id, stored_run["resource"])
        self.assertIsNone(active)

        # Second tick: already terminal, not examined again
        supervisor.tick()
        self.assertEqual(1, supervisor.diagnostics()["examined"])

    # 6. Completed Goal
    def test_06_completed_goal(self):
        """Verify terminal budget_limited run is not recovered by supervisor."""
        run = self._start_goal_run(suffix="complete")
        supervisor = GoalSupervisor(self.manager, ["owner"], store=self.store)
        for _ in range(3):
            status = self.manager.status(self.store, self.actor, self.conv_id, run["run_id"])
            if status["turn_id"]:
                self.dispatch.finish(status["turn_id"])
            supervisor.tick()
            supervisor.tick()

        final = self.manager.status(self.store, self.actor, self.conv_id, run["run_id"])
        self.assertEqual("budget_limited", final["state"])

        # Subsequent tick does not recover
        recovered_before = supervisor.diagnostics()["recovered"]
        supervisor.tick()
        self.assertEqual(recovered_before, supervisor.diagnostics()["recovered"])

    # 7. Cancelled Goal
    def test_07_cancelled_goal(self):
        """Verify stopped / cancelled goal is not recovered."""
        run = self._start_goal_run(suffix="cancel")
        self.manager.control(
            self.store, self.caller, self.conv_id, run["run_id"], "stop", "1" * 32
        )
        status = self.manager.status(self.store, self.actor, self.conv_id, run["run_id"])
        self.assertEqual("stopped", status["state"])

        supervisor = GoalSupervisor(self.manager, ["owner"], store=self.store)
        supervisor.tick()
        self.assertEqual(0, supervisor.diagnostics()["recovered"])

    # 8. Review-Ready Goal
    def test_08_review_ready_goal(self):
        """Verify waiting_change_review without policy is not advanced."""
        run = self._start_goal_run(suffix="review_ready")
        self.dispatch.finish(run["turn_id"], tool_action="change", proposal_id="p" * 32)
        status = self.manager.status(self.store, self.actor, self.conv_id, run["run_id"])
        self.assertEqual("waiting_change_review", status["state"])
        supervisor = GoalSupervisor(self.manager, ["owner"], store=self.store)
        supervisor.tick()
        self.assertEqual(0, supervisor.diagnostics()["recovered"])

    # 9. Missing Start Evidence
    def test_09_missing_start_evidence(self):
        """Verify candidate with corrupted/missing run_id increments unavailable count."""
        # Inject malformed goal_started tool message
        bad_payload = {"kind": "coding.goal_started", "run_id": "bad_id", "deadline": self.store.clock() + 600}
        self.store.append_message(
            self.actor, self.conv_id, "tool", encode(bad_payload), "poison-start"
        )
        supervisor = GoalSupervisor(self.manager, ["owner"], store=self.store)
        supervisor.tick()
        self.assertGreaterEqual(supervisor.diagnostics()["unavailable"], 1)

    # 10. Corrupt Evidence
    def test_10_corrupt_evidence(self):
        """Verify supervisor cursor advances past poisoned records safely."""
        bad_payload = {"kind": "coding.goal_started", "run_id": "0" * 32, "deadline": self.store.clock() + 600}
        self.store.append_message(
            self.actor, self.conv_id, "tool", encode(bad_payload), "poison-1"
        )
        run = self._start_goal_run(suffix="after_poison")
        self.dispatch.finish(run["turn_id"])

        supervisor = GoalSupervisor(self.manager, ["owner"], store=self.store, batch=1)
        # First tick examines poison
        supervisor.tick()
        self.assertEqual(1, supervisor.diagnostics()["examined"])
        self.assertEqual(0, supervisor.diagnostics()["recovered"])

        # Second tick rotates past poison to legitimate run
        supervisor.tick()
        self.assertGreaterEqual(supervisor.diagnostics()["recovered"], 1)

    # 11. Deadline Boundary
    def test_11_deadline_boundary(self):
        """Verify candidate query evaluates boundary: clock == deadline expires, clock < deadline advances."""
        run = self._start_goal_run(suffix="boundary")
        self.dispatch.finish(run["turn_id"])

        # Exact boundary: clock == deadline (expired, processed unattended, recovered == 0)
        supervisor_at = GoalSupervisor(
            self.manager,
            ["owner"],
            store_factory=lambda: CodingStore(self.db_path, clock=lambda: run["deadline"]),
        )
        supervisor_at.tick()
        self.assertEqual(1, supervisor_at.diagnostics()["examined"])
        self.assertEqual(0, supervisor_at.diagnostics()["recovered"])

        # Reopen run for before boundary test with fresh turn
        turn2, _ = self._seed_goal_plan("b2")
        rev2 = self.manager.review(self.store, self.caller, self.conv_id, turn2, "catalogue_test")
        run_before = self.manager.confirm(
            self.store,
            self.caller,
            self.conv_id,
            turn2,
            "catalogue_test",
            rev2["sha256"],
            "b" * 32,
            allow_model_calls=True,
            resource="res-b2",
        )
        self.dispatch.finish(run_before["turn_id"])

        # Before boundary: clock < deadline (active, advanced, recovered == 1)
        supervisor_before = GoalSupervisor(
            self.manager,
            ["owner"],
            store_factory=lambda: CodingStore(self.db_path, clock=lambda: run_before["deadline"] - 1),
        )
        supervisor_before.tick()
        self.assertEqual(1, supervisor_before.diagnostics()["examined"])
        self.assertEqual(1, supervisor_before.diagnostics()["recovered"])

    # 12. Repeated Tick Idempotency
    def test_12_repeated_tick_idempotency(self):
        """Verify repeated consecutive ticks do not duplicate rounds or dispatches."""
        run = self._start_goal_run(suffix="idempotent")
        self.dispatch.finish(run["turn_id"])
        supervisor = GoalSupervisor(self.manager, ["owner"], store=self.store)

        # First tick recovers round 2
        supervisor.tick()
        status1 = self.manager.status(self.store, self.actor, self.conv_id, run["run_id"])
        self.assertEqual(2, status1["rounds_reserved"])

        # Second and third tick do nothing because round 2 is already running
        supervisor.tick()
        supervisor.tick()
        status2 = self.manager.status(self.store, self.actor, self.conv_id, run["run_id"])
        self.assertEqual(2, status2["rounds_reserved"])
        self.assertEqual(status1["turn_id"], status2["turn_id"])

    # 13. Concurrent Supervisors
    def test_13_concurrent_supervisors(self):
        """Verify two supervisor instances operate safely without duplicate round advancement."""
        run = self._start_goal_run(suffix="concurrent")
        self.dispatch.finish(run["turn_id"])

        sup1 = GoalSupervisor(
            self.manager, ["owner"], store_factory=lambda: CodingStore(self.db_path)
        )
        sup2 = GoalSupervisor(
            self.manager, ["owner"], store_factory=lambda: CodingStore(self.db_path)
        )

        sup1.tick()
        sup2.tick()

        status = self.manager.status(self.store, self.actor, self.conv_id, run["run_id"])
        self.assertEqual(2, status["rounds_reserved"])
        self.assertEqual(1, sup1.diagnostics()["recovered"] + sup2.diagnostics()["recovered"])

    # 14. Supervisor-Versus-Controller Cancellation
    def test_14_supervisor_vs_controller_cancellation(self):
        """Verify controller cancellation stops supervisor from dispatching next round."""
        run = self._start_goal_run(suffix="cancel_race")
        self.dispatch.finish(run["turn_id"])

        # Controller stops the run
        self.manager.control(
            self.store, self.caller, self.conv_id, run["run_id"], "stop", "2" * 32
        )

        supervisor = GoalSupervisor(self.manager, ["owner"], store=self.store)
        supervisor.tick()

        status = self.manager.status(self.store, self.actor, self.conv_id, run["run_id"])
        self.assertEqual("stopped", status["state"])
        self.assertEqual(1, status["rounds_reserved"])

    # 15. Supervisor-Versus-Completion Race
    def test_15_supervisor_vs_completion_race(self):
        """Verify completing turn concurrent with tick transitions cleanly."""
        run = self._start_goal_run(suffix="comp_race")
        supervisor = GoalSupervisor(self.manager, ["owner"], store=self.store)

        # Before finish: status is running
        supervisor.tick()
        self.assertEqual(0, supervisor.diagnostics()["recovered"])

        # Finish turn
        self.dispatch.finish(run["turn_id"])
        supervisor.tick()
        supervisor.tick()
        self.assertEqual(1, supervisor.diagnostics()["recovered"])

    # 16. Transaction Rollback
    def test_16_transaction_rollback(self):
        """Verify adapter error during advance preserves canonical state and increments unavailable."""
        run = self._start_goal_run(suffix="rollback")
        self.dispatch.finish(run["turn_id"])

        supervisor = GoalSupervisor(self.manager, ["owner"], store=self.store)
        with patch.object(self.manager, "advance", side_effect=RuntimeError("Simulated advance failure")):
            supervisor.tick()

        self.assertEqual(1, supervisor.diagnostics()["unavailable"])
        status = self.manager.status(self.store, self.actor, self.conv_id, run["run_id"])
        # State remains ready_to_continue without corruption
        self.assertEqual("ready_to_continue", status["state"])

    # 17. Restart After Interruption
    def test_17_restart_after_interruption(self):
        """Verify reopened store supervisor resumes and inspects uncompleted work."""
        run = self._start_goal_run(suffix="restart")
        self.dispatch.finish(run["turn_id"])

        # Close store
        self.store.close()
        reopened = CodingStore(self.db_path)
        try:
            mgr = GoalRuns(self.db_path, self.runtime, self.dispatch, store=reopened)
            supervisor = GoalSupervisor(mgr, ["owner"], store=reopened)
            supervisor.tick()
            self.assertEqual(1, supervisor.diagnostics()["recovered"])
            status = mgr.status(reopened, self.actor, self.conv_id, run["run_id"])
            self.assertEqual("running", status["state"])
            self.assertEqual(2, status["rounds_reserved"])
        finally:
            reopened.close()

    # 18. SQLite Thread Confinement
    def test_18_sqlite_thread_confinement(self):
        """Verify background supervisor thread operates safely without SQLite thread errors."""
        run = self._start_goal_run(suffix="threads")
        self.dispatch.finish(run["turn_id"])

        supervisor = GoalSupervisor(
            self.manager,
            ["owner"],
            interval=0.1,
            store_factory=lambda: CodingStore(self.db_path),
        )
        supervisor.start()
        try:
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                if supervisor.diagnostics()["recovered"] >= 1:
                    break
                time.sleep(0.05)
            self.assertGreaterEqual(supervisor.diagnostics()["recovered"], 1)
        finally:
            supervisor.close()

    # 19. Graceful Shutdown
    def test_19_graceful_shutdown(self):
        """Verify close() sets stop, joins thread within timeout, closed=True."""
        supervisor = GoalSupervisor(
            self.manager,
            ["owner"],
            interval=0.1,
            store_factory=lambda: CodingStore(self.db_path),
        )
        supervisor.start()
        self.assertTrue(supervisor.thread.is_alive())
        supervisor.close()
        self.assertFalse(supervisor.thread.is_alive())
        self.assertTrue(supervisor.diagnostics()["closed"])
        self.assertFalse(supervisor.diagnostics()["draining"])

    # 20. Zero Source Mutation
    def test_20_zero_source_mutation(self):
        """Verify workspace files remain completely untouched before, during, and after supervision."""
        before = Path(self.sample_file).read_text(encoding="utf-8")
        self.assertEqual(self.initial_file_content, before)

        run = self._start_goal_run(suffix="nomutate")
        self.dispatch.finish(run["turn_id"])
        supervisor = GoalSupervisor(self.manager, ["owner"], store=self.store)
        supervisor.tick()

        after = Path(self.sample_file).read_text(encoding="utf-8")
        self.assertEqual(before, after)
        status = self.manager.status(self.store, self.actor, self.conv_id, run["run_id"])
        self.assertFalse(status["source_writes"])

    # 21. Supervisor Construction Does Not Mutate Schema
    def test_21_supervisor_construction_does_not_mutate_schema(self):
        """Verify GoalSupervisor.__init__ and tick do not mutate sqlite_master or PRAGMA schema_version."""
        schema_version_before = self.store.db.execute("PRAGMA schema_version").fetchone()[0]
        tables_and_indexes_before = set(
            row[0]
            for row in self.store.db.execute(
                "SELECT type || ':' || name FROM sqlite_master"
            ).fetchall()
        )

        supervisor = GoalSupervisor(self.manager, ["owner"], store=self.store)
        supervisor.tick()

        schema_version_after = self.store.db.execute("PRAGMA schema_version").fetchone()[0]
        tables_and_indexes_after = set(
            row[0]
            for row in self.store.db.execute(
                "SELECT type || ':' || name FROM sqlite_master"
            ).fetchall()
        )

        self.assertEqual(schema_version_before, schema_version_after)
        self.assertEqual(tables_and_indexes_before, tables_and_indexes_after)
        self.assertNotIn("index:skyra_goal_supervision_candidates", tables_and_indexes_after)

    # 22. Candidate Query Works With and Without Optional Partial Index
    def test_22_candidate_query_with_and_without_optional_index(self):
        """Verify candidate query operates efficiently with or without skyra_goal_supervision_candidates."""
        from skyra_coding_service.goal_supervisor import _CANDIDATES_SQL
        run = self._start_goal_run(suffix="query_plan")
        self.dispatch.finish(run["turn_id"])

        # Case A: Without optional partial index -> uses INTEGER PRIMARY KEY
        plan_a = self.store.db.execute(
            "EXPLAIN QUERY PLAN " + _CANDIDATES_SQL,
            (0, json.dumps(["owner"]), self.store.clock(), 16),
        ).fetchall()
        detail_a = " ".join(str(row["detail"]) for row in plan_a)
        self.assertIn("INTEGER PRIMARY KEY", detail_a)
        self.assertNotIn("skyra_goal_supervision_candidates", detail_a)

        # Tick works cleanly without index
        supervisor_a = GoalSupervisor(self.manager, ["owner"], store=self.store)
        supervisor_a.tick()
        self.assertEqual(1, supervisor_a.diagnostics()["recovered"])

        # Case B: Pre-existing partial index -> query planner uses it automatically
        self.store.db.execute(
            """CREATE INDEX IF NOT EXISTS skyra_goal_supervision_candidates ON messages(id)
            WHERE role='tool' AND length(content)<=16000
            AND CASE WHEN json_valid(content) THEN json_extract(content,'$.kind')='coding.goal_started' ELSE 0 END"""
        )
        plan_b = self.store.db.execute(
            "EXPLAIN QUERY PLAN " + _CANDIDATES_SQL,
            (0, json.dumps(["owner"]), self.store.clock(), 16),
        ).fetchall()
        detail_b = " ".join(str(row["detail"]) for row in plan_b)
        self.assertIn("skyra_goal_supervision_candidates", detail_b)

    # 23. Manager Configuration Never Mutated
    def test_23_manager_configuration_never_mutated(self):
        """Verify GoalSupervisor never alters manager.store or manager.store_factory."""
        mock_mgr = SimpleNamespace(
            database=self.db_path,
            store=None,
            store_factory=None,
        )
        factory = lambda: CodingStore(self.db_path)
        sup = GoalSupervisor(mock_mgr, ["owner"], store=self.store, store_factory=factory)
        self.assertIsNone(mock_mgr.store)
        self.assertIsNone(mock_mgr.store_factory)

    # 24. Wrong-Thread In-Memory Store Rejection
    def test_24_wrong_thread_in_memory_store_rejection(self):
        """Verify caller-owned in-memory store cannot be accessed from worker thread without store_factory."""
        mem_store = CodingStore(":memory:")
        try:
            sup = GoalSupervisor(self.manager, ["owner"], store=mem_store)
            err_box = []

            def worker():
                try:
                    with sup._core_scope():
                        pass
                except Exception as exc:
                    err_box.append(exc)

            th = threading.Thread(target=worker)
            th.start()
            th.join()
            self.assertEqual(1, len(err_box))
            self.assertIsInstance(err_box[0], RuntimeError)
            self.assertIn("in-memory", str(err_box[0]))
        finally:
            mem_store.close()

    # 25. Store Factory Lifecycle and Ownership Validation
    def test_25_store_factory_lifecycle_and_validation(self):
        """Verify store factory lifecycle, validation, and deterministic closure."""
        # A: Factory returns store, closed deterministically
        stores_created = []

        def good_factory():
            s = CodingStore(self.db_path)
            stores_created.append(s)
            return s

        sup_good = GoalSupervisor(self.manager, ["owner"], store_factory=good_factory)
        with sup_good._core_scope() as c:
            self.assertFalse(c._closed)
        self.assertEqual(1, len(stores_created))
        self.assertTrue(stores_created[0]._closed)

        # B: Caller-owned store is NOT closed by supervisor
        self.assertFalse(self.store._closed)
        sup_caller = GoalSupervisor(self.manager, ["owner"], store=self.store)
        with sup_caller._core_scope() as c:
            self.assertIs(c, self.store)
        self.assertFalse(self.store._closed)

        # C: Factory returns None
        sup_none = GoalSupervisor(self.manager, ["owner"], store_factory=lambda: None)
        with self.assertRaises(RuntimeError) as cm:
            with sup_none._core_scope():
                pass
        self.assertIn("None", str(cm.exception))

        # D: Factory returns wrong type
        sup_bad_type = GoalSupervisor(self.manager, ["owner"], store_factory=lambda: "not_a_store")
        with self.assertRaises(TypeError):
            with sup_bad_type._core_scope():
                pass

        # E: Factory returns already-closed store
        closed_store = CodingStore(self.db_path)
        closed_store.close()
        sup_closed = GoalSupervisor(self.manager, ["owner"], store_factory=lambda: closed_store)
        with self.assertRaises(RuntimeError) as cm:
            with sup_closed._core_scope():
                pass
        self.assertIn("already-closed", str(cm.exception))

        # F: Factory returns store owned by different thread
        foreign_store = CodingStore(self.db_path)
        foreign_store._thread_id = threading.get_ident() + 99999
        try:
            sup_foreign = GoalSupervisor(self.manager, ["owner"], store_factory=lambda: foreign_store)
            with self.assertRaises(RuntimeError) as cm:
                with sup_foreign._core_scope():
                    pass
            self.assertIn("different thread", str(cm.exception))
        finally:
            foreign_store.close()

    # 26. Expired Run Handling and Active Resource Release
    def test_26_expired_run_handling_and_resource_release(self):
        """Verify expired run discovered unattended by supervisor; transitions to ready_for_review and releases lock."""
        run = self._start_goal_run(suffix="expired_release")
        self.dispatch.finish(run["turn_id"])

        # Clock past deadline: supervisor discovers expired run unattended
        clock_past = lambda: run["deadline"] + 10
        sup = GoalSupervisor(
            self.manager, ["owner"], store_factory=lambda: CodingStore(self.db_path, clock=clock_past)
        )
        sup.tick()
        self.assertEqual(1, sup.diagnostics()["examined"])
        self.assertEqual(0, sup.diagnostics()["recovered"])

        # Run transitioned to ready_for_review and resource lock released unattended
        db_run = self.store.get_goal_run(self.actor, run["run_id"])
        self.assertEqual("ready_for_review", db_run["state"])
        self.assertIsNone(self.store.get_active_goal_run(self.actor, self.project_id, "resource-expired_release"))

        # Admitting a new goal on the released resource now succeeds immediately
        turn_new, _ = self._seed_goal_plan("new_on_same_res")
        rev_new = self.manager.review(self.store, self.caller, self.conv_id, turn_new, "catalogue_test")
        new_run = self.manager.confirm(
            self.store,
            self.caller,
            self.conv_id,
            turn_new,
            "catalogue_test",
            rev_new["sha256"],
            "c" * 32,
            allow_model_calls=True,
            resource="resource-expired_release",
        )
        self.assertEqual("running", new_run["state"])

    # 30. Shared Persistence Authority Validation
    def test_30_shared_persistence_authority_validation(self):
        """Verify supervisor detects mismatched database authority and raises sanitized ValueError."""
        alt_db = os.path.join(self.temp_dir, "mismatched.sqlite3")
        alt_store = CodingStore(alt_db)
        try:
            sup = GoalSupervisor(self.manager, ["owner"], store=alt_store)
            with self.assertRaises(ValueError) as ctx:
                sup.tick()
            self.assertEqual("Mismatched CodingStore persistence authority", str(ctx.exception))
            self.assertNotIn(alt_db, str(ctx.exception))
            self.assertNotIn(self.db_path, str(ctx.exception))
        finally:
            alt_store.close()

    # 31. Equivalent File-Backed Database Identity Acceptance
    def test_31_equivalent_file_backed_database_identity_acceptance(self):
        """Verify supervisor accepts equivalent paths resolving to the same physical SQLite file."""
        equivalent_path = os.path.join(self.temp_dir, ".", "test_coding.sqlite3")
        eq_store = CodingStore(equivalent_path)
        try:
            sup = GoalSupervisor(self.manager, ["owner"], store=eq_store)
            sup.tick()
            # Runs cleanly without raising authority mismatch
            self.assertEqual(0, sup.diagnostics()["unavailable"])
        finally:
            eq_store.close()

    # 32. Unattended Active Turn Interruption on Expiration
    def test_32_unattended_active_turn_interruption_on_expiration(self):
        """Verify active planned/generating turn is interrupted when supervisor processes expiration."""
        run = self._start_goal_run(suffix="active_turn_exp")
        turn_id = run["turn_id"]
        # Turn is planned
        turn_data = self.store.model_turn(self.actor, turn_id)
        self.assertEqual("planned", turn_data["state"])

        # Tick supervisor with expired clock
        clock_past = lambda: run["deadline"] + 10
        sup = GoalSupervisor(
            self.manager, ["owner"], store_factory=lambda: CodingStore(self.db_path, clock=clock_past)
        )
        sup.tick()

        # Turn was automatically interrupted by supervisor during expiration handling
        updated_turn = self.store.model_turn(self.actor, turn_id)
        self.assertEqual("interrupted", updated_turn["state"])

        # Late completion callback is rejected
        with self.assertRaises(Exception):
            self.dispatch.finish(turn_id)

    # 27. Transient Database Locked Handling
    def test_27_transient_database_locked_handling(self):
        """Verify transient sqlite3.OperationalError increments unavailable without corrupting supervisor."""
        from unittest.mock import Mock
        from contextlib import contextmanager

        supervisor = GoalSupervisor(self.manager, ["owner"], store=self.store)
        mock_core = SimpleNamespace(
            db=SimpleNamespace(execute=Mock(side_effect=sqlite3.OperationalError("database is locked"))),
            clock=self.store.clock,
        )
        @contextmanager
        def locked_scope():
            yield mock_core

        with patch.object(supervisor, "_core_scope", side_effect=locked_scope):
            supervisor.tick()

        self.assertEqual(1, supervisor.diagnostics()["unavailable"])
        self.assertFalse(supervisor.lock.locked())
        # Subsequent clean tick proceeds normally
        supervisor.tick()
        self.assertEqual(1, supervisor.diagnostics()["unavailable"])

    # 28. Owner Acceptance Race
    def test_28_owner_acceptance_race(self):
        """Verify goal in owner_accepted terminal state is never recovered by supervisor."""
        run = self._start_goal_run(suffix="owner_acc")
        self.dispatch.finish(run["turn_id"])
        # Directly transition run to ready_for_review to simulate completed investigation
        self.store.transition_goal_run(self.actor, run["run_id"], target_state="ready_for_review")

        # Record owner acceptance outcome tool message
        outcome_payload = {
            "kind": "coding.goal_outcome",
            "run_id": run["run_id"],
            "request_id": "req-outcome",
            "review_sha256": "x" * 64,
            "owner_reviewed": True,
            "plan": {"goal_id": self.turn_id},
        }
        self.store.append_message(
            self.actor, self.conv_id, "tool", encode(outcome_payload), f"goal-outcome:{run['run_id']}"
        )

        supervisor = GoalSupervisor(self.manager, ["owner"], store=self.store)
        supervisor.tick()
        self.assertEqual(0, supervisor.diagnostics()["recovered"])

    # 29. Repeated Start and Close Idempotency
    def test_29_repeated_start_and_close(self):
        """Verify close is idempotent and repeated start raises ValueError."""
        supervisor = GoalSupervisor(
            self.manager,
            ["owner"],
            interval=0.1,
            store_factory=lambda: CodingStore(self.db_path),
        )
        supervisor.start()
        with self.assertRaises(ValueError):
            supervisor.start()

        # Multiple close calls succeed idempotently
        supervisor.close()
        supervisor.close()
        self.assertTrue(supervisor.diagnostics()["closed"])

        # Cannot restart closed supervisor
        with self.assertRaises(ValueError):
            supervisor.start()

    # 33. Malformed JSON JOIN Guard and Poison Cursor Handling
    def test_33_malformed_json_join_guard_and_poison_cursor(self):
        """Verify candidate query safely handles malformed JSON in messages without sqlite3.OperationalError."""
        # 1. Unparseable JSON tool message
        self.store.append_message(
            self.actor, self.conv_id, "tool", "{malformed json! not valid", "req-mal-json"
        )
        # 2. JSON array instead of object
        self.store.append_message(
            self.actor, self.conv_id, "tool", "[1, 2, 3]", "req-arr-json"
        )
        # 3. Missing run_id
        self.store.append_message(
            self.actor, self.conv_id, "tool", json.dumps({"kind": "coding.goal_started"}), "req-no-run"
        )
        # 4. Non-string run_id
        self.store.append_message(
            self.actor, self.conv_id, "tool", json.dumps({"kind": "coding.goal_started", "run_id": 99999}), "req-num-run"
        )
        # 5. Legitimate active run afterwards
        run = self._start_goal_run(suffix="after_malformed_batch")
        self.dispatch.finish(run["turn_id"])

        supervisor = GoalSupervisor(self.manager, ["owner"], store=self.store, batch=10)
        # Should not raise sqlite3.OperationalError: malformed JSON
        supervisor.tick()
        # Examined rows should include malformed ones and the legitimate run
        diag = supervisor.diagnostics()
        self.assertGreaterEqual(diag["examined"], 1)
        self.assertGreaterEqual(diag["recovered"], 1)

    # 34. Orphan Start Record Rejected Without Execution
    def test_34_orphan_start_record_rejected_without_execution(self):
        """Verify goal-started tool message without corresponding coding_runs record is rejected as unavailable."""
        orphan_run_id = "0" * 32
        orphan_payload = {
            "kind": "coding.goal_started",
            "run_id": orphan_run_id,
            "deadline": self.store.clock() + 3600,
        }
        self.store.append_message(
            self.actor, self.conv_id, "tool", json.dumps(orphan_payload), "req-orphan-start"
        )

        supervisor = GoalSupervisor(self.manager, ["owner"], store=self.store, batch=1)
        supervisor.tick()
        diag = supervisor.diagnostics()
        self.assertEqual(1, diag["examined"])
        self.assertEqual(0, diag["recovered"])
        self.assertGreaterEqual(diag["unavailable"], 1)

    # 35. Sanitized Persistence Authority Mismatch Privacy
    def test_35_sanitized_persistence_authority_mismatch_privacy(self):
        """Verify error message for mismatched database authority never exposes filesystem paths."""
        alt_db = os.path.join(self.temp_dir, "secret_private_dir", "db.sqlite3")
        os.makedirs(os.path.dirname(alt_db), exist_ok=True)
        alt_store = CodingStore(alt_db)
        try:
            sup = GoalSupervisor(self.manager, ["owner"], store=alt_store)
            with self.assertRaises(ValueError) as ctx:
                sup.tick()
            msg = str(ctx.exception)
            self.assertEqual("Mismatched CodingStore persistence authority", msg)
            self.assertNotIn("secret_private_dir", msg)
            self.assertNotIn("db.sqlite3", msg)
            self.assertNotIn(self.temp_dir, msg)
        finally:
            alt_store.close()

    # 36. Unresolvable Database Identity Rejection
    def test_36_unresolvable_database_identity_rejection(self):
        """Verify manager with no resolvable database identity fails deliberately instead of silently passing."""
        dummy_mgr = SimpleNamespace()
        sup = GoalSupervisor(dummy_mgr, ["owner"], store=self.store)
        with self.assertRaises(ValueError) as ctx:
            sup.tick()
        self.assertIn("Cannot verify persistence authority", str(ctx.exception))

    # 37. Preemptive In-Flight Turn Interruption Before Lock Release
    def test_37_preemptive_in_flight_turn_interruption_before_lock_release(self):
        """Verify active model turn is interrupted proactively when deadline expires."""
        run = self._start_goal_run(suffix="preemptive_interruption")
        turn_id = run["turn_id"]
        self.assertEqual("planned", self.store.model_turn(self.actor, turn_id)["state"])

        clock_past = lambda: run["deadline"] + 10.0
        sup = GoalSupervisor(
            self.manager, ["owner"], store_factory=lambda: CodingStore(self.db_path, clock=clock_past)
        )
        sup.tick()

        # Turn is interrupted and run is ready_for_review
        self.assertEqual("interrupted", self.store.model_turn(self.actor, turn_id)["state"])
        stored_run = self.store.get_goal_run(self.actor, run["run_id"])
        self.assertEqual("ready_for_review", stored_run["state"])
        self.assertIsNone(self.store.get_active_goal_run(self.actor, self.project_id, stored_run["resource"]))

    # 38. Interruption and Dispatcher Failure Retry and Lock Safety
    def test_38_interruption_and_dispatcher_failure_retry_and_lock_safety(self):
        """Verify dispatcher stop failure halts terminalization and retries safely on next tick without releasing lock."""
        run = self._start_goal_run(suffix="fail_stop_retry")
        turn_id = run["turn_id"]

        clock_past = lambda: run["deadline"] + 10.0
        # Mock dispatcher stop raising an unexpected exception
        orig_stop = self.manager.dispatcher.stop
        def broken_stop(*args, **kwargs):
            raise RuntimeError("Dispatcher hardware connection lost")
        self.manager.dispatcher.stop = broken_stop

        try:
            sup = GoalSupervisor(
                self.manager, ["owner"], store_factory=lambda: CodingStore(self.db_path, clock=clock_past)
            )
            # Supervisor tick encounters dispatcher failure
            sup.tick()
            self.assertGreaterEqual(sup.diagnostics()["unavailable"], 1)

            # P0 Invariant: Goal run must NOT be transitioned to ready_for_review, and lock must NOT be released!
            stored_run = self.store.get_goal_run(self.actor, run["run_id"])
            self.assertEqual("running", stored_run["state"])
            self.assertIsNotNone(self.store.get_active_goal_run(self.actor, self.project_id, stored_run["resource"]))

            # Now restore normal dispatcher behavior
            self.manager.dispatcher.stop = orig_stop

            # Subsequent tick retries and cleanly completes terminalization
            sup.tick()
            if sup.cursor == 0:
                sup.tick()
            stored_run_after = self.store.get_goal_run(self.actor, run["run_id"])
            self.assertEqual("ready_for_review", stored_run_after["state"])
            self.assertIsNone(self.store.get_active_goal_run(self.actor, self.project_id, stored_run_after["resource"]))
        finally:
            self.manager.dispatcher.stop = orig_stop

    # 39. Unrelated Chat Turn Unaffected by Goal Expiration
    def test_39_unrelated_chat_turn_unaffected_by_goal_expiration(self):
        """Verify ordinary chat turn in the same conversation is never interrupted when a goal expires."""
        run = self._start_goal_run(suffix="chat_turn_iso")
        goal_turn_id = run["turn_id"]
        # Goal turn completes its round
        self.dispatch.finish(goal_turn_id)

        # Create an independent ordinary chat turn in the same conversation
        chat_user_msg = self.store.append_message(
            self.actor, self.conv_id, "user", "Normal chat question", "req-chat-user"
        )
        chat_turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conv_id,
            content="Normal chat question",
            mode="chat",
            provider="fixture",
            model="catalogue_test_model",
            request_id="chat-turn-independent",
            digest=hashlib.sha256(b"chat-turn").hexdigest(),
            context={"workspace_identity": encode(self.ws_identity)},
            user_message=chat_user_msg,
        )
        self.assertEqual("planned", self.store.model_turn(self.actor, chat_turn_id)["state"])

        clock_past = lambda: run["deadline"] + 10.0
        sup = GoalSupervisor(
            self.manager, ["owner"], store_factory=lambda: CodingStore(self.db_path, clock=clock_past)
        )
        sup.tick()

        # Goal is transitioned to ready_for_review
        stored_run = self.store.get_goal_run(self.actor, run["run_id"])
        self.assertEqual("ready_for_review", stored_run["state"])
        # Unrelated ordinary chat turn MUST REMAIN PLANNED (NOT INTERRUPTED!)
        self.assertEqual("planned", self.store.model_turn(self.actor, chat_turn_id)["state"])

    # 40. Unrelated Plan Turn Unaffected by Goal Expiration
    def test_40_unrelated_plan_turn_unaffected_by_goal_expiration(self):
        """Verify planning turn in the same conversation is never interrupted when a goal expires."""
        run = self._start_goal_run(suffix="plan_turn_iso")
        goal_turn_id = run["turn_id"]
        # Goal turn completes its round
        self.dispatch.finish(goal_turn_id)

        # Create an independent planning turn in the same conversation
        plan_user_msg = self.store.append_message(
            self.actor, self.conv_id, "user", "Propose new feature", "req-new-plan"
        )
        plan_turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conv_id,
            content="Propose new feature",
            mode="plan",
            provider="fixture",
            model="catalogue_test_model",
            request_id="plan-turn-independent",
            digest=hashlib.sha256(b"plan-turn").hexdigest(),
            context={"mode": "plan", "workspace_identity": encode(self.ws_identity)},
            user_message=plan_user_msg,
        )
        self.assertEqual("planned", self.store.model_turn(self.actor, plan_turn_id)["state"])

        clock_past = lambda: run["deadline"] + 10.0
        sup = GoalSupervisor(
            self.manager, ["owner"], store_factory=lambda: CodingStore(self.db_path, clock=clock_past)
        )
        sup.tick()

        # Goal transitioned; planning turn UNTOUCHED
        stored_run = self.store.get_goal_run(self.actor, run["run_id"])
        self.assertEqual("ready_for_review", stored_run["state"])
        self.assertEqual("planned", self.store.model_turn(self.actor, plan_turn_id)["state"])

    # 41. Turn of Another Goal Unaffected
    def test_41_turn_of_another_goal_unaffected(self):
        """Verify expiring Goal A does not interrupt active turn belonging to unexpired Goal B."""
        orig_clock = self.store.clock
        try:
            # Goal A created with early clock (deadline = 1000 + 600 = 1600)
            self.store.clock = lambda: 1000.0
            run_a = self._start_goal_run(suffix="goal_a")
            turn_a = run_a["turn_id"]

            # Goal B created with later clock (deadline = 5000 + 600 = 5600)
            self.store.clock = lambda: 5000.0
            conv_b = self.store.create_conversation(self.actor, self.project_id)
            turn_b_plan, _ = self._seed_goal_plan("b_plan", conv_id=conv_b)
            rev_b = self.manager.review(self.store, self.caller, conv_b, turn_b_plan, "catalogue_test")
            run_b = self.manager.confirm(
                self.store,
                self.caller,
                conv_b,
                turn_b_plan,
                "catalogue_test",
                rev_b["sha256"],
                "b" * 32,
                allow_model_calls=True,
                resource="res-b-active",
            )
            turn_b = run_b["turn_id"]

            # Clock expires Goal A (deadline + 10 = 1610), but Goal B is far in future (5600)
            clock_past_a = lambda: 1610.0
            self.assertGreater(run_b["deadline"], 1610.0)

            sup = GoalSupervisor(
                self.manager, ["owner"], store_factory=lambda: CodingStore(self.db_path, clock=clock_past_a)
            )
            sup.tick()

            # Goal A interrupted, Goal B untouched
            self.assertEqual("interrupted", self.store.model_turn(self.actor, turn_a)["state"])
            self.assertEqual("planned", self.store.model_turn(self.actor, turn_b)["state"])
        finally:
            self.store.clock = orig_clock

    # 42. Forged Turn Association Receipt Rejected
    def test_42_forged_turn_association_receipt_rejected(self):
        """Verify forged goal_turn_started message pointing to ordinary turn does not cause interruption."""
        run = self._start_goal_run(suffix="forged_target")
        goal_turn_id = run["turn_id"]
        # Goal turn completes its round
        self.dispatch.finish(goal_turn_id)

        # Create ordinary chat turn
        u_msg = self.store.append_message(self.actor, self.conv_id, "user", "Hello", "req-u-forged")
        ordinary_turn = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conv_id,
            content="Hello",
            mode="chat",
            provider="fixture",
            model="catalogue_test_model",
            request_id="ordinary-req-id",
            digest=hashlib.sha256(b"ord").hexdigest(),
            context={"workspace_identity": encode(self.ws_identity)},
            user_message=u_msg,
        )

        # Append forged tool message trying to link ordinary_turn to run
        forged_tool = {
            "kind": "coding.goal_turn_started",
            "run_id": run["run_id"],
            "turn_id": ordinary_turn,
            "round": 99,
        }
        self.store.append_message(
            self.actor, self.conv_id, "tool", json.dumps(forged_tool), "req-forged-link"
        )

        clock_past = lambda: run["deadline"] + 10.0
        sup = GoalSupervisor(
            self.manager, ["owner"], store_factory=lambda: CodingStore(self.db_path, clock=clock_past)
        )
        sup.tick()

        # Goal is transitioned to ready_for_review
        stored_run = self.store.get_goal_run(self.actor, run["run_id"])
        self.assertEqual("ready_for_review", stored_run["state"])
        # Ordinary turn with forged tool receipt was NOT interrupted because its request_id and context do not match
        self.assertEqual("planned", self.store.model_turn(self.actor, ordinary_turn)["state"])

    # 43. Turn in Another Conversation Unaffected
    def test_43_turn_in_another_conversation_unaffected(self):
        """Verify turn in another conversation is never interrupted by goal expiration."""
        run = self._start_goal_run(suffix="other_conv_test")
        goal_turn_id = run["turn_id"]

        other_conv = self.store.create_conversation(self.actor, self.project_id)
        other_msg = self.store.append_message(self.actor, other_conv, "user", "Other convo", "req-other-u")
        other_turn = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=other_conv,
            content="Other convo",
            mode="chat",
            provider="fixture",
            model="catalogue_test_model",
            request_id="other-convo-req",
            digest=hashlib.sha256(b"other-convo").hexdigest(),
            context={"workspace_identity": encode(self.ws_identity)},
            user_message=other_msg,
        )

        clock_past = lambda: run["deadline"] + 10.0
        sup = GoalSupervisor(
            self.manager, ["owner"], store_factory=lambda: CodingStore(self.db_path, clock=clock_past)
        )
        sup.tick()

        self.assertEqual("interrupted", self.store.model_turn(self.actor, goal_turn_id)["state"])
        self.assertEqual("planned", self.store.model_turn(self.actor, other_turn)["state"])

    # 44. Durable Interruption Failure Retry and Lock Retained
    def test_44_durable_interruption_failure_retry_and_lock_retained(self):
        """Verify failure in interrupt_model_turn leaves goal running with lock retained and retries on next tick."""
        run = self._start_goal_run(suffix="fail_interrupt_retry")
        turn_id = run["turn_id"]

        clock_past = lambda: run["deadline"] + 10.0
        orig_interrupt = CodingStore.interrupt_model_turn

        fail_count = [0]
        def failing_interrupt(store_self, actor, tid):
            if fail_count[0] == 0:
                fail_count[0] += 1
                raise sqlite3.OperationalError("database is locked (simulated)")
            return orig_interrupt(store_self, actor, tid)

        CodingStore.interrupt_model_turn = failing_interrupt
        try:
            sup = GoalSupervisor(
                self.manager, ["owner"], store_factory=lambda: CodingStore(self.db_path, clock=clock_past)
            )
            # First tick fails on interrupt_model_turn
            sup.tick()
            self.assertGreaterEqual(sup.diagnostics()["unavailable"], 1)

            # P0 Invariant: Goal run is STILL running, active lock is STILL held!
            stored_run = self.store.get_goal_run(self.actor, run["run_id"])
            self.assertEqual("running", stored_run["state"])
            self.assertIsNotNone(self.store.get_active_goal_run(self.actor, self.project_id, stored_run["resource"]))

            # Subsequent tick retries and cleanly completes terminalization
            sup.tick()
            if sup.cursor == 0:
                sup.tick()
            stored_run_after = self.store.get_goal_run(self.actor, run["run_id"])
            self.assertEqual("ready_for_review", stored_run_after["state"])
            self.assertIsNone(self.store.get_active_goal_run(self.actor, self.project_id, stored_run_after["resource"]))
        finally:
            CodingStore.interrupt_model_turn = orig_interrupt


if __name__ == "__main__":
    unittest.main()
