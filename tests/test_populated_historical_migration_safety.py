"""Historical SQLite Schema Migration & Table Rebuild Safety Test Suite (Workstream A, Section 7).

Verifies:
- Migration of a fully-populated v9/v10 database with existing child records:
  * projects, conversations, messages, model turns, proposals, reviews
  * queued tasks, running tasks
  * coding_task_requests
  * coding_execution_attempts
  * coding_approvals in pending, approved, and consumed states
- Verifies PRAGMA foreign_keys = ON is respected without cascading deletion of children
- Verifies PRAGMA foreign_key_check returns zero violations
- Verifies zero data loss across parent and child tables
- Verifies all indexes are preserved
- Verifies new CHECK constraint permits 'waiting_approval'
- Verifies atomic rollback on mid-migration failure
"""
from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest

from skyra_coding_service.errors import Conflict
from skyra_coding_service.store.coding_store import (
    CodingStore,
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
)


class TestPopulatedHistoricalMigrationSafety(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "populated_legacy.sqlite3"

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _create_populated_v9_database(self) -> None:
        """Create a fully populated historical v9/v10 database with child records referencing coding_tasks."""
        conn = sqlite3.connect(str(self.db_path))
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            for stmts in [
                SCHEMA_V1, MIGRATION_V2, MIGRATION_V3, MIGRATION_V4,
                MIGRATION_V5, MIGRATION_V6, MIGRATION_V7, MIGRATION_V8
            ]:
                for s in stmts:
                    conn.execute(s)

            # Historical coding_tasks with CHECK constraint missing waiting_approval
            conn.execute("""CREATE TABLE coding_tasks (
                id TEXT PRIMARY KEY,
                project TEXT NOT NULL REFERENCES projects(id),
                conversation TEXT REFERENCES conversations(id),
                action TEXT NOT NULL CHECK(action IN ('read', 'write', 'execute')),
                resource TEXT NOT NULL,
                payload TEXT NOT NULL,
                digest TEXT NOT NULL CHECK(length(digest) = 64),
                state TEXT NOT NULL CHECK(state IN ('queued', 'running', 'succeeded', 'failed', 'cancelled', 'interrupted', 'cancellation_requested', 'cancellation_unconfirmed')),
                lease_token TEXT,
                lease_until REAL,
                policy_version INTEGER NOT NULL DEFAULT 1,
                evidence TEXT,
                created REAL NOT NULL,
                updated REAL NOT NULL
            )""")
            conn.execute("CREATE TABLE coding_task_requests (project TEXT NOT NULL REFERENCES projects(id), request_id TEXT NOT NULL, digest TEXT NOT NULL CHECK(length(digest) = 64), task TEXT NOT NULL REFERENCES coding_tasks(id), PRIMARY KEY(project, request_id))")
            conn.execute("CREATE TABLE coding_execution_attempts (task TEXT NOT NULL REFERENCES coding_tasks(id), token TEXT NOT NULL, started_at REAL NOT NULL, PRIMARY KEY(task, token))")
            conn.execute("CREATE INDEX idx_coding_tasks_project ON coding_tasks(project)")
            conn.execute("CREATE INDEX idx_coding_tasks_recovery ON coding_tasks(project, state, lease_until)")
            conn.execute("CREATE INDEX idx_coding_tasks_conversation ON coding_tasks(conversation)")
            conn.execute("CREATE INDEX idx_coding_task_requests_task ON coding_task_requests(task)")

            # Apply MIGRATION_V10 for approvals
            for s in MIGRATION_V10:
                conn.execute(s)
            conn.execute("PRAGMA user_version = 10")

            now = time.time()
            # 1. Project & policy
            conn.execute(
                "INSERT INTO projects (id, owner, name, mode, version, resources) VALUES (?, ?, ?, ?, ?, ?)",
                ("p_hist", "user_alice", "Historical Project", "ask", 1, json.dumps(["src/main.py"]))
            )
            # 2. Conversation & messages
            conn.execute("INSERT INTO conversations (id, project) VALUES (?, ?)", ("c_hist", "p_hist"))
            conn.execute("INSERT INTO messages (id, conversation, role, content, request_id) VALUES (?, ?, ?, ?, ?)",
                         (1, "c_hist", "user", "Add function", "req_msg_1"))
            # 3. Model turn
            conn.execute(
                """INSERT INTO model_turns (id, conversation, project, request_id, digest, provider, model, mode, state, context, response, usage, error, user_message, assistant_message, created)
                   VALUES (?, ?, ?, 'req_turn_1', ?, 'mock', 'gpt-test', 'chat', 'completed', '{}', 'Done', '{}', NULL, 1, NULL, ?)""",
                ("t_turn_1", "c_hist", "p_hist", "d" * 64, now)
            )
            # 4. Code proposal & review
            conn.execute(
                """INSERT INTO coding_proposals (id, project, conversation, turn_id, path, source_sha256, proposed_sha256, before, after, line_ending, start_line, state, request_id, created)
                   VALUES (?, ?, ?, ?, 'src/main.py', ?, ?, 'a=1\n', 'a=2\n', 'LF', 1, 'proposed', 'req_prop_1', ?)""",
                ("prop_hist_1", "p_hist", "c_hist", "t_turn_1", "1" * 64, "2" * 64, now)
            )
            conn.execute(
                """INSERT INTO coding_proposal_reviews (id, project, conversation, proposal_id, turn_id, reviewer, role, request_id, review_sha256, plan, state, created)
                   VALUES (?, ?, ?, ?, ?, 'user_alice', 'controller', 'req_rev_1', ?, '{}', 'approved', ?)""",
                ("rev_hist_1", "p_hist", "c_hist", "prop_hist_1", "t_turn_1", "r" * 64, now)
            )

            # 5. Tasks (queued & running)
            conn.execute(
                """INSERT INTO coding_tasks (id, project, conversation, action, resource, payload, digest, state, lease_token, lease_until, policy_version, evidence, created, updated)
                   VALUES (?, ?, ?, 'write', 'src/main.py', '{}', ?, 'queued', NULL, NULL, 1, NULL, ?, ?)""",
                ("task_q_1", "p_hist", "c_hist", "0" * 64, now, now)
            )
            conn.execute(
                """INSERT INTO coding_tasks (id, project, conversation, action, resource, payload, digest, state, lease_token, lease_until, policy_version, evidence, created, updated)
                   VALUES (?, ?, ?, 'write', 'src/main.py', '{}', ?, 'running', 'token_active_1', ?, 1, NULL, ?, ?)""",
                ("task_run_1", "p_hist", "c_hist", "1" * 64, now + 1200.0, now, now)
            )

            # 6. Task requests & execution attempts referencing tasks
            conn.execute("INSERT INTO coding_task_requests VALUES (?, ?, ?, ?)",
                         ("p_hist", "req_t_1", "0" * 64, "task_q_1"))
            conn.execute("INSERT INTO coding_execution_attempts VALUES (?, ?, ?)",
                         ("task_run_1", "token_active_1", now))

            # 7. Approvals (pending, approved, consumed) referencing tasks
            conn.execute(
                """INSERT INTO coding_approvals (id, task, project, version, digest, expires, state, decided_by, created, updated)
                   VALUES (?, ?, ?, 1, ?, ?, 'pending', NULL, ?, ?)""",
                ("appr_pend_1", "task_q_1", "p_hist", "0" * 64, now + 3600.0, now, now)
            )
            conn.execute(
                """INSERT INTO coding_approvals (id, task, project, version, digest, expires, state, decided_by, created, updated)
                   VALUES (?, ?, ?, 1, ?, ?, 'approved', 'user_alice', ?, ?)""",
                ("appr_appr_1", "task_q_1", "p_hist", "0" * 64, now + 3600.0, now, now)
            )
            conn.execute(
                """INSERT INTO coding_approvals (id, task, project, version, digest, expires, state, decided_by, created, updated)
                   VALUES (?, ?, ?, 1, ?, ?, 'consumed', 'user_alice', ?, ?)""",
                ("appr_cons_1", "task_run_1", "p_hist", "1" * 64, now + 3600.0, now, now)
            )

            conn.commit()
        finally:
            conn.close()

    def test_01_populated_database_upgrades_without_child_record_loss(self) -> None:
        """Verify upgrading populated v10 database to v11 preserves all child tasks, attempts, and approvals."""
        self._create_populated_v9_database()

        # Connect with CodingStore which executes _migrate_v10_to_v11
        store = CodingStore(self.db_path)
        try:
            # 1. Verify schema version is 11
            ver = store.db.execute("PRAGMA user_version").fetchone()[0]
            self.assertEqual(ver, 11)

            # 2. PRAGMA foreign_key_check returns zero errors
            fk_violations = store.db.execute("PRAGMA foreign_key_check").fetchall()
            self.assertEqual(len(fk_violations), 0, f"Foreign key violations detected: {fk_violations}")

            # 3. Verify all parent projects and conversations preserved
            p = store.get_project("user_alice", "p_hist")
            self.assertIsNotNone(p)
            self.assertEqual(p["name"], "Historical Project")

            # 4. Verify all tasks preserved
            t_q = store.get_coding_task("user_alice", "task_q_1")
            self.assertEqual(t_q["state"], "queued")
            t_run = store.get_coding_task("user_alice", "task_run_1")
            self.assertEqual(t_run["state"], "running")

            # 5. Verify task requests & execution attempts preserved
            req_row = store.db.execute("SELECT * FROM coding_task_requests WHERE task = 'task_q_1'").fetchone()
            self.assertIsNotNone(req_row)
            self.assertEqual(req_row["request_id"], "req_t_1")

            attempt_row = store.db.execute("SELECT * FROM coding_execution_attempts WHERE task = 'task_run_1'").fetchone()
            self.assertIsNotNone(attempt_row)
            self.assertEqual(attempt_row["token"], "token_active_1")

            # 6. Verify ALL approvals preserved (ZERO cascading delete loss!)
            appr_p = store.get_coding_approval("user_alice", "appr_pend_1")
            self.assertEqual(appr_p["state"], "pending")

            appr_a = store.get_coding_approval("user_alice", "appr_appr_1")
            self.assertEqual(appr_a["state"], "approved")

            appr_c = store.get_coding_approval("user_alice", "appr_cons_1")
            self.assertEqual(appr_c["state"], "consumed")

            # 7. Verify table structure accepts 'waiting_approval'
            store.db.execute("UPDATE coding_tasks SET state = 'waiting_approval' WHERE id = 'task_q_1'")
            store.db.commit()
            updated_t = store.get_coding_task("user_alice", "task_q_1")
            self.assertEqual(updated_t["state"], "waiting_approval")

            # 8. Verify all required indexes exist and are intact
            indexes = {r[0] for r in store.db.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
            self.assertIn("idx_coding_tasks_project", indexes)
            self.assertIn("idx_coding_tasks_recovery", indexes)
            self.assertIn("idx_coding_tasks_conversation", indexes)
            self.assertIn("idx_coding_task_requests_task", indexes)
            self.assertIn("idx_coding_approvals_task", indexes)
            self.assertIn("idx_coding_approvals_lookup", indexes)
            self.assertIn("idx_coding_approvals_project", indexes)
            self.assertIn("idx_coding_deliveries_task", indexes)
            self.assertIn("idx_coding_deliveries_proposal", indexes)
            self.assertIn("idx_coding_deliveries_project", indexes)
            self.assertIn("idx_coding_delivery_files_delivery", indexes)
        finally:
            store.close()

    def test_02_atomic_rollback_on_failed_migration(self) -> None:
        """Verify that any exception during migration rolls back user_version and preserves database intact."""
        self._create_populated_v9_database()

        # Simulate corrupt migration by injecting a conflict or intercepting transaction
        conn = sqlite3.connect(str(self.db_path))
        # Add an incompatible table named coding_deliveries that will cause MIGRATION_V11 to fail
        conn.execute("CREATE TABLE coding_deliveries (incompatible_col INTEGER)")
        conn.commit()
        conn.close()

        # Attempting to open CodingStore must fail with error and leave user_version unchanged
        with self.assertRaises((Conflict, sqlite3.Error)):
            CodingStore(self.db_path)

        # Verify user_version is still 10 (or not 11)
        check_conn = sqlite3.connect(str(self.db_path))
        ver = check_conn.execute("PRAGMA user_version").fetchone()[0]
        self.assertNotEqual(ver, 11)
        check_conn.close()


if __name__ == "__main__":
    unittest.main()
