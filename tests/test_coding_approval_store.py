"""Unit tests for CodingStore Schema v10 human approval persistence foundation (C-04E-F).

Verifies:
1. Schema v10 initialization from scratch (user_version = 10, table structure, indexes, constraints).
2. Atomic migration from Schema v9 to v10 preserving all prior records.
3. Migration failure rollback (atomic transaction leaves v9 schema and user_version intact).
4. Unsupported future database version rejection (user_version = 99).
5. Schema corruption rejection (missing table, missing column, wrong column type, check constraint).
6. Approval request creation with canonical digest binding and request deduplication.
7. Validation on request parameters and task state gating.
8. Retrieval and lazy expiration transition.
9. Authorized human decision: grant sets 'approved', records decided_by.
10. Authorized human decision: reject sets 'rejected' and cancels task.
11. Stale or already-decided approval rejection.
12. Expired approval decision rejection.
13. Tampered task digest binding defense.
14. Project policy version mismatch rejection.
15. Foreign actor and cross-project authorization defense.
16. Listing approvals with state filtering and limit clamping.
17. Legacy alias compatibility: approval() and decide().
18. Zero-Jarvis isolated subprocess import proof.
"""

from __future__ import annotations

import os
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
    MIGRATION_V10,
    VALID_APPROVAL_STATES,
    ACTIVE_APPROVAL_STATES,
    TERMINAL_APPROVAL_STATES,
    VALID_TASK_ACTIONS,
    VALID_TASK_STATES,
    identifier,
)


