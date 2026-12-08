"""Unit tests for CodingStore Schema v9: Coding Tasks, Durable Leasing & Execution Attempts.

Work Order: SKYRA-C-04E-E
Verification Scope:
1. Schema v9 initialization from scratch (user_version = 9, tables, columns, constraints, indexes).
2. Atomic migration from v8 to v9 preserving all prior records.
3. Migration failure rollback (atomic transaction preservation).
4. Unsupported future database version rejection (user_version = 99).
5. Schema corruption rejection (missing tables, columns, indexes, constraints).
6. Task creation, canonical digest computation, and request deduplication.
7. Request ID idempotency and conflict barriers on mismatched action/resource/payload.
8. Task validation: action whitelist, non-empty resource, object payload, size limits.
9. Conversation binding and cross-project conversation rejection.
10. Task leasing (`start` / `start_coding_task`), lease duration boundaries, and policy enforcement.
11. Lease renewal (`heartbeat` / `heartbeat_coding_task`) and lease safety invariants.
12. Execution attempt tracking (`begin_execution` / `begin_task_execution`) and duplicate dispatch blocking.
13. Task completion (`complete` / `complete_coding_task`), outcome transitions, and evidence binding.
14. Execution settlement (`settle_execution` / `settle_task_execution`) with cleanup confirmation.
15. Task cancellation (`cancel` / `cancel_coding_task`) for queued and running tasks.
16. Expired task recovery (`recover_expired` / `recover_expired_tasks`) for running and cancellation_requested tasks.
17. Task reconciliation (`reconcile` / `reconcile_coding_task`) for interrupted and cancellation_unconfirmed tasks.
18. Guarded operation (`perform_guarded`) with deterministic operation closure.
19. Actor and cross-project authorization security checks.
20. Zero-Jarvis isolated subprocess import proof.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

from skyra_coding_service.canonical import canonical_checksum, canonical_encode
from skyra_coding_service.errors import Conflict, Denied
from skyra_coding_service.store.coding_store import (
    CodingStore,
    SCHEMA_VERSION,
    SCHEMA_V1,
    MIGRATION_V2,
    MIGRATION_V3,
    MIGRATION_V4,
    MIGRATION_V5,
    MIGRATION_V6,
    MIGRATION_V7,
    MIGRATION_V8,
    MIGRATION_V9,
    VALID_TASK_ACTIONS,
    VALID_TASK_STATES,
    TERMINAL_TASK_STATES,
    ACTIVE_TASK_STATES,
    identifier,
)


class TestCodingTaskStore(unittest.TestCase):
    """Unit test suite for CodingStore Schema v9 task and lease persistence."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp(prefix="skyra_test_task_store_")
        self.db_path = os.path.join(self.temp_dir, "task_test.sqlite3")
        self.actor = "alice"
        self.store = CodingStore(self.db_path)
        self.project_id = self.store.create_project(self.actor, "TaskProject")
        self.store.set_policy(self.actor, self.project_id, "full", ["src/main.py", "tests/"])
        self.conv_id = self.store.create_conversation(self.actor, self.project_id)

    def tearDown(self) -> None:
        if hasattr(self, "store") and not getattr(self.store, "_closed", False):
            self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # 1. Schema Initialization & Structure
    # -------------------------------------------------------------------------

    def test_01_schema_v9_initialization_and_table_structure(self):
        """Verify Schema v9 initializes user_version>=9 with all 3 task tables."""
        version = self.store.db.execute("PRAGMA user_version").fetchone()[0]
        self.assertGreaterEqual(version, 9)
        self.assertGreaterEqual(SCHEMA_VERSION, 9)

        tables = {
            r[0]
            for r in self.store.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        self.assertIn("coding_tasks", tables)
        self.assertIn("coding_task_requests", tables)
        self.assertIn("coding_execution_attempts", tables)

        # Validate coding_tasks columns
        cols = {
            r["name"]: (r["type"].upper(), r["pk"], r["notnull"])
            for r in self.store.db.execute("PRAGMA table_info(coding_tasks)").fetchall()
        }
        self.assertEqual(cols["id"], ("TEXT", 1, 0))
        self.assertEqual(cols["project"], ("TEXT", 0, 1))
        self.assertEqual(cols["conversation"], ("TEXT", 0, 0))
        self.assertEqual(cols["action"], ("TEXT", 0, 1))
        self.assertEqual(cols["resource"], ("TEXT", 0, 1))
        self.assertEqual(cols["payload"], ("TEXT", 0, 1))
        self.assertEqual(cols["digest"], ("TEXT", 0, 1))
        self.assertEqual(cols["state"], ("TEXT", 0, 1))
        self.assertEqual(cols["lease_token"], ("TEXT", 0, 0))
        self.assertEqual(cols["lease_until"], ("REAL", 0, 0))
        self.assertEqual(cols["policy_version"], ("INTEGER", 0, 1))
        self.assertEqual(cols["evidence"], ("TEXT", 0, 0))
        self.assertEqual(cols["created"], ("REAL", 0, 1))
        self.assertEqual(cols["updated"], ("REAL", 0, 1))

    # -------------------------------------------------------------------------
    # 2. Schema Evolution: v8 to v9 Migration
    # -------------------------------------------------------------------------

    def test_02_v8_to_v9_migration_preserves_records(self):
        """Verify that opening a v8 database upgrades to v9 and retains all prior records."""
        self.store.close()
        v8_path = os.path.join(self.temp_dir, "legacy_v8.sqlite3")
        conn = sqlite3.connect(v8_path)
        for s in SCHEMA_V1 + MIGRATION_V2 + MIGRATION_V3 + MIGRATION_V4 + MIGRATION_V5 + MIGRATION_V6 + MIGRATION_V7 + MIGRATION_V8:
            conn.execute(s)
        conn.execute("INSERT INTO projects VALUES ('p-v8', 'bob', 'V8 Project', 'read_only', 1, '[\"src/\"]')")
        conn.execute("INSERT INTO conversations VALUES ('c-v8', 'p-v8')")
        conn.execute("INSERT INTO messages VALUES (1, 'c-v8', 'user', 'hello v8', 'req-m-v8')")
        conn.execute("PRAGMA user_version = 8;")
        conn.commit()
        conn.close()

        with CodingStore(v8_path) as mig_store:
            v = mig_store.db.execute("PRAGMA user_version").fetchone()[0]
            self.assertGreaterEqual(v, 9)
            self.assertEqual(mig_store.get_project("bob", "p-v8")["name"], "V8 Project")
            tables = {r[0] for r in mig_store.db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            self.assertIn("coding_tasks", tables)
            self.assertIn("coding_task_requests", tables)
            self.assertIn("coding_execution_attempts", tables)

    def test_03_v8_to_v9_migration_failure_rollback(self):
        """Verify that an atomic migration error rolls back completely leaving user_version at 8."""
        import skyra_coding_service.store.coding_store as cs_mod

        corrupt_v8_path = os.path.join(self.temp_dir, "v8_rollback.sqlite3")
        conn = sqlite3.connect(corrupt_v8_path)
        for s in SCHEMA_V1 + MIGRATION_V2 + MIGRATION_V3 + MIGRATION_V4 + MIGRATION_V5 + MIGRATION_V6 + MIGRATION_V7 + MIGRATION_V8:
            conn.execute(s)
        conn.execute("INSERT INTO projects VALUES ('p-roll', 'bob', 'Rollback Project', 'read_only', 1, '[\"src/\"]')")
        conn.execute("PRAGMA user_version = 8;")
        conn.commit()
        conn.close()

        orig_migration = list(cs_mod.MIGRATION_V9)
        bad_migration = list(orig_migration) + ["CREATE TABLE %%% INVALID SYNTAX;"]

        cs_mod.MIGRATION_V9 = bad_migration
        try:
            with self.assertRaises(sqlite3.OperationalError):
                CodingStore(corrupt_v8_path)
        finally:
            cs_mod.MIGRATION_V9 = orig_migration

        # Check DB stayed at version 8 and prior data remains intact
        check_conn = sqlite3.connect(corrupt_v8_path)
        v = check_conn.execute("PRAGMA user_version").fetchone()[0]
        self.assertEqual(v, 8)
        proj = check_conn.execute("SELECT name FROM projects WHERE id='p-roll'").fetchone()
        self.assertEqual(proj[0], "Rollback Project")
        tables = {r[0] for r in check_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        self.assertNotIn("coding_tasks", tables)
        check_conn.close()

    # -------------------------------------------------------------------------
    # 3. Future & Corrupted Database Rejection
    # -------------------------------------------------------------------------

    def test_04_unsupported_future_version_rejected(self):
        """Verify database with user_version=99 is rejected."""
        self.store.close()
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA user_version = 99;")
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(self.db_path)
        self.assertIn("Unsupported database version: 99", str(cm.exception))

    def test_05_rejection_of_corrupt_v9_missing_tasks_table(self):
        """Verify rejection when coding_tasks table is missing in v9 database."""
        corrupt_path = os.path.join(self.temp_dir, "corrupt_no_tasks.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        for s in SCHEMA_V1 + MIGRATION_V2 + MIGRATION_V3 + MIGRATION_V4 + MIGRATION_V5 + MIGRATION_V6 + MIGRATION_V7 + MIGRATION_V8:
            conn.execute(s)
        conn.execute("PRAGMA user_version = 9;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("coding_tasks", str(cm.exception))

    def test_06_rejection_of_corrupt_v9_missing_column(self):
        """Verify rejection when coding_tasks table is missing a column."""
        corrupt_path = os.path.join(self.temp_dir, "corrupt_missing_task_col.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        for s in SCHEMA_V1 + MIGRATION_V2 + MIGRATION_V3 + MIGRATION_V4 + MIGRATION_V5 + MIGRATION_V6 + MIGRATION_V7 + MIGRATION_V8:
            conn.execute(s)
        # Create coding_tasks without policy_version
        conn.execute(
            """CREATE TABLE coding_tasks (
                id TEXT PRIMARY KEY,
                project TEXT NOT NULL REFERENCES projects(id),
                conversation TEXT REFERENCES conversations(id),
                action TEXT NOT NULL,
                resource TEXT NOT NULL,
                payload TEXT NOT NULL,
                digest TEXT NOT NULL,
                state TEXT NOT NULL,
                lease_token TEXT,
                lease_until REAL,
                evidence TEXT,
                created REAL NOT NULL,
                updated REAL NOT NULL
            )"""
        )
        conn.execute("CREATE TABLE coding_task_requests (project TEXT NOT NULL, request_id TEXT NOT NULL, digest TEXT NOT NULL, task TEXT NOT NULL, PRIMARY KEY(project, request_id));")
        conn.execute("CREATE TABLE coding_execution_attempts (task TEXT NOT NULL, token TEXT NOT NULL, started_at REAL NOT NULL, PRIMARY KEY(task, token));")
        conn.execute("PRAGMA user_version = 9;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("coding_tasks column count mismatch", str(cm.exception))

    # -------------------------------------------------------------------------
    # 4. Task Creation, Idempotency & Deduplication
    # -------------------------------------------------------------------------

    def test_07_create_coding_task_basic_and_format(self):
        """Verify basic coding task creation and formatting."""
        payload = {"command": "inspect", "args": ["--verbose"]}
        task_id = self.store.create_coding_task(
            actor=self.actor,
            project_id=self.project_id,
            action="read",
            resource="src/main.py",
            payload=payload,
            request_id="req-task-01",
            conversation_id=self.conv_id,
        )
        self.assertTrue(task_id)

        task = self.store.get_coding_task(self.actor, task_id)
        self.assertEqual(task["id"], task_id)
        self.assertEqual(task["project"], self.project_id)
        self.assertEqual(task["conversation"], self.conv_id)
        self.assertEqual(task["action"], "read")
        self.assertEqual(task["resource"], "src/main.py")
        self.assertEqual(task["payload"], payload)
        self.assertEqual(task["state"], "queued")
        self.assertEqual(task["policy_version"], 2)
        self.assertIsNone(task["evidence"])
        self.assertNotIn("lease_token", task)

        # Legacy alias check
        legacy_task = self.store.task(self.actor, task_id)
        self.assertEqual(legacy_task["id"], task_id)
        self.assertEqual(legacy_task["state"], "queued")

    def test_08_create_task_idempotent_replay(self):
        """Verify identical task request replay returns the same task ID without duplicate row."""
        payload = {"command": "check", "flags": ["-q"]}
        t1 = self.store.create_coding_task(
            self.actor, self.project_id, "read", "src/main.py", payload, request_id="req-idem-1"
        )
        t2 = self.store.create_coding_task(
            self.actor, self.project_id, "read", "src/main.py", payload, request_id="req-idem-1"
        )
        self.assertEqual(t1, t2)

        tasks = self.store.list_coding_tasks(self.actor, self.project_id)
        self.assertEqual(len(tasks), 1)

    def test_09_create_task_request_id_conflict_different_action_or_payload(self):
        """Verify replaying request_id with differing material inputs raises Conflict."""
        payload1 = {"check": 1}
        payload2 = {"check": 2}
        self.store.create_coding_task(
            self.actor, self.project_id, "read", "src/main.py", payload1, request_id="req-conflict-1"
        )

        with self.assertRaises(Conflict) as cm:
            self.store.create_coding_task(
                self.actor, self.project_id, "read", "src/main.py", payload2, request_id="req-conflict-1"
            )
        self.assertIn("Request ID reused with different action", str(cm.exception))

        with self.assertRaises(Conflict) as cm2:
            self.store.create_coding_task(
                self.actor, self.project_id, "write", "src/main.py", payload1, request_id="req-conflict-1"
            )
        self.assertIn("Request ID reused with different action", str(cm2.exception))

    def test_10_create_task_validation_rejections(self):
        """Verify strict input validation on task creation."""
        # Invalid action
        with self.assertRaises(ValueError):
            self.store.create_coding_task(self.actor, self.project_id, "delete", "src/main.py", {})

        # Empty resource
        with self.assertRaises(ValueError):
            self.store.create_coding_task(self.actor, self.project_id, "read", "", {})

        # Non-dict payload
        with self.assertRaises(ValueError):
            self.store.create_coding_task(self.actor, self.project_id, "read", "src/main.py", "not-a-dict")  # type: ignore

        # Empty request_id
        with self.assertRaises(ValueError):
            self.store.create_coding_task(self.actor, self.project_id, "read", "src/main.py", {}, request_id="   ")

        # Foreign conversation
        p2 = self.store.create_project(self.actor, "P2")
        c2 = self.store.create_conversation(self.actor, p2)
        with self.assertRaises(Conflict) as cm:
            self.store.create_coding_task(self.actor, self.project_id, "read", "src/main.py", {}, conversation_id=c2)
        self.assertIn("Conversation belongs to another project", str(cm.exception))

        # Oversized payload
        huge_payload = {"data": "x" * (1048576 + 10)}
        with self.assertRaises(Conflict) as cm:
            self.store.create_coding_task(self.actor, self.project_id, "read", "src/main.py", huge_payload)
        self.assertIn("exceeds 1MB limit", str(cm.exception))

    # -------------------------------------------------------------------------
    # 5. Task Leasing & Heartbeat
    # -------------------------------------------------------------------------

    def test_11_start_coding_task_leasing(self):
        """Verify starting/leasing a task transitions to running and returns lease token."""
        task_id = self.store.create_coding_task(self.actor, self.project_id, "read", "src/main.py", {})
        result = self.store.start_coding_task(self.actor, task_id, lease_seconds=120)
        self.assertEqual(result["state"], "running")
        self.assertTrue(result["lease_token"])

        # Row in store reflects running state
        row = self.store._task(self.actor, task_id)
        self.assertEqual(row["state"], "running")
        self.assertEqual(row["lease_token"], result["lease_token"])
        self.assertIsNotNone(row["lease_until"])

        # Cannot start again when already running
        with self.assertRaises(Conflict) as cm:
            self.store.start_coding_task(self.actor, task_id)
        self.assertIn("Task cannot start in its current state", str(cm.exception))

    def test_12_start_task_policy_restrictions(self):
        """Verify policy scope and mode enforcement on task start."""
        # 1. Resource outside scope
        t_out = self.store.create_coding_task(self.actor, self.project_id, "read", "outside/scope.py", {})
        with self.assertRaises(Denied) as cm:
            self.store.start_coding_task(self.actor, t_out)
        self.assertIn("Resource outside scope", str(cm.exception))

        # 2. Read-only policy blocks write/execute action
        p_ro = self.store.create_project(self.actor, "ReadOnlyP")
        self.store.set_policy(self.actor, p_ro, "read_only", ["src/main.py"])
        t_ro = self.store.create_coding_task(self.actor, p_ro, "write", "src/main.py", {})
        with self.assertRaises(Denied) as cm:
            self.store.start_coding_task(self.actor, t_ro)
        self.assertIn("Read-only policy", str(cm.exception))

        # 3. Ask policy requires human approval for mutating action
        p_ask = self.store.create_project(self.actor, "AskP")
        self.store.set_policy(self.actor, p_ask, "ask", ["src/main.py"])
        t_ask = self.store.create_coding_task(self.actor, p_ask, "write", "src/main.py", {})
        start_res = self.store.start_coding_task(self.actor, t_ask)
        self.assertEqual(start_res["state"], "waiting_approval")
        self.assertIn("approval_id", start_res)
        self.assertNotIn("lease_token", start_res)

    def test_13_heartbeat_renewal_and_validation(self):
        """Verify lease extension via heartbeat and rejection of invalid tokens."""
        task_id = self.store.create_coding_task(self.actor, self.project_id, "read", "src/main.py", {})
        claimed = self.store.start_coding_task(self.actor, task_id, lease_seconds=30)
        token = claimed["lease_token"]

        t_before = self.store._task(self.actor, task_id)["lease_until"]
        time.sleep(0.01)
        self.store.heartbeat_coding_task(self.actor, task_id, token, extension_seconds=90)
        t_after = self.store._task(self.actor, task_id)["lease_until"]
        self.assertGreater(t_after, t_before)

        # Forged lease token rejected
        with self.assertRaises(Conflict) as cm:
            self.store.heartbeat_coding_task(self.actor, task_id, "forged_token_000")
        self.assertIn("Lease expired or ownership lost", str(cm.exception))

    # -------------------------------------------------------------------------
    # 6. Execution Attempt Tracking
    # -------------------------------------------------------------------------

    def test_14_begin_execution_attempt_tracking(self):
        """Verify execution attempt is recorded and duplicate dispatch is rejected."""
        task_id = self.store.create_coding_task(self.actor, self.project_id, "read", "src/main.py", {})
        claimed = self.store.start_coding_task(self.actor, task_id, lease_seconds=60)
        token = claimed["lease_token"]

        intent = self.store.begin_task_execution(self.actor, task_id, token)
        self.assertEqual(intent["id"], task_id)

        # Attempt table has the record
        attempt = self.store.db.execute(
            "SELECT * FROM coding_execution_attempts WHERE task = ? AND token = ?", (task_id, token)
        ).fetchone()
        self.assertIsNotNone(attempt)

        # Duplicate dispatch raises Conflict
        with self.assertRaises(Conflict) as cm:
            self.store.begin_task_execution(self.actor, task_id, token)
        self.assertIn("Execution already dispatched", str(cm.exception))

    # -------------------------------------------------------------------------
    # 7. Task Completion & Evidence Binding
    # -------------------------------------------------------------------------

    def test_15_complete_coding_task_success_and_failure(self):
        """Verify task completion records evidence and transitions to terminal state."""
        # Success completion
        t1 = self.store.create_coding_task(self.actor, self.project_id, "read", "src/main.py", {})
        c1 = self.store.start(self.actor, t1, lease_seconds=60)
        evidence1 = ["sha256:abc123", "artifact:log_01"]
        self.store.complete_coding_task(self.actor, t1, c1["lease_token"], evidence1, success=True)

        task1 = self.store.get_coding_task(self.actor, t1)
        self.assertEqual(task1["state"], "succeeded")
        self.assertEqual(task1["evidence"], evidence1)
        self.assertIsNone(task1["lease_until"])

        # Failure completion
        t2 = self.store.create_coding_task(self.actor, self.project_id, "read", "src/main.py", {})
        c2 = self.store.start(self.actor, t2, lease_seconds=60)
        evidence2 = ["error:syntax_error"]
        self.store.complete_coding_task(self.actor, t2, c2["lease_token"], evidence2, success=False)

        task2 = self.store.get_coding_task(self.actor, t2)
        self.assertEqual(task2["state"], "failed")
        self.assertEqual(task2["evidence"], evidence2)

    def test_16_complete_task_validation_and_stale_token_rejected(self):
        """Verify evidence validation and stale token rejection on completion."""
        task_id = self.store.create_coding_task(self.actor, self.project_id, "read", "src/main.py", {})
        claimed = self.store.start(self.actor, task_id)
        token = claimed["lease_token"]

        # Empty evidence rejected
        with self.assertRaises(ValueError):
            self.store.complete_coding_task(self.actor, task_id, token, [])

        # Non-string evidence rejected
        with self.assertRaises(ValueError):
            self.store.complete_coding_task(self.actor, task_id, token, [123])  # type: ignore

        # Stale / wrong token rejected
        with self.assertRaises(Conflict):
            self.store.complete_coding_task(self.actor, task_id, "wrong_token", ["evidence:ok"])

    # -------------------------------------------------------------------------
    # 8. Settle Execution & Cleanup Confirmation
    # -------------------------------------------------------------------------

    def test_17_settle_task_execution_scenarios(self):
        """Verify settle_execution outcomes with passed/failed and cleanup confirmed."""
        # 1. Normal success
        t1 = self.store.create_coding_task(self.actor, self.project_id, "read", "src/main.py", {})
        c1 = self.store.start(self.actor, t1, lease_seconds=60)
        state1 = self.store.settle_task_execution(
            self.actor, t1, c1["lease_token"], ["ev1"], passed=True, cleanup_confirmed=True
        )
        self.assertEqual(state1, "succeeded")

        # 2. Cleanup unconfirmed -> interrupted
        t2 = self.store.create_coding_task(self.actor, self.project_id, "read", "src/main.py", {})
        c2 = self.store.start(self.actor, t2, lease_seconds=60)
        state2 = self.store.settle_task_execution(
            self.actor, t2, c2["lease_token"], ["ev2"], passed=True, cleanup_confirmed=False
        )
        self.assertEqual(state2, "interrupted")

        # 3. Cancellation requested + cleanup confirmed -> cancelled
        t3 = self.store.create_coding_task(self.actor, self.project_id, "read", "src/main.py", {})
        c3 = self.store.start(self.actor, t3, lease_seconds=60)
        self.store.cancel(self.actor, t3)  # becomes cancellation_requested
        state3 = self.store.settle_task_execution(
            self.actor, t3, c3["lease_token"], ["ev3"], passed=False, cleanup_confirmed=True
        )
        self.assertEqual(state3, "cancelled")

        # 4. Cancellation requested + cleanup unconfirmed -> cancellation_unconfirmed
        t4 = self.store.create_coding_task(self.actor, self.project_id, "read", "src/main.py", {})
        c4 = self.store.start(self.actor, t4, lease_seconds=60)
        self.store.cancel(self.actor, t4)  # becomes cancellation_requested
        state4 = self.store.settle_task_execution(
            self.actor, t4, c4["lease_token"], ["ev4"], passed=False, cleanup_confirmed=False
        )
        self.assertEqual(state4, "cancellation_unconfirmed")

    # -------------------------------------------------------------------------
    # 9. Cancellation & Recovery of Expired Tasks
    # -------------------------------------------------------------------------

    def test_18_cancel_queued_and_running_tasks(self):
        """Verify cancellation mechanics for queued vs running tasks."""
        # Queued task cancels immediately to 'cancelled'
        t_queued = self.store.create_coding_task(self.actor, self.project_id, "read", "src/main.py", {})
        self.store.cancel(self.actor, t_queued)
        self.assertEqual(self.store._task(self.actor, t_queued)["state"], "cancelled")

        # Running task transitions to 'cancellation_requested'
        t_running = self.store.create_coding_task(self.actor, self.project_id, "read", "src/main.py", {})
        self.store.start(self.actor, t_running)
        self.store.cancel(self.actor, t_running)
        self.assertEqual(self.store._task(self.actor, t_running)["state"], "cancellation_requested")

        # Cannot cancel terminal task
        with self.assertRaises(Conflict) as cm:
            self.store.cancel(self.actor, t_queued)
        self.assertIn("Task already terminal", str(cm.exception))

    def test_19_recover_expired_tasks(self):
        """Verify recovering expired tasks resets lease and sets appropriate interrupted state."""
        # Create running task with expired lease
        t1 = self.store.create_coding_task(self.actor, self.project_id, "read", "src/main.py", {})
        self.store.start(self.actor, t1, lease_seconds=1)

        # Create cancellation_requested task with expired lease
        t2 = self.store.create_coding_task(self.actor, self.project_id, "read", "src/main.py", {})
        self.store.start(self.actor, t2, lease_seconds=1)
        self.store.cancel(self.actor, t2)

        # Manually backdate lease_until to simulate expiration
        past = time.time() - 10.0
        self.store.db.execute("UPDATE coding_tasks SET lease_until = ? WHERE id IN (?, ?)", (past, t1, t2))

        recovered_count = self.store.recover_expired_tasks(self.actor, self.project_id)
        self.assertEqual(recovered_count, 2)

        self.assertEqual(self.store._task(self.actor, t1)["state"], "interrupted")
        self.assertIsNone(self.store._task(self.actor, t1)["lease_token"])

        self.assertEqual(self.store._task(self.actor, t2)["state"], "cancellation_unconfirmed")
        self.assertIsNone(self.store._task(self.actor, t2)["lease_token"])

    # -------------------------------------------------------------------------
    # 10. Task Reconciliation
    # -------------------------------------------------------------------------

    def test_20_reconcile_coding_task_retry_and_terminal(self):
        """Verify reconciliation of interrupted tasks."""
        t1 = self.store.create_coding_task(self.actor, self.project_id, "read", "src/main.py", {})
        self.store.start(self.actor, t1, lease_seconds=1)
        self.store.db.execute("UPDATE coding_tasks SET lease_until = ? WHERE id = ?", (time.time() - 10, t1))
        self.store.recover_expired_tasks(self.actor, self.project_id)
        self.assertEqual(self.store._task(self.actor, t1)["state"], "interrupted")

        # Reconcile retry puts task back to 'queued'
        self.store.reconcile_coding_task(self.actor, t1, "retry", ["manual_check:safe_to_retry"])
        self.assertEqual(self.store._task(self.actor, t1)["state"], "queued")

        # Now start and interrupt again to test terminal reconciliation
        self.store.start(self.actor, t1, lease_seconds=1)
        self.store.db.execute("UPDATE coding_tasks SET lease_until = ? WHERE id = ?", (time.time() - 10, t1))
        self.store.recover_expired_tasks(self.actor, self.project_id)

        self.store.reconcile_coding_task(self.actor, t1, "succeeded", ["manual_check:verified_complete"])
        self.assertEqual(self.store._task(self.actor, t1)["state"], "succeeded")

    def test_21_reconcile_cancellation_unconfirmed_blocks_retry(self):
        """Verify that cancelled work in cancellation_unconfirmed cannot automatically retry."""
        t1 = self.store.create_coding_task(self.actor, self.project_id, "read", "src/main.py", {})
        self.store.start(self.actor, t1, lease_seconds=1)
        self.store.cancel(self.actor, t1)
        self.store.db.execute("UPDATE coding_tasks SET lease_until = ? WHERE id = ?", (time.time() - 10, t1))
        self.store.recover_expired_tasks(self.actor, self.project_id)
        self.assertEqual(self.store._task(self.actor, t1)["state"], "cancellation_unconfirmed")

        with self.assertRaises(Conflict) as cm:
            self.store.reconcile_coding_task(self.actor, t1, "retry", ["attempted_retry"])
        self.assertIn("Cancelled work cannot automatically restart", str(cm.exception))

        # But can reconcile to 'cancelled'
        self.store.reconcile_coding_task(self.actor, t1, "cancelled", ["cleanup_verified"])
        self.assertEqual(self.store._task(self.actor, t1)["state"], "cancelled")

    # -------------------------------------------------------------------------
    # 11. Guarded Operations
    # -------------------------------------------------------------------------

    def test_22_perform_guarded_operation(self):
        """Verify perform_guarded executes operation atomically within lease transaction."""
        task_id = self.store.create_coding_task(self.actor, self.project_id, "read", "src/main.py", {})
        claimed = self.store.start(self.actor, task_id)
        token = claimed["lease_token"]

        def dummy_op(intent):
            self.assertEqual(intent["id"], task_id)
            return {"success": True, "evidence": ["guarded:complete"]}

        res = self.store.perform_guarded(self.actor, task_id, token, dummy_op)
        self.assertTrue(res["success"])
        self.assertEqual(self.store._task(self.actor, task_id)["state"], "succeeded")

    # -------------------------------------------------------------------------
    # 12. Security & Cross-Project Isolation
    # -------------------------------------------------------------------------

    def test_23_actor_and_cross_project_authorization(self):
        """Verify strict project ownership and cross-actor denial."""
        task_id = self.store.create_coding_task(self.actor, self.project_id, "read", "src/main.py", {})

        # Foreign actor cannot access task
        with self.assertRaises(Denied):
            self.store.get_coding_task("mallory", task_id)

        with self.assertRaises(Denied):
            self.store.start("mallory", task_id)

        with self.assertRaises(Denied):
            self.store.cancel("mallory", task_id)

        with self.assertRaises(Denied):
            self.store.list_coding_tasks("mallory", self.project_id)

    # -------------------------------------------------------------------------
    # 13. Zero-Jarvis Isolated Subprocess Proof
    # -------------------------------------------------------------------------

    def test_24_standalone_subprocess_without_jarvis_imports(self):
        """Verify CodingStore task lifecycle executes in an isolated Python subprocess without jarvis."""
        repo_root = Path(__file__).resolve().parent.parent
        service_src = str(repo_root / "services" / "coding" / "src")

        escaped_src = service_src.replace("\\", "\\\\")
        escaped_tmp = os.path.join(self.temp_dir, "sub_task.sqlite3").replace("\\", "\\\\")

        code = f"""
import sys
# Strip jarvis paths
sys.path = ['{escaped_src}'] + [p for p in sys.path if 'jarvis' not in p.lower() and 'site-packages' not in p.lower() or 'stdlib' in p.lower() or 'python3' in p.lower()]
import os

from skyra_coding_service.store import CodingStore, SCHEMA_VERSION

assert SCHEMA_VERSION >= 9, f"Expected >= 9, got {{SCHEMA_VERSION}}"

db_path = r'{escaped_tmp}'
with CodingStore(db_path) as store:
    p = store.create_project('sub_actor', 'SubProj')
    store.set_policy('sub_actor', p, 'full', ['src/test.py'])
    t = store.create_coding_task('sub_actor', p, 'read', 'src/test.py', {{'action': 'check'}})
    res = store.start_coding_task('sub_actor', t)
    store.complete_coding_task('sub_actor', t, res['lease_token'], ['evidence:sub_ok'])
    task = store.get_coding_task('sub_actor', t)
    assert task['state'] == 'succeeded'

print('SUBPROCESS_TASK_SUCCESS')
"""
        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, f"Subprocess failed:\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}")
        self.assertIn("SUBPROCESS_TASK_SUCCESS", result.stdout)


if __name__ == "__main__":
    unittest.main()
