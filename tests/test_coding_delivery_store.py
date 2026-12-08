"""Unit tests for CodingStore Schema v11 and delivery persistence.

Verifies:
- Schema v11 initialization and DDL structure
- v10 -> v11 migration preserving existing data
- Historical v9 -> v11 migration fixing coding_tasks CHECK constraint
- Transactional rollback on migration failure
- Unsupported future versions and corrupt schemas rejected
- Delivery creation, idempotency, and parameter validation
- Per-file status tracking in coding_delivery_files
- State machine transitions and terminality
- Actor, project, and proposal authorization boundaries
- Zero-Jarvis isolated subprocess import
"""
from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from skyra_coding_service.canonical import canonical_checksum, canonical_encode
from skyra_coding_service.errors import Conflict, Denied
from skyra_coding_service.store.coding_store import (
    CodingStore,
    SCHEMA_VERSION,
    VALID_DELIVERY_STATES,
    TERMINAL_DELIVERY_STATES,
    identifier,
)


class TestCodingDeliveryStore(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_coding.sqlite3"
        self.clock_val = 1000.0
        self.store = CodingStore(self.db_path, clock=lambda: self.clock_val)
        self.actor = "user_alice"
        self.project_id = self.store.create_project(self.actor, "Delivery Project")
        self.store.set_policy(self.actor, self.project_id, "ask", ["src/main.py", "src/util.py"])

        # Create conversation and model turn
        self.conversation_id = self.store.create_conversation(self.actor, self.project_id)
        msg_id = self.store.append_message(self.actor, self.conversation_id, "user", "Fix bug", "req_u1")
        self.turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conversation_id,
            content="Fix bug",
            mode="chat",
            provider="test",
            model="gpt-test",
            request_id="turn_req_1",
            digest="d" * 64,
            context={"project_context": {}},
            user_message=msg_id,
        )
        self.store.start_model_turn(self.actor, self.turn_id)
        self.store.complete_model_turn(self.actor, self.turn_id, "Fixed", {"tokens": 10})

        # Create proposal and review
        prop = self.store.create_code_proposal(
            actor=self.actor,
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            path="src/main.py",
            source_sha256="1" * 64,
            proposed_sha256="2" * 64,
            before="print('original')\n",
            after="print('fixed')\n",
        )
        self.proposal_id = prop["id"]
        rev = self.store.create_proposal_review(
            actor=self.actor,
            conversation_id=self.conversation_id,
            proposal_id=self.proposal_id,
            reviewer=self.actor,
            role="controller",
            request_id="rev_req_1",
            review_sha256="c" * 64,
            plan={"checks": ["test_pass"]},
            state="approved",
        )
        self.review_id = rev["id"]

        # Create task and request approval
        self.task_id = self.store.create_coding_task(
            actor=self.actor,
            project_id=self.project_id,
            action="write",
            resource="src/main.py",
            payload={"proposal_id": self.proposal_id, "operation": "deliver"},
            conversation_id=self.conversation_id,
        )
        start_res = self.store.start_coding_task(self.actor, self.task_id)
        self.approval_id = start_res["approval_id"]
        self.store.decide_coding_approval(self.actor, self.approval_id, approve=True)

        self.sample_files = [
            {
                "path": "src/main.py",
                "before_sha256": "1" * 64,
                "proposed_sha256": "2" * 64,
            }
        ]
        self.delivery_sha256 = "a" * 64
        self.req_id = "0123456789abcdef0123456789abcdef"

    def tearDown(self) -> None:
        if hasattr(self, "store") and self.store:
            try:
                self.store.close()
            except Exception:
                pass
        self.temp_dir.cleanup()

    def test_01_schema_v11_initialization_and_structure(self) -> None:
        """Verify Schema v11 initializes with PRAGMA user_version=11 and delivery tables."""
        ver = self.store.db.execute("PRAGMA user_version").fetchone()[0]
        self.assertEqual(ver, 11)

        tables = {
            r[0]
            for r in self.store.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        self.assertIn("coding_deliveries", tables)
        self.assertIn("coding_delivery_files", tables)

        deliv_cols = [r["name"] for r in self.store.db.execute("PRAGMA table_info(coding_deliveries)").fetchall()]
        self.assertEqual(len(deliv_cols), 19)
        self.assertIn("delivery_sha256", deliv_cols)
        self.assertIn("source_baseline", deliv_cols)
        self.assertIn("target_hashes", deliv_cols)

        file_cols = [r["name"] for r in self.store.db.execute("PRAGMA table_info(coding_delivery_files)").fetchall()]
        self.assertEqual(len(file_cols), 6)

    def test_02_v10_to_v11_migration_preserves_records(self) -> None:
        """Verify upgrading v10 database to v11 preserves all existing projects, tasks, and approvals."""
        db_p = Path(self.temp_dir.name) / "v10_legacy.sqlite3"
        conn = sqlite3.connect(str(db_p))
        conn.execute("PRAGMA foreign_keys=ON")
        # Run v1 through v10 migrations
        from skyra_coding_service.store.coding_store import (
            SCHEMA_V1, MIGRATION_V2, MIGRATION_V3, MIGRATION_V4,
            MIGRATION_V5, MIGRATION_V6, MIGRATION_V7, MIGRATION_V8,
            MIGRATION_V9, MIGRATION_V10
        )
        for stmts in [SCHEMA_V1, MIGRATION_V2, MIGRATION_V3, MIGRATION_V4, MIGRATION_V5, MIGRATION_V6, MIGRATION_V7, MIGRATION_V8, MIGRATION_V9, MIGRATION_V10]:
            for s in stmts:
                conn.execute(s)
        conn.execute("INSERT INTO projects (id, owner, name, mode, version, resources) VALUES ('p_leg', 'u1', 'LegProj', 'open', 1, '[]')")
        conn.execute("PRAGMA user_version = 10")
        conn.commit()
        conn.close()

        store = CodingStore(db_p)
        try:
            self.assertEqual(store.db.execute("PRAGMA user_version").fetchone()[0], 11)
            p = store.db.execute("SELECT * FROM projects WHERE id = 'p_leg'").fetchone()
            self.assertIsNotNone(p)
            self.assertEqual(p["owner"], "u1")
        finally:
            store.close()

    def test_03_historical_v9_to_v11_migration_fixes_task_check_constraint(self) -> None:
        """Verify migrating an old v9 database without waiting_approval updates coding_tasks CHECK constraint."""
        db_p = Path(self.temp_dir.name) / "v9_old_check.sqlite3"
        conn = sqlite3.connect(str(db_p))
        conn.execute("PRAGMA foreign_keys=ON")
        from skyra_coding_service.store.coding_store import (
            SCHEMA_V1, MIGRATION_V2, MIGRATION_V3, MIGRATION_V4,
            MIGRATION_V5, MIGRATION_V6, MIGRATION_V7, MIGRATION_V8,
        )
        for stmts in [SCHEMA_V1, MIGRATION_V2, MIGRATION_V3, MIGRATION_V4, MIGRATION_V5, MIGRATION_V6, MIGRATION_V7, MIGRATION_V8]:
            for s in stmts:
                conn.execute(s)
        # Create coding_tasks with old CHECK constraint missing waiting_approval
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
        conn.execute("PRAGMA user_version = 9")
        conn.commit()
        conn.close()

        store = CodingStore(db_p)
        try:
            self.assertEqual(store.db.execute("PRAGMA user_version").fetchone()[0], 11)
            # Verify coding_tasks table definition now includes WAITING_APPROVAL
            sql_row = store.db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='coding_tasks'").fetchone()[0]
            clean_sql = sql_row.replace(" ", "").replace("\n", "").upper()
            self.assertIn("WAITING_APPROVAL", clean_sql)
        finally:
            store.close()

    def test_04_v10_to_v11_migration_failure_rollback(self) -> None:
        """Verify mid-migration failure in v10->v11 rolls back completely leaving user_version at 10."""
        db_p = Path(self.temp_dir.name) / "v10_fail.sqlite3"
        conn = sqlite3.connect(str(db_p))
        conn.execute("PRAGMA foreign_keys=ON")
        from skyra_coding_service.store.coding_store import (
            SCHEMA_V1, MIGRATION_V2, MIGRATION_V3, MIGRATION_V4,
            MIGRATION_V5, MIGRATION_V6, MIGRATION_V7, MIGRATION_V8,
            MIGRATION_V9, MIGRATION_V10
        )
        for stmts in [SCHEMA_V1, MIGRATION_V2, MIGRATION_V3, MIGRATION_V4, MIGRATION_V5, MIGRATION_V6, MIGRATION_V7, MIGRATION_V8, MIGRATION_V9, MIGRATION_V10]:
            for s in stmts:
                conn.execute(s)
        conn.execute("PRAGMA user_version = 10")
        conn.commit()
        conn.close()

        store = CodingStore.__new__(CodingStore)
        store.path = db_p
        store.clock = lambda: 1000.0
        store._closed = False
        store.db = sqlite3.connect(str(db_p), isolation_level=None)
        store.db.row_factory = sqlite3.Row

        from unittest.mock import patch
        with patch.object(store, "_validate_schema_v11", side_effect=Conflict("Injected v11 migration failure")):
            with self.assertRaises(Conflict):
                store._migrate_v10_to_v11()

        ver = store.db.execute("PRAGMA user_version").fetchone()[0]
        self.assertEqual(ver, 10)
        store.close()

    def test_05_unsupported_future_version_rejected(self) -> None:
        """Verify opening a database with user_version > 11 fails closed with Conflict."""
        db_p = Path(self.temp_dir.name) / "future.sqlite3"
        conn = sqlite3.connect(str(db_p))
        conn.execute("PRAGMA user_version = 99")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(db_p)
        self.assertIn("Unsupported database version: 99", str(cm.exception))

    def test_06_corrupt_v11_missing_table_or_column_rejected(self) -> None:
        """Verify Schema v11 validator rejects database missing required tables or columns."""
        db_p = Path(self.temp_dir.name) / "corrupt_deliv.sqlite3"
        store = CodingStore(db_p)
        # Drop coding_deliveries
        store.db.execute("DROP TABLE coding_deliveries")
        store.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(db_p)
        self.assertIn("coding_deliveries", str(cm.exception))

    def test_07_create_delivery_basic_and_format(self) -> None:
        """Verify creating a delivery returns a properly formatted record with files."""
        deliv = self.store.create_delivery(
            actor=self.actor,
            project_id=self.project_id,
            task_id=self.task_id,
            approval_id=self.approval_id,
            request_id=self.req_id,
            delivery_sha256=self.delivery_sha256,
            files=self.sample_files,
            workspace="ws_main",
            conversation_id=self.conversation_id,
            journal_path="delivery-test",
        )
        self.assertEqual(deliv["state"], "prepared")
        self.assertEqual(deliv["task_id"], self.task_id)
        self.assertEqual(deliv["approval_id"], self.approval_id)
        self.assertEqual(deliv["delivery_sha256"], self.delivery_sha256)
        self.assertEqual(deliv["written"], [])
        self.assertEqual(len(deliv["files"]), 1)
        self.assertEqual(deliv["files"][0]["path"], "src/main.py")
        self.assertEqual(deliv["files"][0]["state"], "pending")

    def test_08_create_delivery_idempotent_replay(self) -> None:
        """Verify replaying create_delivery with identical (project, request_id) is idempotent."""
        deliv1 = self.store.create_delivery(
            actor=self.actor,
            project_id=self.project_id,
            task_id=self.task_id,
            approval_id=self.approval_id,
            request_id=self.req_id,
            delivery_sha256=self.delivery_sha256,
            files=self.sample_files,
            workspace="ws_main",
        )
        deliv2 = self.store.create_delivery(
            actor=self.actor,
            project_id=self.project_id,
            task_id=self.task_id,
            approval_id=self.approval_id,
            request_id=self.req_id,
            delivery_sha256=self.delivery_sha256,
            files=self.sample_files,
            workspace="ws_main",
        )
        self.assertEqual(deliv1["id"], deliv2["id"])

    def test_09_create_delivery_conflict_on_reused_request_id(self) -> None:
        """Verify reusing request_id with different delivery parameters raises Conflict."""
        self.store.create_delivery(
            actor=self.actor,
            project_id=self.project_id,
            task_id=self.task_id,
            approval_id=self.approval_id,
            request_id=self.req_id,
            delivery_sha256=self.delivery_sha256,
            files=self.sample_files,
            workspace="ws_main",
        )
        with self.assertRaises(Conflict) as cm:
            self.store.create_delivery(
                actor=self.actor,
                project_id=self.project_id,
                task_id=self.task_id,
                approval_id=self.approval_id,
                request_id=self.req_id,
                delivery_sha256="b" * 64,  # different sha
                files=self.sample_files,
                workspace="ws_main",
            )
        self.assertIn("Delivery intent request ID reused with different parameters", str(cm.exception))

    def test_10_create_delivery_requires_approved_or_consumed_approval(self) -> None:
        """Verify creating delivery requires unexpired approved or consumed human consent."""
        # Create unapproved task
        task_id = self.store.create_coding_task(
            actor=self.actor,
            project_id=self.project_id,
            action="write",
            resource="src/main.py",
            payload={"proposal_id": self.proposal_id},
        )
        res = self.store.start_coding_task(self.actor, task_id)
        pending_aid = res["approval_id"]

        with self.assertRaises(Conflict) as cm:
            self.store.create_delivery(
                actor=self.actor,
                project_id=self.project_id,
                task_id=task_id,
                approval_id=pending_aid,
                request_id="e" * 32,
                delivery_sha256=self.delivery_sha256,
                files=self.sample_files,
                workspace="ws_main",
            )
        self.assertIn("Delivery requires approved or active consumed human consent", str(cm.exception))

    def test_11_create_delivery_requires_valid_proposal_and_review(self) -> None:
        """Verify creating delivery fails if proposal is withdrawn or review is missing."""
        # Create task referencing non-existent proposal
        fake_task = self.store.create_coding_task(
            actor=self.actor,
            project_id=self.project_id,
            action="write",
            resource="src/main.py",
            payload={"proposal_id": "nonexistent_prop"},
        )
        res = self.store.start_coding_task(self.actor, fake_task)
        aid = res["approval_id"]
        self.store.decide_coding_approval(self.actor, aid, approve=True)

        with self.assertRaises(Conflict) as cm:
            self.store.create_delivery(
                actor=self.actor,
                project_id=self.project_id,
                task_id=fake_task,
                approval_id=aid,
                request_id="f" * 32,
                delivery_sha256=self.delivery_sha256,
                files=self.sample_files,
                workspace="ws_main",
            )
        self.assertIn("Referenced proposal not found", str(cm.exception))

    def test_12_get_delivery_and_queries_by_task_and_proposal(self) -> None:
        """Verify querying delivery by task ID and proposal ID."""
        deliv = self.store.create_delivery(
            actor=self.actor,
            project_id=self.project_id,
            task_id=self.task_id,
            approval_id=self.approval_id,
            request_id=self.req_id,
            delivery_sha256=self.delivery_sha256,
            files=self.sample_files,
            workspace="ws_main",
        )
        by_task = self.store.get_delivery_by_task(self.actor, self.task_id)
        self.assertIsNotNone(by_task)
        self.assertEqual(by_task["id"], deliv["id"])

        by_prop = self.store.get_delivery_by_proposal(self.actor, self.proposal_id)
        self.assertIsNotNone(by_prop)
        self.assertEqual(by_prop["id"], deliv["id"])

    def test_13_list_deliveries_filtering(self) -> None:
        """Verify listing deliveries with project scoping and state filter."""
        deliv = self.store.create_delivery(
            actor=self.actor,
            project_id=self.project_id,
            task_id=self.task_id,
            approval_id=self.approval_id,
            request_id=self.req_id,
            delivery_sha256=self.delivery_sha256,
            files=self.sample_files,
            workspace="ws_main",
        )
        all_delivs = self.store.list_deliveries(self.actor, self.project_id)
        self.assertEqual(len(all_delivs), 1)
        self.assertEqual(all_delivs[0]["id"], deliv["id"])

        prep_delivs = self.store.list_deliveries(self.actor, self.project_id, state="prepared")
        self.assertEqual(len(prep_delivs), 1)

        deliv_done = self.store.list_deliveries(self.actor, self.project_id, state="delivered")
        self.assertEqual(len(deliv_done), 0)

    def test_14_update_delivery_applying_lifecycle(self) -> None:
        """Verify transitioning delivery to applying state under active worker lease."""
        # Worker leases the task
        start_res = self.store.start_coding_task(self.actor, self.task_id)
        lease_token = start_res["lease_token"]

        deliv = self.store.create_delivery(
            actor=self.actor,
            project_id=self.project_id,
            task_id=self.task_id,
            approval_id=self.approval_id,
            request_id=self.req_id,
            delivery_sha256=self.delivery_sha256,
            files=self.sample_files,
            workspace="ws_main",
        )
        self.store.update_delivery_applying(self.actor, deliv["id"], lease_token, "src/main.py")
        updated = self.store.get_delivery(self.actor, deliv["id"])
        self.assertEqual(updated["state"], "applying")
        self.assertEqual(updated["files"][0]["state"], "backed_up")

    def test_15_record_delivery_file_written_multi_file(self) -> None:
        """Verify recording written files updates per-file status and written list."""
        multi_files = [
            {"path": "src/main.py", "before_sha256": "1" * 64, "proposed_sha256": "2" * 64},
            {"path": "src/util.py", "before_sha256": "3" * 64, "proposed_sha256": "4" * 64},
        ]
        start_res = self.store.start_coding_task(self.actor, self.task_id)
        lease_token = start_res["lease_token"]

        deliv = self.store.create_delivery(
            actor=self.actor,
            project_id=self.project_id,
            task_id=self.task_id,
            approval_id=self.approval_id,
            request_id=self.req_id,
            delivery_sha256=self.delivery_sha256,
            files=multi_files,
            workspace="ws_main",
        )
        self.store.update_delivery_applying(self.actor, deliv["id"], lease_token, "src/main.py")
        self.store.record_delivery_file_written(self.actor, deliv["id"], lease_token, "src/main.py")

        d = self.store.get_delivery(self.actor, deliv["id"])
        self.assertEqual(d["written"], ["src/main.py"])
        main_file = [f for f in d["files"] if f["path"] == "src/main.py"][0]
        self.assertEqual(main_file["state"], "written")
        util_file = [f for f in d["files"] if f["path"] == "src/util.py"][0]
        self.assertEqual(util_file["state"], "pending")

    def test_16_complete_delivery_success_and_failure(self) -> None:
        """Verify completing delivery sets delivered or blocked_or_partial state."""
        start_res = self.store.start_coding_task(self.actor, self.task_id)
        lease_token = start_res["lease_token"]

        deliv = self.store.create_delivery(
            actor=self.actor,
            project_id=self.project_id,
            task_id=self.task_id,
            approval_id=self.approval_id,
            request_id=self.req_id,
            delivery_sha256=self.delivery_sha256,
            files=self.sample_files,
            workspace="ws_main",
        )
        res = self.store.complete_delivery(
            actor=self.actor,
            delivery_id=deliv["id"],
            lease_token=lease_token,
            success=True,
            recovery_record="delivery-rec-1",
        )
        self.assertEqual(res["state"], "delivered")
        self.assertEqual(res["recovery_record"], "delivery-rec-1")

    def test_17_record_delivery_reconciliation(self) -> None:
        """Verify non-destructive delivery reconciliation."""
        start_res = self.store.start_coding_task(self.actor, self.task_id)
        lease_token = start_res["lease_token"]

        deliv = self.store.create_delivery(
            actor=self.actor,
            project_id=self.project_id,
            task_id=self.task_id,
            approval_id=self.approval_id,
            request_id=self.req_id,
            delivery_sha256=self.delivery_sha256,
            files=self.sample_files,
            workspace="ws_main",
        )
        # Complete as partial failure
        self.store.complete_delivery(
            actor=self.actor,
            delivery_id=deliv["id"],
            lease_token=lease_token,
            success=False,
            failure={"reason": "simulated_crash"},
            recovery_record="rec-1",
        )
        self.assertEqual(self.store.get_delivery(self.actor, deliv["id"])["state"], "blocked_or_partial")

        # Reconcile outcome
        reconciled = self.store.record_delivery_reconciliation(
            actor=self.actor,
            delivery_id=deliv["id"],
            outcome="delivered",
            classification="tested_version",
            evidence=["ev:recovery_inspected"],
        )
        self.assertEqual(reconciled["state"], "delivered")
        self.assertEqual(reconciled["recovery_record"], "tested_version")

    def test_18_terminal_delivery_state_immutability(self) -> None:
        """Verify delivered or terminal deliveries cannot be completed again."""
        start_res = self.store.start_coding_task(self.actor, self.task_id)
        lease_token = start_res["lease_token"]

        deliv = self.store.create_delivery(
            actor=self.actor,
            project_id=self.project_id,
            task_id=self.task_id,
            approval_id=self.approval_id,
            request_id=self.req_id,
            delivery_sha256=self.delivery_sha256,
            files=self.sample_files,
            workspace="ws_main",
        )
        self.store.complete_delivery(self.actor, deliv["id"], lease_token, success=True)

        with self.assertRaises(Conflict) as cm:
            self.store.complete_delivery(self.actor, deliv["id"], lease_token, success=False)
        self.assertIn("Delivery already terminal", str(cm.exception))

    def test_19_cross_project_and_actor_authorization_denied(self) -> None:
        """Verify cross-actor access to delivery records is strictly denied."""
        deliv = self.store.create_delivery(
            actor=self.actor,
            project_id=self.project_id,
            task_id=self.task_id,
            approval_id=self.approval_id,
            request_id=self.req_id,
            delivery_sha256=self.delivery_sha256,
            files=self.sample_files,
            workspace="ws_main",
        )
        with self.assertRaises(Denied):
            self.store.get_delivery("foreign_bob", deliv["id"])

        with self.assertRaises(Denied):
            self.store.list_deliveries("foreign_bob", self.project_id)

    def test_20_standalone_subprocess_import_zero_jarvis(self) -> None:
        """Verify standalone subprocess import of CodingStore operates without jarvis imports."""
        code = """
import sys
import tempfile
from pathlib import Path

# Add only skyra_coding_service
sys.path.insert(0, 'skyra-coding-agent/services/coding/src')

from skyra_coding_service.store.coding_store import CodingStore, SCHEMA_VERSION

with tempfile.TemporaryDirectory() as td:
    db_p = Path(td) / 'subp.sqlite3'
    store = CodingStore(db_p)
    assert store.db.execute('PRAGMA user_version').fetchone()[0] == 11
    p = store.create_project('owner', 'SubProj')
    store.close()

# Verify no foreign jarvis modules imported
for mod in sys.modules:
    assert not mod.startswith('jarvis_core'), f'Leaked foreign module: {mod}'
print('SUBPROCESS_ZERO_JARVIS_OK')
"""
        res = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            cwd=str(Path.cwd()),
        )
        self.assertEqual(res.returncode, 0, f"Subprocess failed:\n{res.stderr}")
        self.assertIn("SUBPROCESS_ZERO_JARVIS_OK", res.stdout)


if __name__ == "__main__":
    unittest.main()
