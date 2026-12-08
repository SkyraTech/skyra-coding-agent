"""Unit tests for independent CodingStore Goal Run persistence (Schema v6 / C-04D-B).

Covers:
1. Schema v6 initialization and structural validation.
2. Atomic v5-to-v6 migration and rollback on failure.
3. Structural schema corruption tests and future version rejection (user_version = 7).
4. Project and conversation ownership enforcement.
5. Goal run creation, canonical plan normalization, and event emission.
6. Request-level idempotency and conflict barriers.
7. Active-resource uniqueness locking and release on terminalization.
8. Goal run lifecycle state machine, transitions, and invalid transition rejection.
9. Terminal state immutability and resurrection blocking.
10. Cancellation semantics (sticky cancellation and active sub-task handling).
11. Atomic progress and results updates with transaction rollback.
12. Multi-connection concurrent admission and transition races.
13. Restart persistence across fresh connection cycles.
14. Subprocess import isolation proving zero runtime dependency on Jarvis Core.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from skyra_coding_service.errors import Conflict, Denied
from skyra_coding_service.store import (
    CodingStore,
    SCHEMA_VERSION,
    VALID_GOAL_RUN_STATES,
    TERMINAL_GOAL_RUN_STATES,
    ACTIVE_GOAL_RUN_STATES,
    identifier,
)
from skyra_coding_service.store.coding_store import (
    SCHEMA_V1,
    MIGRATION_V2,
    MIGRATION_V3,
    MIGRATION_V4,
    MIGRATION_V5,
    MIGRATION_V6,
)


class TestGoalRunStore(unittest.TestCase):
    """Exhaustive test suite for CodingStore goal run persistence."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="test_goal_run_")
        self.db_path = os.path.join(self.temp_dir, "coding.sqlite3")
        self.store = CodingStore(self.db_path)
        self.actor = "alice"
        self.project_id = self.store.create_project(self.actor, "Project Alpha")
        self.conversation_id = self.store.create_conversation(self.actor, self.project_id)

    def tearDown(self):
        self.store.close()
        for f in os.listdir(self.temp_dir):
            try:
                os.remove(os.path.join(self.temp_dir, f))
            except OSError:
                pass
        try:
            os.rmdir(self.temp_dir)
        except OSError:
            pass

    # -------------------------------------------------------------------------
    # 1. Schema v6 Initialization & Structural Integrity
    # -------------------------------------------------------------------------

    def test_schema_v6_initialization_from_scratch(self):
        version = self.store.db.execute("PRAGMA user_version").fetchone()[0]
        self.assertGreaterEqual(version, 6)
        self.assertGreaterEqual(SCHEMA_VERSION, 6)

        tables = {
            r[0]
            for r in self.store.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        self.assertTrue(
            {
                "projects",
                "conversations",
                "messages",
                "events",
                "coding_workspaces",
                "coding_workspace_requests",
                "coding_chat_metadata",
                "coding_chat_requests",
                "model_turns",
                "chat_attachments",
                "coding_runs",
            }.issubset(tables)
        )

        # Inspect coding_runs columns
        cols = {
            r["name"]: (r["type"].upper(), r["pk"], r["notnull"], r["dflt_value"])
            for r in self.store.db.execute("PRAGMA table_info(coding_runs)").fetchall()
        }
        self.assertEqual(len(cols), 10)
        self.assertEqual(cols["id"], ("TEXT", 1, 0, None))
        self.assertEqual(cols["project"], ("TEXT", 0, 1, None))
        self.assertEqual(cols["resource"], ("TEXT", 0, 1, None))
        self.assertEqual(cols["plan"], ("TEXT", 0, 1, None))
        self.assertEqual(cols["owner"], ("TEXT", 0, 1, None))
        self.assertEqual(cols["state"], ("TEXT", 0, 1, None))
        self.assertEqual(cols["position"], ("INTEGER", 0, 1, "0"))
        self.assertEqual(cols["task"], ("TEXT", 0, 0, None))
        self.assertEqual(cols["results"], ("TEXT", 0, 1, "'[]'"))
        self.assertEqual(cols["request_id"], ("TEXT", 0, 0, None))

        # Inspect indexes
        indexes = {
            r["name"]: dict(r)
            for r in self.store.db.execute("PRAGMA index_list(coding_runs)").fetchall()
        }
        self.assertIn("coding_resource_active", indexes)
        self.assertEqual(indexes["coding_resource_active"]["unique"], 1)
        self.assertEqual(indexes["coding_resource_active"]["partial"], 1)

        self.assertIn("coding_run_request", indexes)
        self.assertEqual(indexes["coding_run_request"]["unique"], 1)
        self.assertEqual(indexes["coding_run_request"]["partial"], 0)

        self.assertIn("idx_coding_runs_project", indexes)

    # -------------------------------------------------------------------------
    # 2. Atomic v5-to-v6 Migration & Rollback
    # -------------------------------------------------------------------------

    def test_v5_to_v6_migration_preserves_records(self):
        v5_path = os.path.join(self.temp_dir, "v5_migrate.sqlite3")
        conn = sqlite3.connect(v5_path)
        for s in SCHEMA_V1 + MIGRATION_V2 + MIGRATION_V3 + MIGRATION_V4 + MIGRATION_V5:
            conn.execute(s)
        conn.execute("PRAGMA user_version = 5;")

        # Seed v5 data
        conn.execute("INSERT INTO projects VALUES ('p-v5', 'alice', 'ProjV5', 'default', 1, '[]');")
        cid_v5 = "c" * 32
        att_v5 = "a" * 32
        conn.execute(f"INSERT INTO conversations VALUES ('{cid_v5}', 'p-v5');")
        conn.execute(f"INSERT INTO messages VALUES (1, '{cid_v5}', 'user', 'Hello V5', 'req-msg-v5');")
        conn.execute("INSERT INTO events (project, kind, subject, at) VALUES ('p-v5', 'test.ev', 'sub-v5', 100.0);")
        conn.execute("INSERT INTO coding_workspaces VALUES ('p-v5', 'alice', '/tmp/v5_ws', 'ident-v5', 1000.0);")
        conn.execute("INSERT INTO coding_workspace_requests VALUES ('alice', 'req-ws-v5', 'digest-v5', 'p-v5');")
        conn.execute(f"INSERT INTO coding_chat_metadata VALUES ('{cid_v5}', 'Title V5', 1, 0, 0, 200.0);")
        conn.execute(f"INSERT INTO coding_chat_requests VALUES ('{cid_v5}', 'req-chat-v5', 'd-v5', 'ok');")
        conn.execute(
            f"INSERT INTO model_turns VALUES ('turn-v5', '{cid_v5}', 'p-v5', 'req-turn-v5', 'd-t5', 'prov', 'mod', 'chat', 'completed', '{{}}', '{{\"reply\": \"hello\"}}', '{{}}', NULL, 1, NULL, 300.0);"
        )
        conn.execute(
            f"INSERT INTO chat_attachments VALUES ('{att_v5}', '{cid_v5}', 'doc.pdf', 1024, ?, 1024, 'ready', 'req-att-v5', 400.0);",
            ("a" * 64,),
        )
        conn.commit()
        conn.close()

        # Open with CodingStore -> should migrate to v7
        with CodingStore(v5_path) as store:
            version = store.db.execute("PRAGMA user_version").fetchone()[0]
            self.assertGreaterEqual(version, 6)

            # Prior data preserved
            self.assertEqual(store.get_project("alice", "p-v5")["name"], "ProjV5")
            self.assertEqual(len(store.messages("alice", cid_v5)), 1)
            self.assertEqual(store.get_workspace("alice", "p-v5")["directory"], "/tmp/v5_ws")
            self.assertEqual(store.get_chat("alice", cid_v5)["title"], "Title V5")
            self.assertEqual(store.get_model_turn("alice", "turn-v5")["state"], "completed")
            self.assertEqual(store.get_attachment("alice", cid_v5, att_v5)["original_name"], "doc.pdf")

            # coding_runs is ready
            runs = store.list_goal_runs("alice", "p-v5")
            self.assertEqual(runs, [])

    def test_v5_to_v6_migration_failure_rollback(self):
        v5_path = os.path.join(self.temp_dir, "v5_fail.sqlite3")
        conn = sqlite3.connect(v5_path)
        for s in SCHEMA_V1 + MIGRATION_V2 + MIGRATION_V3 + MIGRATION_V4 + MIGRATION_V5:
            conn.execute(s)
        conn.execute("PRAGMA user_version = 5;")
        conn.execute("INSERT INTO projects VALUES ('p-fail', 'alice', 'ProjFail', 'default', 1, '[]');")
        conn.commit()
        conn.close()

        with patch.object(CodingStore, "_validate_schema_v6", side_effect=Conflict("Injected v6 validation failure")):
            with self.assertRaises(Conflict) as ctx:
                CodingStore(v5_path)
            self.assertIn("Injected v6 validation failure", str(ctx.exception))

        # Re-check database directly: user_version must remain 5 and data intact
        conn = sqlite3.connect(v5_path)
        v = conn.execute("PRAGMA user_version").fetchone()[0]
        self.assertEqual(v, 5)
        self.assertEqual(conn.execute("SELECT name FROM projects WHERE id='p-fail'").fetchone()[0], "ProjFail")
        conn.close()

    def test_unsupported_future_version_rejected(self):
        self.store.close()
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA user_version = 99")
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(self.db_path)
        self.assertIn("Unsupported database version: 99", str(cm.exception))

    # -------------------------------------------------------------------------
    # 3. Structural Corruption Rejection
    # -------------------------------------------------------------------------

    def test_rejection_of_v6_db_missing_coding_runs_table(self):
        corrupt_path = os.path.join(self.temp_dir, "missing_runs_table.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        for s in SCHEMA_V1 + MIGRATION_V2 + MIGRATION_V3 + MIGRATION_V4 + MIGRATION_V5:
            conn.execute(s)
        conn.execute("PRAGMA user_version = 6;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("required table 'coding_runs' missing", str(cm.exception))

    def test_rejection_of_v6_db_missing_column(self):
        corrupt_path = os.path.join(self.temp_dir, "missing_col.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        for s in SCHEMA_V1 + MIGRATION_V2 + MIGRATION_V3 + MIGRATION_V4 + MIGRATION_V5:
            conn.execute(s)
        # Create coding_runs missing 'task'
        conn.execute("""CREATE TABLE coding_runs (
            id TEXT PRIMARY KEY,
            project TEXT NOT NULL REFERENCES projects(id),
            resource TEXT NOT NULL,
            plan TEXT NOT NULL,
            owner TEXT NOT NULL,
            state TEXT NOT NULL CHECK(state IN ('planned', 'waiting_approval', 'running', 'blocked', 'cancellation_requested', 'ready_for_review', 'failed', 'cancelled')),
            position INTEGER NOT NULL DEFAULT 0 CHECK(position >= 0),
            results TEXT NOT NULL DEFAULT '[]',
            request_id TEXT
        );""")
        conn.execute("CREATE UNIQUE INDEX coding_resource_active ON coding_runs(project, resource) WHERE state NOT IN ('failed', 'ready_for_review', 'cancelled');")
        conn.execute("CREATE UNIQUE INDEX coding_run_request ON coding_runs(project, request_id);")
        conn.execute("PRAGMA user_version = 6;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("column count mismatch", str(cm.exception))

    # -------------------------------------------------------------------------
    # 4. Ownership and Authorization
    # -------------------------------------------------------------------------

    def test_project_ownership_enforcement(self):
        # Non-owner cannot create goal run
        with self.assertRaises(Denied):
            self.store.create_goal_run("mallory", self.project_id, "workspace:demo", [{"action": "test"}])

        # Non-existent project cannot be used
        with self.assertRaises(Denied):
            self.store.create_goal_run("alice", "non-existent-proj", "workspace:demo", [{"action": "test"}])

        # Conversation from different project rejected
        other_proj = self.store.create_project("alice", "Project Beta")
        other_conv = self.store.create_conversation("alice", other_proj)
        with self.assertRaises(Denied):
            self.store.create_goal_run(
                "alice",
                self.project_id,
                "workspace:demo",
                [{"action": "test"}],
                conversation_id=other_conv,
            )

        # Non-owner cannot read or transition run
        run = self.store.create_goal_run("alice", self.project_id, "workspace:demo", [{"action": "test"}])
        with self.assertRaises(Denied):
            self.store.get_goal_run("mallory", run["id"])
        with self.assertRaises(Denied):
            self.store.list_goal_runs("mallory", self.project_id)
        with self.assertRaises(Denied):
            self.store.get_active_goal_run("mallory", self.project_id, "workspace:demo")
        with self.assertRaises(Denied):
            self.store.transition_goal_run("mallory", run["id"], "running")
        with self.assertRaises(Denied):
            self.store.cancel_goal_run("mallory", run["id"])

    # -------------------------------------------------------------------------
    # 5. Goal Run Creation & Canonical Fields
    # -------------------------------------------------------------------------

    def test_goal_run_creation_lifecycle(self):
        steps = [{"action": "test", "profile": "python_unit"}]
        run = self.store.create_goal_run(
            self.actor,
            self.project_id,
            "workspace:default",
            steps,
            request_id="req-create-1",
        )
        self.assertEqual(len(run["id"]), 32)
        self.assertEqual(run["project"], self.project_id)
        self.assertEqual(run["resource"], "workspace:default")
        self.assertEqual(run["owner"], self.actor)
        self.assertEqual(run["state"], "planned")
        self.assertEqual(run["position"], 0)
        self.assertIsNone(run["task"])
        self.assertEqual(run["steps"], steps)
        self.assertEqual(run["results"], [])
        self.assertEqual(run["request_id"], "req-create-1")

        # Verify event was emitted
        events = self.store.events(self.actor, self.project_id)
        created_evs = [e for e in events if e["kind"] == "coding_run.created" and e["subject"] == run["id"]]
        self.assertEqual(len(created_evs), 1)

    def test_goal_run_creation_input_validation(self):
        # Invalid plan JSON
        with self.assertRaises(Conflict):
            self.store.create_goal_run(self.actor, self.project_id, "workspace:demo", "{not-valid-json}")

        # Plan too large
        with self.assertRaises(Conflict):
            self.store.create_goal_run(self.actor, self.project_id, "workspace:demo", "a" * 1000001)

        # Empty resource
        with self.assertRaises(Conflict):
            self.store.create_goal_run(self.actor, self.project_id, "", [{"action": "test"}])

    # -------------------------------------------------------------------------
    # 6. Request Idempotency & Conflict
    # -------------------------------------------------------------------------

    def test_request_idempotency_exact_replay(self):
        steps = [{"action": "test"}]
        run1 = self.store.create_goal_run(
            self.actor, self.project_id, "workspace:demo", steps, request_id="idemp-1"
        )
        # Exact replay
        run2 = self.store.create_goal_run(
            self.actor, self.project_id, "workspace:demo", steps, request_id="idemp-1"
        )
        self.assertEqual(run1["id"], run2["id"])

        # Verify no duplicate events emitted
        events = [e for e in self.store.events(self.actor, self.project_id) if e["subject"] == run1["id"]]
        self.assertEqual(len(events), 1)

    def test_request_idempotency_conflicting_replay(self):
        steps1 = [{"action": "test"}]
        steps2 = [{"action": "lint"}]
        self.store.create_goal_run(
            self.actor, self.project_id, "workspace:demo", steps1, request_id="idemp-conflict"
        )

        # Changed plan with reused request ID -> Conflict
        with self.assertRaises(Conflict) as cm:
            self.store.create_goal_run(
                self.actor, self.project_id, "workspace:demo", steps2, request_id="idemp-conflict"
            )
        self.assertIn("Run request ID reused with changed plan or resource", str(cm.exception))

        # Changed resource with reused request ID -> Conflict
        with self.assertRaises(Conflict) as cm:
            self.store.create_goal_run(
                self.actor, self.project_id, "workspace:other", steps1, request_id="idemp-conflict"
            )
        self.assertIn("Run request ID reused with changed plan or resource", str(cm.exception))

    # -------------------------------------------------------------------------
    # 7. Active-Resource Uniqueness & Terminal Release
    # -------------------------------------------------------------------------

    def test_active_resource_locking_and_terminal_release(self):
        # 1. First active run on workspace:demo
        run1 = self.store.create_goal_run(
            self.actor, self.project_id, "workspace:demo", [{"action": "step1"}]
        )
        self.assertEqual(run1["state"], "planned")

        # 2. Competing active run on same resource -> Conflict
        with self.assertRaises(Conflict) as cm:
            self.store.create_goal_run(
                self.actor, self.project_id, "workspace:demo", [{"action": "step2"}]
            )
        self.assertIn("Resource already has an active coding run", str(cm.exception))

        # 3. Active run on different resource -> Succeeds
        run_diff = self.store.create_goal_run(
            self.actor, self.project_id, "workspace:other", [{"action": "step2"}]
        )
        self.assertIsNotNone(run_diff["id"])

        # 4. Same resource on different project -> Succeeds
        p2 = self.store.create_project(self.actor, "Project 2")
        run_p2 = self.store.create_goal_run(
            self.actor, p2, "workspace:demo", [{"action": "step2"}]
        )
        self.assertIsNotNone(run_p2["id"])

        # 5. Transition run1 to terminal 'ready_for_review'
        self.store.transition_goal_run(self.actor, run1["id"], "running")
        self.store.transition_goal_run(self.actor, run1["id"], "ready_for_review")

        # 6. Now that run1 is terminal, new run on workspace:demo must succeed!
        run2 = self.store.create_goal_run(
            self.actor, self.project_id, "workspace:demo", [{"action": "step3"}]
        )
        self.assertNotEqual(run1["id"], run2["id"])
        self.assertEqual(run2["state"], "planned")

    def test_terminal_release_on_failed_and_cancelled(self):
        # Failed releases resource lock
        run_fail = self.store.create_goal_run(
            self.actor, self.project_id, "workspace:fail", [{"action": "step"}]
        )
        self.store.transition_goal_run(self.actor, run_fail["id"], "failed")
        run_after_fail = self.store.create_goal_run(
            self.actor, self.project_id, "workspace:fail", [{"action": "step"}]
        )
        self.assertIsNotNone(run_after_fail["id"])

        # Cancelled releases resource lock
        run_cancel = self.store.create_goal_run(
            self.actor, self.project_id, "workspace:cancel", [{"action": "step"}]
        )
        self.store.cancel_goal_run(self.actor, run_cancel["id"])
        run_after_cancel = self.store.create_goal_run(
            self.actor, self.project_id, "workspace:cancel", [{"action": "step"}]
        )
        self.assertIsNotNone(run_after_cancel["id"])

    # -------------------------------------------------------------------------
    # 8. Lifecycle Transitions & State Machine
    # -------------------------------------------------------------------------

    def test_valid_lifecycle_transitions(self):
        run = self.store.create_goal_run(
            self.actor, self.project_id, "workspace:life", [{"action": "step1"}, {"action": "step2"}]
        )
        self.assertEqual(run["state"], "planned")

        # planned -> running
        t1 = self.store.transition_goal_run(self.actor, run["id"], "running", task_id="task-1")
        self.assertEqual(t1["state"], "running")
        self.assertEqual(t1["task"], "task-1")

        # running -> planned (step 1 finished, advance to position 1)
        res1 = [{"task_id": "task-1", "state": "succeeded"}]
        t2 = self.store.transition_goal_run(
            self.actor, run["id"], "planned", position=1, task_id=None, results=res1
        )
        self.assertEqual(t2["state"], "planned")
        self.assertEqual(t2["position"], 1)
        self.assertEqual(t2["results"], res1)

        # planned -> running (step 2 started)
        t3 = self.store.transition_goal_run(self.actor, run["id"], "running", task_id="task-2")
        self.assertEqual(t3["state"], "running")

        # running -> ready_for_review (final step finished)
        res2 = res1 + [{"task_id": "task-2", "state": "succeeded"}]
        t4 = self.store.transition_goal_run(
            self.actor, run["id"], "ready_for_review", position=2, task_id=None, results=res2
        )
        self.assertEqual(t4["state"], "ready_for_review")
        self.assertEqual(t4["position"], 2)
        self.assertEqual(t4["results"], res2)

    def test_invalid_lifecycle_transitions_rejected(self):
        run = self.store.create_goal_run(
            self.actor, self.project_id, "workspace:bad", [{"action": "step"}]
        )
        # Cannot jump planned -> ready_for_review directly
        with self.assertRaises(Conflict) as cm:
            self.store.transition_goal_run(self.actor, run["id"], "ready_for_review")
        self.assertIn("Invalid state transition", str(cm.exception))

        # Expected state mismatch rejected
        with self.assertRaises(Conflict) as cm:
            self.store.transition_goal_run(
                self.actor, run["id"], "running", expected_state="waiting_approval"
            )
        self.assertIn("Expected state 'waiting_approval', but current state is 'planned'", str(cm.exception))

        # Invalid target state rejected
        with self.assertRaises(Conflict) as cm:
            self.store.transition_goal_run(self.actor, run["id"], "unknown_state")
        self.assertIn("Invalid goal run target state", str(cm.exception))

    # -------------------------------------------------------------------------
    # 9. Terminal State Immutability & Resurrection Blocking
    # -------------------------------------------------------------------------

    def test_terminal_state_resurrection_blocked(self):
        run = self.store.create_goal_run(
            self.actor, self.project_id, "workspace:term", [{"action": "step"}]
        )
        self.store.transition_goal_run(self.actor, run["id"], "running")
        self.store.transition_goal_run(self.actor, run["id"], "ready_for_review")

        # Terminal run cannot transition to running
        with self.assertRaises(Conflict) as cm:
            self.store.transition_goal_run(self.actor, run["id"], "running")
        self.assertIn("Coding run is terminal (state='ready_for_review')", str(cm.exception))

        # Terminal run cannot transition to planned
        with self.assertRaises(Conflict) as cm:
            self.store.transition_goal_run(self.actor, run["id"], "planned")
        self.assertIn("Coding run is terminal", str(cm.exception))

        # Repeating terminal transition is idempotent
        rep = self.store.transition_goal_run(self.actor, run["id"], "ready_for_review")
        self.assertEqual(rep["state"], "ready_for_review")

    # -------------------------------------------------------------------------
    # 10. Cancellation Semantics
    # -------------------------------------------------------------------------

    def test_cancellation_semantics(self):
        # 1. Cancel planned run -> immediately 'cancelled'
        run1 = self.store.create_goal_run(self.actor, self.project_id, "workspace:c1", [{"action": "step"}])
        c1 = self.store.cancel_goal_run(self.actor, run1["id"])
        self.assertEqual(c1["state"], "cancelled")

        # 2. Cancel running run with active task -> 'cancellation_requested'
        run2 = self.store.create_goal_run(self.actor, self.project_id, "workspace:c2", [{"action": "step"}])
        self.store.transition_goal_run(self.actor, run2["id"], "running", task_id="task-act")
        c2 = self.store.cancel_goal_run(self.actor, run2["id"])
        self.assertEqual(c2["state"], "cancellation_requested")

        # cancellation_requested can only transition to 'cancelled'
        with self.assertRaises(Conflict):
            self.store.transition_goal_run(self.actor, run2["id"], "running")

        c2_final = self.store.transition_goal_run(self.actor, run2["id"], "cancelled")
        self.assertEqual(c2_final["state"], "cancelled")

        # Cancelling already terminal run raises Conflict
        with self.assertRaises(Conflict) as cm:
            self.store.cancel_goal_run(self.actor, run2["id"])
        self.assertIn("Coding run already terminal", str(cm.exception))

    # -------------------------------------------------------------------------
    # 11. Transaction Failure-Injection Rollback
    # -------------------------------------------------------------------------

    def test_transaction_rollback_on_event_failure(self):
        steps = [{"action": "step"}]
        with patch.object(self.store, "_event", side_effect=sqlite3.OperationalError("Simulated event failure")):
            with self.assertRaises(sqlite3.OperationalError):
                self.store.create_goal_run(self.actor, self.project_id, "workspace:fail_event", steps)

        # Database must not contain the run row
        row = self.store.db.execute("SELECT * FROM coding_runs WHERE resource='workspace:fail_event'").fetchone()
        self.assertIsNone(row)

    # -------------------------------------------------------------------------
    # 12. Multi-Connection Concurrency Races
    # -------------------------------------------------------------------------

    def test_concurrent_active_resource_race(self):
        barrier = threading.Barrier(2)
        results = []
        errors = []

        def worker(idx):
            store = CodingStore(self.db_path)
            try:
                barrier.wait()
                run = store.create_goal_run(
                    self.actor,
                    self.project_id,
                    "workspace:race",
                    [{"action": "test"}],
                    request_id=f"req-race-{idx}",
                )
                results.append(run["id"])
            except Conflict as e:
                errors.append(e)
            finally:
                store.close()

        t1 = threading.Thread(target=worker, args=(1,))
        t2 = threading.Thread(target=worker, args=(2,))
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        self.assertEqual(len(results), 1, f"Expected exactly 1 winner, got {results}")
        self.assertEqual(len(errors), 1, f"Expected exactly 1 conflict, got {errors}")
        self.assertIn("Resource already has an active coding run", str(errors[0]))

    # -------------------------------------------------------------------------
    # 13. Restart Persistence Across Connection Cycles
    # -------------------------------------------------------------------------

    def test_restart_persistence(self):
        run = self.store.create_goal_run(
            self.actor, self.project_id, "workspace:restart", [{"action": "s1"}], request_id="req-restart"
        )
        self.store.transition_goal_run(self.actor, run["id"], "running", task_id="t-rest")
        self.store.close()

        # Reopen database in fresh CodingStore instance
        with CodingStore(self.db_path) as fresh_store:
            persisted = fresh_store.get_goal_run(self.actor, run["id"])
            self.assertEqual(persisted["id"], run["id"])
            self.assertEqual(persisted["state"], "running")
            self.assertEqual(persisted["task"], "t-rest")
            self.assertEqual(persisted["resource"], "workspace:restart")

            # Active run index is preserved across restarts
            active = fresh_store.get_active_goal_run(self.actor, self.project_id, "workspace:restart")
            self.assertIsNotNone(active)
            self.assertEqual(active["id"], run["id"])

    # -------------------------------------------------------------------------
    # 14. Subprocess Import Isolation (Zero Jarvis Dependency)
    # -------------------------------------------------------------------------

    def test_standalone_subprocess_without_jarvis_imports(self):
        repo_root = Path(__file__).resolve().parent.parent
        service_src = str(repo_root / "services" / "coding" / "src")

        escaped_src = service_src.replace("\\", "\\\\")
        escaped_tmp = os.path.join(self.temp_dir, "sub_goal_run.sqlite3").replace("\\", "\\\\")

        code = f"""
import sys
# Strip jarvis paths
sys.path = ['{escaped_src}'] + [p for p in sys.path if 'jarvis' not in p.lower() and 'site-packages' not in p.lower() or 'stdlib' in p.lower() or 'python3' in p.lower()]
import os

from skyra_coding_service.store import CodingStore, SCHEMA_VERSION

assert SCHEMA_VERSION >= 6, f"Expected >= 6, got {{SCHEMA_VERSION}}"

db_path = r'{escaped_tmp}'
with CodingStore(db_path) as store:
    p = store.create_project('sub_actor', 'SubProj')
    c = store.create_conversation('sub_actor', p)
    run = store.create_goal_run('sub_actor', p, 'workspace:sub', [{{'action': 'test'}}], 'req-sub-1', conversation_id=c)
    assert run['state'] == 'planned'
    assert run['project'] == p
    
    t = store.transition_goal_run('sub_actor', run['id'], 'running')
    assert t['state'] == 'running'
    
    fin = store.transition_goal_run('sub_actor', run['id'], 'ready_for_review')
    assert fin['state'] == 'ready_for_review'

# Check sys.modules for foreign jarvis modules
foreign = [m for m in sys.modules if m.startswith('jarvis_') or m.startswith('skyra_coding.')]
assert len(foreign) == 0, f"Foreign modules imported: {{foreign}}"
print("SUBPROCESS_GOAL_RUN_SUCCESS")
"""
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(
            result.returncode,
            0,
            f"Subprocess failed with stderr:\n{result.stderr}\nstdout:\n{result.stdout}",
        )
        self.assertIn("SUBPROCESS_GOAL_RUN_SUCCESS", result.stdout)


if __name__ == "__main__":
    unittest.main()
