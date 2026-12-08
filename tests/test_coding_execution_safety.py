"""Execution safety and authorization boundary test suite.

Verifies Workstream A requirements:
- Terminal task state protection: tasks in terminal states cannot start, reopen, or request approval
- Losing lease competitor safety: expired or losing lease competitor cannot mutate task or consume approval
- Trusted human authorization boundary: automated workers/models/bots cannot approve mutating consents
- Schema v9->v11 task-state consistency: coding_tasks CHECK constraint permits waiting_approval
- Consumed approvals cannot be re-consumed by competing tasks or replay-abused
- Heartbeat and lease expiration boundary enforcement
"""
from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest

from skyra_coding_service.errors import Conflict, Denied
from skyra_coding_service.store.coding_store import (
    CodingStore,
    SCHEMA_VERSION,
    TERMINAL_TASK_STATES,
    SCHEMA_V1,
    MIGRATION_V2,
    MIGRATION_V3,
    MIGRATION_V4,
    MIGRATION_V5,
    MIGRATION_V6,
    MIGRATION_V7,
    MIGRATION_V8,
)


class TestCodingExecutionSafety(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_safety.sqlite3"
        self.clock_val = 1000.0
        self.store = CodingStore(self.db_path, clock=lambda: self.clock_val)
        self.actor = "user_safety_lead"
        self.project_id = self.store.create_project(self.actor, "Safety Project")
        self.store.set_policy(self.actor, self.project_id, "ask", ["src/core.py"])

        self.conversation_id = self.store.create_conversation(self.actor, self.project_id)
        msg_id = self.store.append_message(self.actor, self.conversation_id, "user", "Run core update", "req_u1")
        self.turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conversation_id,
            content="Run core update",
            mode="chat",
            provider="test",
            model="gpt-test",
            request_id="turn_req_1",
            digest="d" * 64,
            context={"project_context": {}},
            user_message=msg_id,
        )
        self.store.start_model_turn(self.actor, self.turn_id)
        self.store.complete_model_turn(self.actor, self.turn_id, "Completed update", {"tokens": 20})

        prop = self.store.create_code_proposal(
            actor=self.actor,
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            path="src/core.py",
            source_sha256="1" * 64,
            proposed_sha256="2" * 64,
            before="original\n",
            after="updated\n",
        )
        self.proposal_id = prop["id"]

    def tearDown(self) -> None:
        if hasattr(self, "store") and self.store:
            try:
                self.store.close()
            except Exception:
                pass
        self.temp_dir.cleanup()

    def test_01_terminal_task_states_cannot_start(self) -> None:
        """Verify that any task in a terminal state cannot be started."""
        for term_state in sorted(TERMINAL_TASK_STATES):
            task_id = self.store.create_coding_task(
                actor=self.actor,
                project_id=self.project_id,
                action="write",
                resource="src/core.py",
                payload={"proposal_id": self.proposal_id},
                conversation_id=self.conversation_id,
            )
            self.store.db.execute(
                "UPDATE coding_tasks SET state = ? WHERE id = ?",
                (term_state, task_id),
            )
            self.store.db.commit()

            with self.assertRaises(Conflict) as cm:
                self.store.start_coding_task(self.actor, task_id)
            self.assertIn("current state", str(cm.exception).lower())

    def test_02_terminal_task_states_cannot_request_approval(self) -> None:
        """Verify that tasks in terminal states cannot request approval."""
        for term_state in sorted(TERMINAL_TASK_STATES):
            task_id = self.store.create_coding_task(
                actor=self.actor,
                project_id=self.project_id,
                action="write",
                resource="src/core.py",
                payload={"proposal_id": self.proposal_id},
                conversation_id=self.conversation_id,
            )
            self.store.db.execute(
                "UPDATE coding_tasks SET state = ? WHERE id = ?",
                (term_state, task_id),
            )
            self.store.db.commit()

            with self.assertRaises(Conflict) as cm:
                self.store.request_coding_approval(self.actor, task_id, ttl_seconds=3600)
            self.assertIn("current state", str(cm.exception).lower())

    def test_03_automated_worker_principals_cannot_approve_consents(self) -> None:
        """Verify that workers, models, automated bots, and AI identities cannot approve consents."""
        task_id = self.store.create_coding_task(
            actor=self.actor,
            project_id=self.project_id,
            action="write",
            resource="src/core.py",
            payload={"proposal_id": self.proposal_id},
            conversation_id=self.conversation_id,
        )
        res = self.store.start_coding_task(self.actor, task_id)
        approval_id = res["approval_id"]

        disallowed_principals = [
            "worker:autonomous_1",
            "model:gemini-pro",
            "model:claude-3-opus",
            "bot:auto-reviewer",
            "agent:background_daemon",
            "automated",
            "self",
            "ai",
            "  ",
            "",
        ]

        for principal in disallowed_principals:
            with self.assertRaises((Denied, Conflict, ValueError)) as cm:
                self.store.decide_coding_approval(self.actor, approval_id, approve=True, decided_by=principal)
            err_msg = str(cm.exception).lower()
            self.assertTrue(
                "automated" in err_msg or "principal" in err_msg or "cannot approve" in err_msg or "actor" in err_msg or "denied" in err_msg,
                f"Expected authorization rejection for principal '{principal}', got: {cm.exception}",
            )

        # Confirm approval is still in pending state
        appr = self.store.get_coding_approval(self.actor, approval_id)
        self.assertEqual(appr["state"], "pending")

    def test_04_human_principal_can_approve(self) -> None:
        """Verify that genuine human principals (e.g. human:developer, user_lead) can approve."""
        task_id = self.store.create_coding_task(
            actor=self.actor,
            project_id=self.project_id,
            action="write",
            resource="src/core.py",
            payload={"proposal_id": self.proposal_id},
            conversation_id=self.conversation_id,
        )
        res = self.store.start_coding_task(self.actor, task_id)
        approval_id = res["approval_id"]

        self.store.decide_coding_approval(
            self.actor, approval_id, approve=True, decided_by="human:auditor_carol"
        )
        appr = self.store.get_coding_approval(self.actor, approval_id)
        self.assertEqual(appr["state"], "approved")
        self.assertEqual(appr["decided_by"], "human:auditor_carol")

    def test_05_losing_lease_competitor_cannot_mutate_task(self) -> None:
        """Verify that an expired or losing lease competitor cannot complete or heartbeat a task."""
        task_id = self.store.create_coding_task(
            actor=self.actor,
            project_id=self.project_id,
            action="write",
            resource="src/core.py",
            payload={"proposal_id": self.proposal_id},
            conversation_id=self.conversation_id,
        )
        # Advance through approval
        res = self.store.start_coding_task(self.actor, task_id)
        self.store.decide_coding_approval(self.actor, res["approval_id"], approve=True, decided_by="human:carol")

        # Worker 1 starts task and acquires lease
        start_res = self.store.start_coding_task(self.actor, task_id, lease_seconds=60)
        self.assertEqual(start_res["state"], "running")
        token1 = start_res["lease_token"]

        # Heartbeat works while active
        self.store.heartbeat_coding_task(self.actor, task_id, token1, extension_seconds=60.0)

        # Time advances past lease TTL
        self.clock_val += 120.0

        # Worker 1 attempts to heartbeat with expired lease -> Conflict
        with self.assertRaises(Conflict) as cm:
            self.store.heartbeat_coding_task(self.actor, task_id, token1)
        self.assertIn("lease expired", str(cm.exception).lower())

        # Worker 1 attempts to complete task with expired lease -> Conflict
        with self.assertRaises(Conflict) as cm:
            self.store.complete_coding_task(self.actor, task_id, token1, ["evidence_hash_1"])
        self.assertIn("lease expired", str(cm.exception).lower())

    def test_06_consumed_approval_cannot_be_reused_by_competing_task(self) -> None:
        """Verify an approval bound to one task cannot be consumed or usurped by another task."""
        task1 = self.store.create_coding_task(
            actor=self.actor,
            project_id=self.project_id,
            action="write",
            resource="src/core.py",
            payload={"proposal_id": self.proposal_id},
            conversation_id=self.conversation_id,
        )
        res1 = self.store.start_coding_task(self.actor, task1)
        appr1_id = res1["approval_id"]
        self.store.decide_coding_approval(self.actor, appr1_id, approve=True, decided_by="human:dev")

        # Start task1 to consume approval
        start1 = self.store.start_coding_task(self.actor, task1)
        self.assertEqual(start1["state"], "running")

        # Second task
        task2 = self.store.create_coding_task(
            actor=self.actor,
            project_id=self.project_id,
            action="write",
            resource="src/core.py",
            payload={"proposal_id": self.proposal_id},
            conversation_id=self.conversation_id,
        )

        # Verify task2 requires its own approval and cannot steal task1's consumed approval
        res2 = self.store.start_coding_task(self.actor, task2)
        self.assertEqual(res2["state"], "waiting_approval")
        appr2_id = res2["approval_id"]
        self.assertNotEqual(appr1_id, appr2_id)

    def test_07_v9_to_v11_table_rebuild_allows_waiting_approval(self) -> None:
        """Verify that historical v9 databases with restricted CHECK constraint are rebuilt in v11."""
        test_v9_path = Path(self.temp_dir.name) / "legacy_v9.sqlite3"
        conn = sqlite3.connect(str(test_v9_path))
        try:
            conn.execute("PRAGMA foreign_keys=ON")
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
        finally:
            conn.close()

        # Open store which triggers migration to v11
        v11_store = CodingStore(test_v9_path, clock=lambda: self.clock_val)
        try:
            ver = v11_store.db.execute("PRAGMA user_version").fetchone()[0]
            self.assertEqual(ver, 11)

            # Insert project and a task in 'waiting_approval' - must succeed without sqlite3.IntegrityError
            v11_store.db.execute("INSERT INTO projects (id, owner, name, mode, version, resources) VALUES ('p1', 'u1', 'Legacy', 'ask', 1, '[]')")
            v11_store.db.execute(
                "INSERT INTO coding_tasks (id, project, action, resource, payload, digest, state, created, updated) VALUES ('t1', 'p1', 'write', 'src/core.py', '{}', ?, 'waiting_approval', 1000.0, 1000.0)",
                ("0" * 64,),
            )
            v11_store.db.commit()

            row = v11_store.db.execute("SELECT state FROM coding_tasks WHERE id = 't1'").fetchone()
            self.assertEqual(row["state"], "waiting_approval")
        finally:
            v11_store.close()


if __name__ == "__main__":
    unittest.main()