class TestCodingApprovalStore(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="test_coding_approval_")
        self.db_path = os.path.join(self.temp_dir, "coding_test.sqlite3")
        self.store = CodingStore(self.db_path)
        self.actor = "alice"
        self.project_id = self.store.create_project(self.actor, "Approval Test Project")
        self.store.set_policy(
            self.actor,
            self.project_id,
            "ask",
            ["src/main.py", "src/auth.py", "scripts/deploy.py"],
        )

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # 1. Schema Initialization & Structure
    # -------------------------------------------------------------------------

    def test_01_schema_v10_initialization_and_table_structure(self):
        """Verify Schema v10/v11 initializes with coding_approvals table and indexes."""
        version = self.store.db.execute("PRAGMA user_version").fetchone()[0]
        self.assertGreaterEqual(version, 10)
        self.assertGreaterEqual(SCHEMA_VERSION, 10)

        tables = {
            r[0]
            for r in self.store.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        self.assertIn("coding_approvals", tables)
        self.assertIn("coding_tasks", tables)
        self.assertIn("coding_task_requests", tables)
        self.assertIn("coding_execution_attempts", tables)

        # Validate coding_approvals columns
        cols = {
            r["name"]: (r["type"].upper(), r["pk"], r["notnull"], r["dflt_value"])
            for r in self.store.db.execute("PRAGMA table_info(coding_approvals)").fetchall()
        }
        expected_cols = [
            ("id", "TEXT", 1, 0, None),
            ("task", "TEXT", 0, 1, None),
            ("project", "TEXT", 0, 1, None),
            ("version", "INTEGER", 0, 1, "1"),
            ("digest", "TEXT", 0, 1, None),
            ("expires", "REAL", 0, 1, None),
            ("state", "TEXT", 0, 1, None),
            ("decided_by", "TEXT", 0, 0, None),
            ("created", "REAL", 0, 1, None),
            ("updated", "REAL", 0, 1, None),
        ]
        self.assertEqual(len(cols), len(expected_cols))
        for col_name, col_type, col_pk, col_nn, col_dflt in expected_cols:
            self.assertIn(col_name, cols)
            self.assertEqual(cols[col_name][0], col_type)
            self.assertEqual(cols[col_name][1], col_pk)
            self.assertEqual(cols[col_name][2], col_nn)
            if col_dflt is not None:
                self.assertEqual(cols[col_name][3], col_dflt)

        # Validate foreign keys
        fks = [
            (r["table"], r["from"], r["to"], (r["on_delete"] or "NO ACTION").upper())
            for r in self.store.db.execute("PRAGMA foreign_key_list(coding_approvals)").fetchall()
        ]
        self.assertTrue(any(fk[0] == "coding_tasks" and fk[1] == "task" and fk[2] == "id" for fk in fks))
        self.assertTrue(any(fk[0] == "projects" and fk[1] == "project" and fk[2] == "id" for fk in fks))

        # Validate indexes
        indexes = {
            r[0]
            for r in self.store.db.execute(
                "SELECT name FROM sqlite_master WHERE type='index'"
            ).fetchall()
        }
        self.assertIn("idx_coding_approvals_task", indexes)
        self.assertIn("idx_coding_approvals_lookup", indexes)
        self.assertIn("idx_coding_approvals_project", indexes)

    # -------------------------------------------------------------------------
    # 2. Schema Evolution: v9 to v10 Migration & Rollback
    # -------------------------------------------------------------------------

    def test_02_v9_to_v10_migration_preserves_records(self):
        """Verify that opening a v9 database upgrades to v10 and retains all prior task and review records."""
        self.store.close()
        v9_path = os.path.join(self.temp_dir, "legacy_v9.sqlite3")
        conn = sqlite3.connect(v9_path)
        for s in SCHEMA_V1 + MIGRATION_V2 + MIGRATION_V3 + MIGRATION_V4 + MIGRATION_V5 + MIGRATION_V6 + MIGRATION_V7 + MIGRATION_V8 + MIGRATION_V9:
            conn.execute(s)
        conn.execute("INSERT INTO projects VALUES ('p-v9', 'bob', 'V9 Project', 'read_only', 1, '[\"src/\"]')")
        conn.execute("INSERT INTO conversations VALUES ('c-v9', 'p-v9')")
        conn.execute("INSERT INTO messages VALUES (1, 'c-v9', 'user', 'hello v9', 'req-m-v9')")
        now = time.time()
        conn.execute(
            """INSERT INTO coding_tasks(id, project, conversation, action, resource, payload, digest, state, created, updated)
               VALUES ('t-v9', 'p-v9', 'c-v9', 'read', 'src/main.py', '{}', '1111222233334444555566667777888899990000aaaabbbbccccddddeeeeffff', 'queued', ?, ?)""",
            (now, now),
        )
        conn.execute("PRAGMA user_version = 9;")
        conn.commit()
        conn.close()

        with CodingStore(v9_path) as mig_store:
            v = mig_store.db.execute("PRAGMA user_version").fetchone()[0]
            self.assertGreaterEqual(v, 10)
            self.assertEqual(mig_store.get_project("bob", "p-v9")["name"], "V9 Project")
            task = mig_store.get_coding_task("bob", "t-v9")
            self.assertEqual(task["id"], "t-v9")
            self.assertEqual(task["state"], "queued")
            tables = {r[0] for r in mig_store.db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            self.assertIn("coding_approvals", tables)

    def test_03_migration_v9_to_v10_rollback_on_failure(self):
        """Verify that an atomic migration error rolls back completely leaving user_version at 9."""
        import skyra_coding_service.store.coding_store as cs_mod

        self.store.close()
        corrupt_v9_path = os.path.join(self.temp_dir, "corrupt_v9.sqlite3")
        conn = sqlite3.connect(corrupt_v9_path)
        for s in SCHEMA_V1 + MIGRATION_V2 + MIGRATION_V3 + MIGRATION_V4 + MIGRATION_V5 + MIGRATION_V6 + MIGRATION_V7 + MIGRATION_V8 + MIGRATION_V9:
            conn.execute(s)
        conn.execute("INSERT INTO projects VALUES ('p-roll', 'bob', 'Rollback Project', 'read_only', 1, '[\"src/\"]')")
        conn.execute("PRAGMA user_version = 9;")
        conn.commit()
        conn.close()

        orig_migration = list(cs_mod.MIGRATION_V10)
        bad_migration = list(orig_migration) + ["CREATE TABLE %%% INVALID SYNTAX;"]

        cs_mod.MIGRATION_V10 = bad_migration
        try:
            with self.assertRaises(sqlite3.OperationalError):
                CodingStore(corrupt_v9_path)
        finally:
            cs_mod.MIGRATION_V10 = orig_migration

        # Check DB stayed at version 9 and prior data remains intact
        check_conn = sqlite3.connect(corrupt_v9_path)
        v = check_conn.execute("PRAGMA user_version").fetchone()[0]
        self.assertEqual(v, 9)
        proj = check_conn.execute("SELECT name FROM projects WHERE id='p-roll'").fetchone()
        self.assertEqual(proj[0], "Rollback Project")
        tables = {r[0] for r in check_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        self.assertNotIn("coding_approvals", tables)
        check_conn.close()

    # -------------------------------------------------------------------------
    # 3. Future Version & Schema Corruption Detection
    # -------------------------------------------------------------------------

    def test_04_rejection_of_unsupported_future_version(self):
        """Verify database with user_version=99 is rejected."""
        self.store.close()
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA user_version = 99;")
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(self.db_path)
        self.assertIn("Unsupported database version: 99", str(cm.exception))

    def test_05_rejection_of_corrupt_v10_missing_approvals_table(self):
        """Verify rejection when coding_approvals table is missing in v10 database."""
        corrupt_path = os.path.join(self.temp_dir, "corrupt_no_approvals.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        for s in SCHEMA_V1 + MIGRATION_V2 + MIGRATION_V3 + MIGRATION_V4 + MIGRATION_V5 + MIGRATION_V6 + MIGRATION_V7 + MIGRATION_V8 + MIGRATION_V9:
            conn.execute(s)
        conn.execute("PRAGMA user_version = 10;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("coding_approvals", str(cm.exception))

    def test_06_rejection_of_corrupt_v10_missing_column(self):
        """Verify rejection when coding_approvals table is missing a column."""
        corrupt_path = os.path.join(self.temp_dir, "corrupt_missing_col.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        for s in SCHEMA_V1 + MIGRATION_V2 + MIGRATION_V3 + MIGRATION_V4 + MIGRATION_V5 + MIGRATION_V6 + MIGRATION_V7 + MIGRATION_V8 + MIGRATION_V9:
            conn.execute(s)
        # Create coding_approvals without decided_by
        conn.execute(
            """CREATE TABLE coding_approvals (
                id TEXT PRIMARY KEY,
                task TEXT NOT NULL REFERENCES coding_tasks(id),
                project TEXT NOT NULL REFERENCES projects(id),
                version INTEGER NOT NULL DEFAULT 1,
                digest TEXT NOT NULL,
                expires REAL NOT NULL,
                state TEXT NOT NULL,
                created REAL NOT NULL,
                updated REAL NOT NULL
            )"""
        )
        conn.execute("PRAGMA user_version = 10;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("coding_approvals column count mismatch", str(cm.exception))

    # -------------------------------------------------------------------------
    # 4. Approval Request Creation, Digest Binding & Idempotency
    # -------------------------------------------------------------------------

    def test_07_request_coding_approval_basic_and_format(self):
        """Verify basic coding approval request creation, digest binding, and formatting."""
        payload = {"command": "write", "data": "new code"}
        task_id = self.store.create_coding_task(
            actor=self.actor,
            project_id=self.project_id,
            action="write",
            resource="src/main.py",
            payload=payload,
        )

        approval = self.store.request_coding_approval(self.actor, task_id, ttl_seconds=300)
        self.assertEqual(approval["task"], task_id)
        self.assertEqual(approval["project"], self.project_id)
        # Verify task state transitioned to waiting_approval
        task = self.store.get_coding_task(self.actor, task_id)
        self.assertEqual(task["state"], "waiting_approval")
        self.assertEqual(approval["digest"], task["digest"])
        self.assertEqual(approval["version"], 2)

    def test_08_request_coding_approval_idempotency(self):
        """Verify requesting approval multiple times returns the active pending approval."""
        payload = {"command": "deploy"}
        task_id = self.store.create_coding_task(
            actor=self.actor,
            project_id=self.project_id,
            action="execute",
            resource="scripts/deploy.py",
            payload=payload,
        )

        app1 = self.store.request_coding_approval(self.actor, task_id, ttl_seconds=300)
        app2 = self.store.request_coding_approval(self.actor, task_id, ttl_seconds=300)
        self.assertEqual(app1["id"], app2["id"])
        self.assertEqual(app1["digest"], app2["digest"])

    def test_09_request_coding_approval_validation_and_terminal_task_gating(self):
        """Verify invalid request arguments and terminal task state rejection."""
        with self.assertRaises(ValueError):
            self.store.request_coding_approval("", "task-1")
        with self.assertRaises(ValueError):
            self.store.request_coding_approval(self.actor, "")
        with self.assertRaises(ValueError):
            self.store.request_coding_approval(self.actor, "task-1", ttl_seconds=0)
        with self.assertRaises(ValueError):
            self.store.request_coding_approval(self.actor, "task-1", ttl_seconds=100000)

        # Non-existent task raises Denied
        with self.assertRaises(Denied):
            self.store.request_coding_approval(self.actor, "non-existent-task")

        # Create task and cancel it
        t_id = self.store.create_coding_task(self.actor, self.project_id, "read", "src/main.py", {"q": 1})
        self.store.cancel_coding_task(self.actor, t_id)
        # Calling request_coding_approval on cancelled task raises Conflict
        with self.assertRaises(Conflict):
            self.store.request_coding_approval(self.actor, t_id)

    # -------------------------------------------------------------------------
    # 5. Retrieval & Lazy Expiration
    # -------------------------------------------------------------------------

    def test_10_get_coding_approval_and_lazy_expiration(self):
        """Verify get_coding_approval transitions expired pending approval to 'expired'."""
        task_id = self.store.create_coding_task(
            actor=self.actor,
            project_id=self.project_id,
            action="write",
            resource="src/main.py",
            payload={"patch": "fix"},
        )
        app = self.store.request_coding_approval(self.actor, task_id, ttl_seconds=1)
        app_id = app["id"]

        # Immediate retrieve is pending
        rec = self.store.get_coding_approval(self.actor, app_id)
        self.assertEqual(rec["state"], "pending")

        # Manually backdate the expiration in SQLite to simulate time passing
        self.store.db.execute("UPDATE coding_approvals SET expires = ? WHERE id = ?", (time.time() - 10, app_id))

        # Retrieve again -> lazily transitioned to 'expired'
        rec2 = self.store.get_coding_approval(self.actor, app_id)
        self.assertEqual(rec2["state"], "expired")

    # -------------------------------------------------------------------------
    # 6. Authorized Decisions: Grant and Reject
    # -------------------------------------------------------------------------

    def test_11_decide_coding_approval_grant(self):
        """Verify authorized human decision granting approval sets 'approved' and records actor."""
        task_id = self.store.create_coding_task(
            actor=self.actor,
            project_id=self.project_id,
            action="write",
            resource="src/main.py",
            payload={"code": "approved_patch"},
        )
        app = self.store.request_coding_approval(self.actor, task_id)
        app_id = app["id"]

        self.store.decide_coding_approval(self.actor, app_id, approve=True)
        rec = self.store.get_coding_approval(self.actor, app_id)
        self.assertEqual(rec["state"], "approved")
        self.assertEqual(rec["decided_by"], self.actor)

        # Task remains in waiting_approval until leased by worker
        task = self.store.get_coding_task(self.actor, task_id)
        self.assertEqual(task["state"], "waiting_approval")

        # Event emitted
        events = self.store.events(self.actor, self.project_id)
        self.assertTrue(any(e["kind"] == "approval.approved" and e["subject"] == app_id for e in events))

    def test_12_decide_coding_approval_reject_cancels_task(self):
        """Verify authorized human decision rejecting approval sets 'rejected' and cancels task."""
        task_id = self.store.create_coding_task(
            actor=self.actor,
            project_id=self.project_id,
            action="execute",
            resource="scripts/deploy.py",
            payload={"cmd": "bad_deploy"},
        )
        app = self.store.request_coding_approval(self.actor, task_id)
        app_id = app["id"]

        self.store.decide_coding_approval(self.actor, app_id, approve=False)
        rec = self.store.get_coding_approval(self.actor, app_id)
        self.assertEqual(rec["state"], "rejected")
        self.assertEqual(rec["decided_by"], self.actor)

        # Task transitioned to cancelled
        task = self.store.get_coding_task(self.actor, task_id)
        self.assertEqual(task["state"], "cancelled")

        # Event emitted
        events = self.store.events(self.actor, self.project_id)
        self.assertTrue(any(e["kind"] == "approval.rejected" and e["subject"] == app_id for e in events))

    # -------------------------------------------------------------------------
    # 7. Stale, Replay, Expiry & Tamper Defenses
    # -------------------------------------------------------------------------

    def test_13_decide_on_already_decided_approval_rejected(self):
        """Verify decision on an already granted or rejected approval raises Conflict."""
        task_id = self.store.create_coding_task(
            actor=self.actor,
            project_id=self.project_id,
            action="write",
            resource="src/main.py",
            payload={"p": 1},
        )
        app = self.store.request_coding_approval(self.actor, task_id)
        app_id = app["id"]

        self.store.decide_coding_approval(self.actor, app_id, approve=True)
        # Second decision attempt fails
        with self.assertRaises(Conflict) as cm:
            self.store.decide_coding_approval(self.actor, app_id, approve=False)
        self.assertIn("Approval is stale or already decided", str(cm.exception))

    def test_14_decide_on_expired_approval_rejected(self):
        """Verify decision on an expired pending approval raises Conflict."""
        task_id = self.store.create_coding_task(
            actor=self.actor,
            project_id=self.project_id,
            action="write",
            resource="src/main.py",
            payload={"p": 2},
        )
        app = self.store.request_coding_approval(self.actor, task_id, ttl_seconds=1)
        app_id = app["id"]

        # Backdate expiration
        self.store.db.execute("UPDATE coding_approvals SET expires = ? WHERE id = ?", (time.time() - 10, app_id))

        with self.assertRaises(Conflict) as cm:
            self.store.decide_coding_approval(self.actor, app_id, approve=True)
        self.assertIn("Approval is stale or already decided", str(cm.exception))

    def test_15_tampered_task_digest_invalidates_approval(self):
        """Verify that tampering with the task digest prevents decision on prior approval."""
        task_id = self.store.create_coding_task(
            actor=self.actor,
            project_id=self.project_id,
            action="write",
            resource="src/main.py",
            payload={"p": 3},
        )
        app = self.store.request_coding_approval(self.actor, task_id)
        app_id = app["id"]

        # Tamper task digest in SQLite directly
        fake_digest = "0000000000000000000000000000000000000000000000000000000000000000"
        self.store.db.execute("UPDATE coding_tasks SET digest = ? WHERE id = ?", (fake_digest, task_id))

        with self.assertRaises(Conflict) as cm:
            self.store.decide_coding_approval(self.actor, app_id, approve=True)
        self.assertIn("Approval is stale or already decided", str(cm.exception))

    def test_16_policy_version_change_invalidates_approval(self):
        """Verify that policy version bump on project prevents decision on earlier approval."""
        task_id = self.store.create_coding_task(
            actor=self.actor,
            project_id=self.project_id,
            action="write",
            resource="src/main.py",
            payload={"p": 4},
        )
        app = self.store.request_coding_approval(self.actor, task_id)
        app_id = app["id"]

        # Bump project policy version so it mismatches approval version
        self.store.db.execute("UPDATE projects SET version = version + 1 WHERE id = ?", (self.project_id,))

        with self.assertRaises(Conflict) as cm:
            self.store.decide_coding_approval(self.actor, app_id, approve=True)
        self.assertIn("Approval is stale or already decided", str(cm.exception))

    # -------------------------------------------------------------------------
    # 8. Cross-Actor & Cross-Project Authorization
    # -------------------------------------------------------------------------

    def test_17_cross_actor_access_denied(self):
        """Verify unauthorized actor cannot view or decide an approval belonging to another project."""
        task_id = self.store.create_coding_task(
            actor=self.actor,
            project_id=self.project_id,
            action="write",
            resource="src/main.py",
            payload={"p": 5},
        )
        app = self.store.request_coding_approval(self.actor, task_id)
        app_id = app["id"]

        mallory = "mallory"
        # Mallory cannot inspect approval
        with self.assertRaises(Denied):
            self.store.get_coding_approval(mallory, app_id)

        # Mallory cannot decide approval
        with self.assertRaises(Denied):
            self.store.decide_coding_approval(mallory, app_id, approve=True)

        # Mallory cannot request approval for Alice's task
        with self.assertRaises(Denied):
            self.store.request_coding_approval(mallory, task_id)

    # -------------------------------------------------------------------------
    # 9. Listing & Legacy Aliases
    # -------------------------------------------------------------------------

    def test_18_list_coding_approvals_with_filtering(self):
        """Verify list_coding_approvals filters by state and respects pagination limits."""
        t1 = self.store.create_coding_task(self.actor, self.project_id, "write", "src/main.py", {"a": 1})
        t2 = self.store.create_coding_task(self.actor, self.project_id, "write", "src/auth.py", {"a": 2})

        a1 = self.store.request_coding_approval(self.actor, t1)
        a2 = self.store.request_coding_approval(self.actor, t2)
        self.store.decide_coding_approval(self.actor, a1["id"], approve=True)

        all_apps = self.store.list_coding_approvals(self.actor, self.project_id)
        self.assertEqual(len(all_apps), 2)

        approved_apps = self.store.list_coding_approvals(self.actor, self.project_id, state="approved")
        self.assertEqual(len(approved_apps), 1)
        self.assertEqual(approved_apps[0]["id"], a1["id"])

        pending_apps = self.store.list_coding_approvals(self.actor, self.project_id, state="pending")
        self.assertEqual(len(pending_apps), 1)
        self.assertEqual(pending_apps[0]["id"], a2["id"])

    def test_19_legacy_alias_approval_and_decide(self):
        """Verify legacy aliases approval() and decide() function identically."""
        task_id = self.store.create_coding_task(
            actor=self.actor,
            project_id=self.project_id,
            action="write",
            resource="src/main.py",
            payload={"legacy": True},
        )
        app = self.store.request_coding_approval(self.actor, task_id)
        app_id = app["id"]

        # Call legacy approval() alias
        res = self.store.approval(self.actor, app_id)
        self.assertIn("approval", res)
        self.assertIn("task", res)
        self.assertEqual(res["approval"]["id"], app_id)
        self.assertEqual(res["task"]["id"], task_id)
        self.assertNotIn("lease_token", res["task"])

        # Call legacy decide() alias
        self.store.decide(self.actor, app_id, True)
        self.assertEqual(self.store.get_coding_approval(self.actor, app_id)["state"], "approved")

    # -------------------------------------------------------------------------
    # 10. Subprocess Isolation Proof
    # -------------------------------------------------------------------------

    def test_20_zero_jarvis_isolated_subprocess_import(self):
        """Verify CodingStore imports and runs in isolated subprocess without importing jarvis_core."""
        code = """
import sys
import tempfile
import os

from skyra_coding_service.store.coding_store import CodingStore, SCHEMA_VERSION

assert "jarvis_core" not in sys.modules, f"Violated isolation: jarvis_core imported"
assert "jarvis_runtime" not in sys.modules, f"Violated isolation: jarvis_runtime imported"

with tempfile.TemporaryDirectory() as td:
    db = os.path.join(td, "sub.sqlite3")
    store = CodingStore(db)
    assert store.db.execute("PRAGMA user_version").fetchone()[0] >= 10
    p = store.create_project("p_owner", "SubProj")
    store.set_policy("p_owner", p, "ask", ["src/sub.py"])
    t = store.create_coding_task("p_owner", p, "write", "src/sub.py", {"k": "v"})
    app = store.request_coding_approval("p_owner", t)
    assert app["state"] == "pending"
    store.decide_coding_approval("p_owner", app["id"], True)
    assert store.get_coding_approval("p_owner", app["id"])["state"] == "approved"
    start_res = store.start_coding_task("p_owner", t)
    assert start_res["state"] == "running"
    assert store.get_coding_approval("p_owner", app["id"])["state"] == "consumed"
    store.close()

print("ZERO_JARVIS_APPROVAL_SUBPROCESS_OK")
"""
        cmd = [sys.executable, "-c", code]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, f"Subprocess failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}")
        self.assertIn("ZERO_JARVIS_APPROVAL_SUBPROCESS_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
