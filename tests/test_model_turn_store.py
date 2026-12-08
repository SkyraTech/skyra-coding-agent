"""Isolated unit and integration tests for Model Turn Persistence on CodingStore (Schema v4).

Verifies:
1. Schema v4 initialization from scratch with all 9 tables, columns, FKs, and partial unique index.
2. Migration chain (v1->v4, v2->v4, v3->v4) preserving all records atomically.
3. Migration rollback on error preserving existing version and data.
4. Schema corruption and future version rejection (PRAGMA user_version = 5).
5. Model turn creation, input validation, and event emission.
6. Request-level idempotency and conflict barriers.
7. Active-turn uniqueness enforced both by logic and SQLite partial unique index.
8. State machine transitions: planned -> generating -> completed/failed/interrupted.
9. Illegal state transitions rejected with local Conflict.
10. Late callback protection: late complete calls on interrupted/failed turns fail closed without appending messages.
11. Token usage accounting and validation (canonical encoding, rejection of invalid types/keys/ranges).
12. Error sanitization: raw exceptions and secrets sanitized to safe failure codes.
13. Turn context updates allowed in planned state, rejected in non-planned states.
14. Usage updates on generating or interrupted turns (remember_usage).
15. Ownership enforcement and cross-actor isolation (fail-closed Denied).
16. Database reopening and persistence durability across all 5 states.
17. Independent subprocess execution with zero Jarvis imports.
"""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest

from skyra_coding_service.canonical import canonical_checksum, canonical_encode
from skyra_coding_service.errors import Conflict, Denied
from skyra_coding_service.store import (
    CodingStore,
    SCHEMA_VERSION,
    SAFE_FAILURE_CODES,
    VALID_MODES,
    VALID_STATES,
    identifier,
    sanitize_failure_code,
)
from skyra_coding_service.store.coding_store import (
    MIGRATION_V2,
    MIGRATION_V3,
    MIGRATION_V4,
    SCHEMA_V1,
)


class TestModelTurnStore(unittest.TestCase):
    """Test suite for Model Turn persistence, Schema v4, and turn lifecycle on CodingStore."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_model_turns.sqlite3")
        self.store = CodingStore(self.db_path)
        # Seed standard project and conversation
        self.actor = "alice"
        self.project = self.store.create_project(self.actor, "ModelTurnProject")
        self.conversation = self.store.create_conversation(self.actor, self.project)

    def tearDown(self):
        self.store.close()

    # -------------------------------------------------------------------------
    # 1. Schema v4 Initialization & Structural Validation
    # -------------------------------------------------------------------------

    def test_schema_v4_initialization_from_scratch(self):
        version = self.store.db.execute("PRAGMA user_version").fetchone()[0]
        self.assertGreaterEqual(version, 4)
        self.assertGreaterEqual(SCHEMA_VERSION, 4)

        tables = {
            r[0]
            for r in self.store.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        expected_tables = {
            "projects",
            "conversations",
            "messages",
            "events",
            "coding_workspaces",
            "coding_workspace_requests",
            "coding_chat_metadata",
            "coding_chat_requests",
            "model_turns",
        }
        self.assertTrue(expected_tables.issubset(tables))

        # Check model_turns columns
        cols = {
            r["name"]: (r["type"].upper(), r["pk"], r["notnull"])
            for r in self.store.db.execute("PRAGMA table_info(model_turns)").fetchall()
        }
        self.assertEqual(len(cols), 16)
        self.assertEqual(cols["id"], ("TEXT", 1, 0))
        self.assertEqual(cols["conversation"], ("TEXT", 0, 1))
        self.assertEqual(cols["project"], ("TEXT", 0, 1))
        self.assertEqual(cols["request_id"], ("TEXT", 0, 1))
        self.assertEqual(cols["digest"], ("TEXT", 0, 1))
        self.assertEqual(cols["provider"], ("TEXT", 0, 1))
        self.assertEqual(cols["model"], ("TEXT", 0, 1))
        self.assertEqual(cols["mode"], ("TEXT", 0, 1))
        self.assertEqual(cols["state"], ("TEXT", 0, 1))
        self.assertEqual(cols["context"], ("TEXT", 0, 1))
        self.assertEqual(cols["response"], ("TEXT", 0, 0))
        self.assertEqual(cols["usage"], ("TEXT", 0, 0))
        self.assertEqual(cols["error"], ("TEXT", 0, 0))
        self.assertEqual(cols["user_message"], ("INTEGER", 0, 1))
        self.assertEqual(cols["assistant_message"], ("INTEGER", 0, 0))
        self.assertEqual(cols["created"], ("REAL", 0, 1))

        # Check foreign keys: legacy RESTRICT / NO ACTION semantics, no CASCADE
        fks = [
            (r["table"], r["from"], r["to"], (r["on_delete"] or "NO ACTION").upper())
            for r in self.store.db.execute("PRAGMA foreign_key_list(model_turns)").fetchall()
        ]
        fk_map = {(fk[1], fk[0], fk[2]): fk[3] for fk in fks}
        self.assertIn(("conversation", "conversations", "id"), fk_map)
        self.assertIn(("project", "projects", "id"), fk_map)
        self.assertIn(("user_message", "messages", "id"), fk_map)
        self.assertIn(("assistant_message", "messages", "id"), fk_map)
        for action in fk_map.values():
            self.assertIn(action, ("NO ACTION", "RESTRICT"))

        # Check partial unique index
        indexes = {
            r["name"]: r
            for r in self.store.db.execute("PRAGMA index_list(model_turns)").fetchall()
        }
        self.assertIn("conversation_model_active", indexes)
        active_idx = indexes["conversation_model_active"]
        self.assertEqual(active_idx["unique"], 1)
        self.assertEqual(active_idx["partial"], 1)

    # -------------------------------------------------------------------------
    # 2. Versioned Migration Chain & Rollback
    # -------------------------------------------------------------------------

    def test_v3_to_v4_migration_preserves_records(self):
        v3_path = os.path.join(self.temp_dir, "v3_legacy.sqlite3")
        conn = sqlite3.connect(v3_path)
        for s in SCHEMA_V1:
            conn.execute(s)
        for s in MIGRATION_V2:
            conn.execute(s)
        for s in MIGRATION_V3:
            conn.execute(s)
        conn.execute("PRAGMA user_version = 3;")
        conn.execute("INSERT INTO projects VALUES ('p-v3', 'alice', 'ProjV3', 'read_only', 1, '[]');")
        conn.execute("INSERT INTO conversations VALUES ('c-v3', 'p-v3');")
        conn.execute("INSERT INTO messages VALUES (1, 'c-v3', 'user', 'Hello v3', 'req-v3-1');")
        conn.execute("INSERT INTO events VALUES (1, 'p-v3', 'project.created', 'p-v3', 1000.0);")
        conn.execute("INSERT INTO coding_chat_metadata VALUES ('c-v3', 'Title v3', 1, 0, 2, 1000.0);")
        conn.execute("INSERT INTO coding_chat_requests VALUES ('c-v3', 'req-chat-v3', 'digest-v3', '{}');")
        conn.commit()
        conn.close()

        with CodingStore(v3_path) as store:
            version = store.db.execute("PRAGMA user_version").fetchone()[0]
            self.assertGreaterEqual(version, 4)

            # Prior data preserved
            chat = store.get_chat("alice", "c-v3")
            self.assertEqual(chat["title"], "Title v3")
            self.assertTrue(chat["pinned"])
            self.assertEqual(chat["revision"], 2)

            # Model turns table exists and operations work
            turn_id = store.create_model_turn(
                actor="alice",
                conversation_id="c-v3",
                content="Model prompt on migrated store",
                mode="chat",
                provider="mock_provider",
                model="mock_model",
                request_id="req-m-1",
                digest="digest-m-1",
                context={"test": True},
            )
            self.assertTrue(turn_id)
            turn = store.get_model_turn("alice", turn_id)
            self.assertEqual(turn["state"], "planned")

    def test_v3_to_v4_migration_rollback_on_error(self):
        corrupt_v3_path = os.path.join(self.temp_dir, "v3_rollback.sqlite3")
        conn = sqlite3.connect(corrupt_v3_path)
        for s in SCHEMA_V1:
            conn.execute(s)
        for s in MIGRATION_V2:
            conn.execute(s)
        for s in MIGRATION_V3:
            conn.execute(s)
        conn.execute("PRAGMA user_version = 3;")
        conn.execute("INSERT INTO projects VALUES ('p-v3', 'alice', 'ProjV3', 'read_only', 1, '[]');")
        conn.execute("INSERT INTO conversations VALUES ('c-v3', 'p-v3');")
        # Invalidate coding_chat_metadata check constraint so v3 validation succeeds, but inject conflicting table
        conn.execute("CREATE TABLE model_turns (invalid_table TEXT);")
        conn.commit()
        conn.close()

        with self.assertRaises(Exception):
            CodingStore(corrupt_v3_path)

        # Verify rollback: database user_version remains 3
        conn = sqlite3.connect(corrupt_v3_path)
        v = conn.execute("PRAGMA user_version").fetchone()[0]
        self.assertEqual(v, 3)
        conn.close()

    # -------------------------------------------------------------------------
    # 3. Future & Corrupted Schema Rejection
    # -------------------------------------------------------------------------

    def test_unsupported_future_version_rejected(self):
        self.store.close()
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA user_version = 99")
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(self.db_path)
        self.assertIn("Unsupported database version: 99", str(cm.exception))

    def test_rejection_of_v4_db_missing_model_turns_table(self):
        corrupt_path = os.path.join(self.temp_dir, "missing_mt_table.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        for s in SCHEMA_V1:
            conn.execute(s)
        for s in MIGRATION_V2:
            conn.execute(s)
        for s in MIGRATION_V3:
            conn.execute(s)
        conn.execute("PRAGMA user_version = 4;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("Schema corruption", str(cm.exception))
        self.assertIn("model_turns", str(cm.exception))

    def test_rejection_of_v4_db_missing_active_index(self):
        corrupt_path = os.path.join(self.temp_dir, "missing_active_idx.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        for s in SCHEMA_V1:
            conn.execute(s)
        for s in MIGRATION_V2:
            conn.execute(s)
        for s in MIGRATION_V3:
            conn.execute(s)
        for s in MIGRATION_V4:
            if "conversation_model_active" not in s:
                conn.execute(s)
        conn.execute("PRAGMA user_version = 4;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("Schema corruption", str(cm.exception))
        self.assertIn("conversation_model_active", str(cm.exception))

    def test_rejection_of_v4_db_corrupted_column_count(self):
        corrupt_path = os.path.join(self.temp_dir, "corrupt_mt_col.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        for s in SCHEMA_V1:
            conn.execute(s)
        for s in MIGRATION_V2:
            conn.execute(s)
        for s in MIGRATION_V3:
            conn.execute(s)
        # Create model_turns missing the created column
        conn.execute("""CREATE TABLE model_turns (
            id TEXT PRIMARY KEY,
            conversation TEXT NOT NULL REFERENCES conversations(id),
            project TEXT NOT NULL REFERENCES projects(id),
            request_id TEXT NOT NULL,
            digest TEXT NOT NULL,
            provider TEXT NOT NULL,
            model TEXT NOT NULL,
            mode TEXT NOT NULL,
            state TEXT NOT NULL,
            context TEXT NOT NULL,
            response TEXT,
            usage TEXT,
            error TEXT,
            user_message INTEGER NOT NULL REFERENCES messages(id),
            assistant_message INTEGER REFERENCES messages(id),
            UNIQUE(conversation, request_id)
        );""")
        conn.execute("CREATE UNIQUE INDEX conversation_model_active ON model_turns(conversation) WHERE state IN ('planned', 'generating');")
        conn.execute("PRAGMA user_version = 4;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("Schema corruption", str(cm.exception))

    # -------------------------------------------------------------------------
    # 4. Turn Creation & Idempotency
    # -------------------------------------------------------------------------

    def test_create_model_turn_success(self):
        context = {"system": "instructions", "history": []}
        turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conversation,
            content="What is the capital of France?",
            mode="chat",
            provider="mock_p",
            model="mock_m",
            request_id="req-turn-1",
            digest="digest-turn-1",
            context=context,
        )
        self.assertTrue(turn_id)
        self.assertEqual(len(turn_id), 32)

        turn = self.store.get_model_turn(self.actor, turn_id)
        self.assertEqual(turn["id"], turn_id)
        self.assertEqual(turn["conversation"], self.conversation)
        self.assertEqual(turn["project"], self.project)
        self.assertEqual(turn["request_id"], "req-turn-1")
        self.assertEqual(turn["provider"], "mock_p")
        self.assertEqual(turn["model"], "mock_m")
        self.assertEqual(turn["mode"], "chat")
        self.assertEqual(turn["state"], "planned")
        self.assertEqual(turn["context"], context)
        self.assertIsNone(turn["response"])
        self.assertIsNone(turn["usage"])
        self.assertIsNone(turn["error"])
        self.assertIsNone(turn["assistant_message"])
        self.assertIsNotNone(turn["user_message"])
        self.assertGreater(turn["created"], 0.0)

        # Check user message was appended to messages table
        msgs = self.store.messages(self.actor, self.conversation)
        self.assertEqual(len(msgs), 1)
        self.assertEqual(msgs[0]["id"], turn["user_message"])
        self.assertEqual(msgs[0]["role"], "user")
        self.assertEqual(msgs[0]["content"], "What is the capital of France?")
        self.assertEqual(msgs[0]["request_id"], f"model-user:{turn_id}")

        # Check event was emitted
        events = self.store.events(self.actor, self.project)
        created_events = [e for e in events if e["kind"] == "model_turn.created"]
        self.assertEqual(len(created_events), 1)
        self.assertEqual(created_events[0]["subject"], turn_id)

    def test_create_model_turn_mode_and_argument_validation(self):
        context = {"foo": "bar"}
        # Invalid mode
        with self.assertRaises(ValueError):
            self.store.create_model_turn(
                self.actor, self.conversation, "msg", "invalid_mode", "p", "m", "r1", "d1", context
            )

        # Empty strings
        for field, bad in [("provider", ""), ("model", "   "), ("request_id", ""), ("digest", "")]:
            kwargs = {
                "actor": self.actor,
                "conversation_id": self.conversation,
                "content": "msg",
                "mode": "chat",
                "provider": "p",
                "model": "m",
                "request_id": "r1",
                "digest": "d1",
                "context": context,
            }
            kwargs[field] = bad
            with self.assertRaises(ValueError):
                self.store.create_model_turn(**kwargs)

        # Non-dict context
        with self.assertRaises(ValueError):
            self.store.create_model_turn(
                self.actor, self.conversation, "msg", "chat", "p", "m", "r1", "d1", "not-a-dict"  # type: ignore
            )

    def test_request_idempotency_returns_existing_turn(self):
        context = {"hello": "world"}
        turn1 = self.store.create_model_turn(
            self.actor, self.conversation, "content", "chat", "p", "m", "req-idemp-1", "digest-exact", context
        )
        events_before = len(self.store.events(self.actor, self.project))

        # Replay identical request
        turn2 = self.store.create_model_turn(
            self.actor, self.conversation, "content", "chat", "p", "m", "req-idemp-1", "digest-exact", context
        )
        self.assertEqual(turn1, turn2)

        # Verify no duplicate events emitted
        events_after = len(self.store.events(self.actor, self.project))
        self.assertEqual(events_before, events_after)

    def test_conflicting_request_id_raises_conflict(self):
        context = {"hello": "world"}
        self.store.create_model_turn(
            self.actor, self.conversation, "content", "chat", "p", "m", "req-conflict-1", "digest-1", context
        )

        # Replay same request_id with different digest
        with self.assertRaises(Conflict) as cm:
            self.store.create_model_turn(
                self.actor, self.conversation, "content", "chat", "p", "m", "req-conflict-1", "digest-2", context
            )
        self.assertIn("Request ID reused with different parameters", str(cm.exception))

    def test_scoped_request_idempotency_across_conversations(self):
        conv2 = self.store.create_conversation(self.actor, self.project)
        context = {"v": 1}

        # Create in conv1
        turn1 = self.store.create_model_turn(
            self.actor, self.conversation, "msg1", "chat", "p", "m", "shared-req", "d1", context
        )
        # Create in conv2 with same request_id
        turn2 = self.store.create_model_turn(
            self.actor, conv2, "msg2", "chat", "p", "m", "shared-req", "d2", context
        )
        self.assertNotEqual(turn1, turn2)

    # -------------------------------------------------------------------------
    # 5. Active Turn Uniqueness
    # -------------------------------------------------------------------------

    def test_active_turn_uniqueness_planned_and_planned(self):
        context = {"v": 1}
        self.store.create_model_turn(
            self.actor, self.conversation, "msg1", "chat", "p", "m", "req-a1", "d1", context
        )

        with self.assertRaises(Conflict) as cm:
            self.store.create_model_turn(
                self.actor, self.conversation, "msg2", "chat", "p", "m", "req-a2", "d2", context
            )
        self.assertIn("Active turn already exists", str(cm.exception))

    def test_active_turn_uniqueness_planned_and_generating(self):
        context = {"v": 1}
        turn1 = self.store.create_model_turn(
            self.actor, self.conversation, "msg1", "chat", "p", "m", "req-g1", "d1", context
        )
        self.store.start_model_turn(self.actor, turn1)

        with self.assertRaises(Conflict) as cm:
            self.store.create_model_turn(
                self.actor, self.conversation, "msg2", "chat", "p", "m", "req-g2", "d2", context
            )
        self.assertIn("Active turn already exists", str(cm.exception))

    def test_active_turn_uniqueness_sqlite_index_integrity(self):
        """Verify that direct SQL insertion bypassing application checks is blocked by the index."""
        context = {"v": 1}
        self.store.create_model_turn(
            self.actor, self.conversation, "msg1", "chat", "p", "m", "req-sq1", "d1", context
        )
        msg2 = self.store.append_message(self.actor, self.conversation, "user", "bypass", "req-byp")

        with self.assertRaises(sqlite3.IntegrityError):
            self.store.db.execute(
                """INSERT INTO model_turns(
                    id, conversation, project, request_id, digest, provider, model, mode, state, context,
                    response, usage, error, user_message, assistant_message, created
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'generating', '{}', NULL, NULL, NULL, ?, NULL, ?)""",
                ("turn-bypass-1", self.conversation, self.project, "req-sq2", "d2", "p", "m", "chat", msg2, 1000.0),
            )

    def test_turn_creation_allowed_after_terminal_state(self):
        context = {"v": 1}
        turn1 = self.store.create_model_turn(
            self.actor, self.conversation, "msg1", "chat", "p", "m", "req-t1", "d1", context
        )
        self.store.interrupt_model_turn(self.actor, turn1)

        # Prior turn is now interrupted (terminal); new turn creation must succeed
        turn2 = self.store.create_model_turn(
            self.actor, self.conversation, "msg2", "chat", "p", "m", "req-t2", "d2", context
        )
        self.assertTrue(turn2)
        self.assertNotEqual(turn1, turn2)

    # -------------------------------------------------------------------------
    # 6. State Machine & Lifecycle Transitions
    # -------------------------------------------------------------------------

    def test_full_lifecycle_planned_generating_completed(self):
        turn_id = self.store.create_model_turn(
            self.actor, self.conversation, "Hello", "chat", "p", "m", "req-fl-1", "d1", {"ctx": 1}
        )
        self.assertEqual(self.store.get_model_turn(self.actor, turn_id)["state"], "planned")

        started = self.store.start_model_turn(self.actor, turn_id)
        self.assertEqual(started["state"], "generating")

        usage = {"input_tokens": 15, "output_tokens": 30, "total_tokens": 45}
        completed = self.store.complete_model_turn(
            self.actor,
            turn_id,
            reply="World!",
            response_payload={"reply": "World!", "extra": "data"},
            usage=usage,
        )
        self.assertEqual(completed["state"], "completed")
        self.assertEqual(completed["response"]["reply"], "World!")
        self.assertEqual(completed["usage"], usage)
        self.assertIsNotNone(completed["assistant_message"])

        # Verify assistant message exists in messages table
        msgs = self.store.messages(self.actor, self.conversation)
        self.assertEqual(len(msgs), 2)
        self.assertEqual(msgs[1]["id"], completed["assistant_message"])
        self.assertEqual(msgs[1]["role"], "assistant")
        self.assertEqual(msgs[1]["content"], "World!")

        # Verify events emitted in order
        events = [e["kind"] for e in self.store.events(self.actor, self.project)]
        self.assertIn("model_turn.created", events)
        self.assertIn("model_turn.generating", events)
        self.assertIn("model_turn.completed", events)

    def test_lifecycle_planned_failed(self):
        turn_id = self.store.create_model_turn(
            self.actor, self.conversation, "Hello", "chat", "p", "m", "req-fail-1", "d1", {"ctx": 1}
        )
        failed = self.store.fail_model_turn(self.actor, turn_id, "dispatch_failed")
        self.assertEqual(failed["state"], "failed")
        self.assertEqual(failed["error"], "dispatch_failed")
        self.assertIsNone(failed["assistant_message"])

    def test_lifecycle_generating_failed_with_usage(self):
        turn_id = self.store.create_model_turn(
            self.actor, self.conversation, "Hello", "chat", "p", "m", "req-fail-2", "d1", {"ctx": 1}
        )
        self.store.start_model_turn(self.actor, turn_id)
        usage = {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}
        failed = self.store.fail_model_turn(self.actor, turn_id, "provider_timeout", usage=usage)
        self.assertEqual(failed["state"], "failed")
        self.assertEqual(failed["error"], "provider_timeout")
        self.assertEqual(failed["usage"], usage)

    def test_lifecycle_interrupted_from_planned_and_generating(self):
        # From planned
        turn1 = self.store.create_model_turn(
            self.actor, self.conversation, "Hello 1", "chat", "p", "m", "req-int-1", "d1", {}
        )
        int1 = self.store.interrupt_model_turn(self.actor, turn1)
        self.assertEqual(int1["state"], "interrupted")

        # From generating
        turn2 = self.store.create_model_turn(
            self.actor, self.conversation, "Hello 2", "chat", "p", "m", "req-int-2", "d2", {}
        )
        self.store.start_model_turn(self.actor, turn2)
        int2 = self.store.interrupt_model_turn(self.actor, turn2)
        self.assertEqual(int2["state"], "interrupted")

    def test_illegal_state_transitions_raise_conflict(self):
        turn_id = self.store.create_model_turn(
            self.actor, self.conversation, "Hello", "chat", "p", "m", "req-ill-1", "d1", {}
        )
        # Cannot complete from planned
        with self.assertRaises(Conflict) as cm:
            self.store.complete_model_turn(self.actor, turn_id, "reply")
        self.assertIn("cannot complete", str(cm.exception))

        # Start to generating
        self.store.start_model_turn(self.actor, turn_id)

        # Complete to completed
        self.store.complete_model_turn(self.actor, turn_id, "reply")

        # Cannot start completed turn
        with self.assertRaises(Conflict) as cm:
            self.store.start_model_turn(self.actor, turn_id)
        self.assertIn("Turn is in 'completed' state; cannot start", str(cm.exception))

        # Cannot interrupt completed turn
        with self.assertRaises(Conflict) as cm:
            self.store.interrupt_model_turn(self.actor, turn_id)
        self.assertIn("Turn is terminal", str(cm.exception))

        # Cannot fail completed turn
        with self.assertRaises(Conflict) as cm:
            self.store.fail_model_turn(self.actor, turn_id, "generation_failed")
        self.assertIn("cannot fail", str(cm.exception))

    # -------------------------------------------------------------------------
    # 7. Late Callback Protection
    # -------------------------------------------------------------------------

    def test_late_complete_callback_on_interrupted_turn_fails_closed(self):
        """Late callback simulation: turn is interrupted during execution.

        Subsequent provider callback attempts complete_model_turn.
        Must fail closed: turn remains interrupted, no assistant message is added,
        no completion event is emitted.
        """
        turn_id = self.store.create_model_turn(
            self.actor, self.conversation, "Prompt", "chat", "p", "m", "req-late-1", "d1", {}
        )
        self.store.start_model_turn(self.actor, turn_id)

        # Interruption occurs
        self.store.interrupt_model_turn(self.actor, turn_id)
        turn_before = self.store.get_model_turn(self.actor, turn_id)
        self.assertEqual(turn_before["state"], "interrupted")
        msg_count_before = len(self.store.messages(self.actor, self.conversation))

        # Late completion callback arrives
        with self.assertRaises(Conflict) as cm:
            self.store.complete_model_turn(
                self.actor,
                turn_id,
                reply="Late ghost response",
                usage={"input_tokens": 10, "output_tokens": 10, "total_tokens": 20},
            )
        self.assertIn("cannot complete", str(cm.exception))

        # Verify state is unchanged
        turn_after = self.store.get_model_turn(self.actor, turn_id)
        self.assertEqual(turn_after["state"], "interrupted")
        self.assertIsNone(turn_after["response"])
        self.assertIsNone(turn_after["assistant_message"])

        # Verify no assistant message was appended
        msg_count_after = len(self.store.messages(self.actor, self.conversation))
        self.assertEqual(msg_count_before, msg_count_after)

        # Verify no model_turn.completed event
        events = [e["kind"] for e in self.store.events(self.actor, self.project)]
        self.assertNotIn("model_turn.completed", events)

    def test_late_fail_callback_on_completed_turn_fails_closed(self):
        turn_id = self.store.create_model_turn(
            self.actor, self.conversation, "Prompt", "chat", "p", "m", "req-late-2", "d1", {}
        )
        self.store.start_model_turn(self.actor, turn_id)
        self.store.complete_model_turn(self.actor, turn_id, reply="Answer")

        with self.assertRaises(Conflict):
            self.store.fail_model_turn(self.actor, turn_id, "generation_failed")

        turn = self.store.get_model_turn(self.actor, turn_id)
        self.assertEqual(turn["state"], "completed")

    # -------------------------------------------------------------------------
    # 8. Token Usage Accounting & Validation
    # -------------------------------------------------------------------------

    def test_token_usage_validation_and_accounting(self):
        turn_id = self.store.create_model_turn(
            self.actor, self.conversation, "Prompt", "chat", "p", "m", "req-u1", "d1", {}
        )
        self.store.start_model_turn(self.actor, turn_id)

        # Valid usage
        valid_usage = {
            "input_tokens": 100,
            "output_tokens": 50,
            "total_tokens": 150,
            "reasoning_tokens": 20,
        }
        completed = self.store.complete_model_turn(
            self.actor, turn_id, reply="Done", usage=valid_usage
        )
        self.assertEqual(completed["usage"], valid_usage)

    def test_token_usage_invalid_metadata_rejected(self):
        turn_id = self.store.create_model_turn(
            self.actor, self.conversation, "Prompt", "chat", "p", "m", "req-u2", "d1", {}
        )
        self.store.start_model_turn(self.actor, turn_id)

        # Invalid key
        with self.assertRaises(ValueError):
            self.store.complete_model_turn(
                self.actor, turn_id, reply="Done", usage={"invalid_key": 10}
            )

        # Negative token count
        with self.assertRaises(ValueError):
            self.store.complete_model_turn(
                self.actor, turn_id, reply="Done", usage={"input_tokens": -5}
            )

        # String token count
        with self.assertRaises(ValueError):
            self.store.complete_model_turn(
                self.actor, turn_id, reply="Done", usage={"input_tokens": "10"}  # type: ignore
            )

        # Token count > 100,000,000
        with self.assertRaises(ValueError):
            self.store.complete_model_turn(
                self.actor, turn_id, reply="Done", usage={"input_tokens": 100_000_001}
            )

    def test_update_model_turn_usage_on_generating_and_interrupted(self):
        turn_id = self.store.create_model_turn(
            self.actor, self.conversation, "Prompt", "chat", "p", "m", "req-rem-1", "d1", {}
        )
        # Cannot update usage in planned state
        with self.assertRaises(Conflict):
            self.store.update_model_turn_usage(
                self.actor, turn_id, {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}
            )

        self.store.start_model_turn(self.actor, turn_id)
        # Update usage while generating
        self.store.update_model_turn_usage(
            self.actor, turn_id, {"input_tokens": 20, "output_tokens": 10, "total_tokens": 30}
        )
        self.assertEqual(
            self.store.get_model_turn(self.actor, turn_id)["usage"],
            {"input_tokens": 20, "output_tokens": 10, "total_tokens": 30},
        )

        # Interrupt and update usage while interrupted
        self.store.interrupt_model_turn(self.actor, turn_id)
        self.store.update_model_turn_usage(
            self.actor, turn_id, {"input_tokens": 25, "output_tokens": 12, "total_tokens": 37}
        )
        self.assertEqual(
            self.store.get_model_turn(self.actor, turn_id)["usage"],
            {"input_tokens": 25, "output_tokens": 12, "total_tokens": 37},
        )

    # -------------------------------------------------------------------------
    # 9. Error Sanitization & Security
    # -------------------------------------------------------------------------

    def test_error_sanitization_masks_secrets_and_exceptions(self):
        self.assertIn("generation_failed", SAFE_FAILURE_CODES)
        self.assertIn("provider_timeout", SAFE_FAILURE_CODES)

        # Recognized error code is preserved
        self.assertEqual(sanitize_failure_code("provider_timeout"), "provider_timeout")
        self.assertEqual(sanitize_failure_code("provider_http_429"), "provider_http_429")

        # Unrecognized / secret-bearing strings sanitized to 'generation_failed'
        secret_leak = "KeyError: 'Bearer sk-secret-123456789' at line 42 in /var/internal/app.py"
        self.assertEqual(sanitize_failure_code(secret_leak), "generation_failed")

        # In fail_model_turn
        turn_id = self.store.create_model_turn(
            self.actor, self.conversation, "Prompt", "chat", "p", "m", "req-sec-1", "d1", {}
        )
        failed = self.store.fail_model_turn(self.actor, turn_id, secret_leak)
        self.assertEqual(failed["error"], "generation_failed")
        self.assertNotIn("sk-secret", failed["error"])

    # -------------------------------------------------------------------------
    # 10. Context Update & Checksum Verification
    # -------------------------------------------------------------------------

    def test_update_model_turn_context_in_planned_state(self):
        turn_id = self.store.create_model_turn(
            self.actor, self.conversation, "Prompt", "chat", "p", "m", "req-ctx-1", "d1", {"v": 1}
        )
        new_ctx = {"v": 2, "extra": "data", "nested": {"a": [1, 2, 3]}}
        self.store.update_model_turn_context(self.actor, turn_id, new_ctx)

        turn = self.store.get_model_turn(self.actor, turn_id)
        self.assertEqual(turn["context"], new_ctx)
        self.assertEqual(turn["context_sha256"], canonical_checksum(new_ctx))

        # Transition to generating; update should now fail
        self.store.start_model_turn(self.actor, turn_id)
        with self.assertRaises(Conflict) as cm:
            self.store.update_model_turn_context(self.actor, turn_id, {"v": 3})
        self.assertIn("planned state", str(cm.exception))

    # -------------------------------------------------------------------------
    # 11. Ownership & Authorization Barriers
    # -------------------------------------------------------------------------

    def test_cross_actor_boundaries_enforced(self):
        turn_id = self.store.create_model_turn(
            self.actor, self.conversation, "Prompt", "chat", "p", "m", "req-auth-1", "d1", {}
        )
        attacker = "bob"

        # Read blocked
        with self.assertRaises(Denied):
            self.store.get_model_turn(attacker, turn_id)
        with self.assertRaises(Denied):
            self.store.list_model_turns(attacker, self.conversation)

        # Writes blocked
        with self.assertRaises(Denied):
            self.store.create_model_turn(
                attacker, self.conversation, "Bad", "chat", "p", "m", "req-bad", "d-bad", {}
            )
        with self.assertRaises(Denied):
            self.store.start_model_turn(attacker, turn_id)
        with self.assertRaises(Denied):
            self.store.complete_model_turn(attacker, turn_id, "Bad reply")
        with self.assertRaises(Denied):
            self.store.fail_model_turn(attacker, turn_id, "generation_failed")
        with self.assertRaises(Denied):
            self.store.interrupt_model_turn(attacker, turn_id)
        with self.assertRaises(Denied):
            self.store.update_model_turn_context(attacker, turn_id, {})
        with self.assertRaises(Denied):
            self.store.update_model_turn_usage(attacker, turn_id, {"input_tokens": 10})

    # -------------------------------------------------------------------------
    # 12. Turn Listing & Ordering
    # -------------------------------------------------------------------------

    def test_list_model_turns_ordering_and_pagination(self):
        # Create 3 turns sequentially (completing or interrupting each so next can be created)
        turns = []
        for i in range(3):
            tid = self.store.create_model_turn(
                self.actor, self.conversation, f"Prompt {i}", "chat", "p", "m", f"req-seq-{i}", f"d-{i}", {}
            )
            self.store.start_model_turn(self.actor, tid)
            self.store.complete_model_turn(self.actor, tid, reply=f"Reply {i}")
            turns.append(tid)

        # list_model_turns returns in reverse chronological order (newest first)
        listing = self.store.list_model_turns(self.actor, self.conversation)
        self.assertEqual(len(listing), 3)
        self.assertEqual([t["id"] for t in listing], list(reversed(turns)))

        # Limit parameter works
        limited = self.store.list_model_turns(self.actor, self.conversation, limit=2)
        self.assertEqual(len(limited), 2)
        self.assertEqual([t["id"] for t in limited], [turns[2], turns[1]])

    # -------------------------------------------------------------------------
    # 13. Persistence Durability & Database Reopening
    # -------------------------------------------------------------------------

    def test_database_reopen_persists_all_states(self):
        # Create 5 conversations with turns in all 5 states:
        # 1: planned, 2: generating, 3: completed, 4: failed, 5: interrupted
        states_turns = {}

        # 1. Planned
        c1 = self.store.create_conversation(self.actor, self.project)
        t1 = self.store.create_model_turn(self.actor, c1, "P1", "chat", "p", "m", "r1", "d1", {"step": 1})
        states_turns[t1] = ("planned", None, None, None)

        # 2. Generating
        c2 = self.store.create_conversation(self.actor, self.project)
        t2 = self.store.create_model_turn(self.actor, c2, "P2", "chat", "p", "m", "r2", "d2", {"step": 2})
        self.store.start_model_turn(self.actor, t2)
        states_turns[t2] = ("generating", None, None, None)

        # 3. Completed
        c3 = self.store.create_conversation(self.actor, self.project)
        t3 = self.store.create_model_turn(self.actor, c3, "P3", "chat", "p", "m", "r3", "d3", {"step": 3})
        self.store.start_model_turn(self.actor, t3)
        u3 = {"input_tokens": 10, "output_tokens": 20, "total_tokens": 30}
        self.store.complete_model_turn(self.actor, t3, reply="Answer 3", usage=u3)
        states_turns[t3] = ("completed", "Answer 3", u3, None)

        # 4. Failed
        c4 = self.store.create_conversation(self.actor, self.project)
        t4 = self.store.create_model_turn(self.actor, c4, "P4", "chat", "p", "m", "r4", "d4", {"step": 4})
        self.store.start_model_turn(self.actor, t4)
        u4 = {"input_tokens": 5, "output_tokens": 0, "total_tokens": 5}
        self.store.fail_model_turn(self.actor, t4, "provider_timeout", usage=u4)
        states_turns[t4] = ("failed", None, u4, "provider_timeout")

        # 5. Interrupted
        c5 = self.store.create_conversation(self.actor, self.project)
        t5 = self.store.create_model_turn(self.actor, c5, "P5", "chat", "p", "m", "r5", "d5", {"step": 5})
        self.store.start_model_turn(self.actor, t5)
        self.store.interrupt_model_turn(self.actor, t5)
        states_turns[t5] = ("interrupted", None, None, None)

        # Close database
        self.store.close()

        # Reopen with fresh CodingStore instance
        with CodingStore(self.db_path) as store2:
            self.assertGreaterEqual(store2.db.execute("PRAGMA user_version").fetchone()[0], 4)

            for tid, (expected_state, expected_reply, expected_usage, expected_err) in states_turns.items():
                turn = store2.get_model_turn(self.actor, tid)
                self.assertEqual(turn["state"], expected_state)
                if expected_reply:
                    self.assertEqual(turn["response"]["reply"], expected_reply)
                if expected_usage:
                    self.assertEqual(turn["usage"], expected_usage)
                if expected_err:
                    self.assertEqual(turn["error"], expected_err)

    # -------------------------------------------------------------------------
    # 14. Standalone Subprocess Import Proof (Zero Jarvis Dependency)
    # -------------------------------------------------------------------------

    def test_standalone_subprocess_without_jarvis_imports(self):
        """Verify CodingStore model-turn operations execute in an isolated Python subprocess

        whose sys.path excludes all Jarvis directories.
        """
        repo_root = Path(__file__).resolve().parent.parent
        service_src = str(repo_root / "services" / "coding" / "src")

        escaped_src = service_src.replace("\\", "\\\\")
        escaped_tmp = os.path.join(self.temp_dir, "sub_model_turn.sqlite3").replace("\\", "\\\\")

        code = f"""
import sys
# Ensure only skyra_coding_service is in sys.path
sys.path = ['{escaped_src}'] + [p for p in sys.path if 'jarvis' not in p.lower() and 'site-packages' not in p.lower() or 'stdlib' in p.lower() or 'python3' in p.lower()]
import os

from skyra_coding_service.store import CodingStore, SCHEMA_VERSION

assert SCHEMA_VERSION >= 4, f"Expected >= 4, got {{SCHEMA_VERSION}}"

db_path = r'{escaped_tmp}'
with CodingStore(db_path) as store:
    p = store.create_project('sub_actor', 'SubProj')
    c = store.create_conversation('sub_actor', p)
    t = store.create_model_turn('sub_actor', c, 'Hello Subprocess', 'chat', 'p', 'm', 'req-sub', 'd-sub', {{'ctx': 1}})
    store.start_model_turn('sub_actor', t)
    store.complete_model_turn('sub_actor', t, reply='Subprocess Reply', usage={{'input_tokens': 10, 'output_tokens': 20, 'total_tokens': 30}})
    
    turn = store.get_model_turn('sub_actor', t)
    assert turn['state'] == 'completed'
    assert turn['response']['reply'] == 'Subprocess Reply'
    assert turn['usage']['total_tokens'] == 30

# Verify jarvis was never imported
loaded_modules = [m for m in sys.modules if 'jarvis' in m.lower()]
assert len(loaded_modules) == 0, f"Jarvis modules detected: {{loaded_modules}}"

print("SUBPROCESS_PERSISTENCE_SUCCESS")
"""

        result = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(
            result.returncode,
            0,
            f"Subprocess failed with code {result.returncode}:\nStdout: {result.stdout}\nStderr: {result.stderr}",
        )
        self.assertIn("SUBPROCESS_PERSISTENCE_SUCCESS", result.stdout)


class TestRequestDigestAndIdentityMutations(unittest.TestCase):
    """Adversarial tests for request identity, digest integrity, and mutated replays (Section 5)."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_digest.sqlite3")
        self.store = CodingStore(self.db_path)
        self.actor = "alice"
        self.project = self.store.create_project(self.actor, "DigestProj")
        self.conversation = self.store.create_conversation(self.actor, self.project)
        self.base_context = {"task": "initial"}
        self.turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conversation,
            content="Base content",
            mode="chat",
            provider="base_p",
            model="base_m",
            request_id="req-digest-base",
            digest="digest-original",
            context=self.base_context,
        )

    def tearDown(self):
        self.store.close()

    def test_reused_request_id_with_mutated_content_raises_conflict(self):
        # Same request_id and digest, but different content
        with self.assertRaises(Conflict) as cm:
            self.store.create_model_turn(
                actor=self.actor,
                conversation_id=self.conversation,
                content="MUTATED content",
                mode="chat",
                provider="base_p",
                model="base_m",
                request_id="req-digest-base",
                digest="digest-original",
                context=self.base_context,
            )
        self.assertIn("Request ID reused with different parameters", str(cm.exception))

    def test_reused_request_id_with_mutated_provider_raises_conflict(self):
        with self.assertRaises(Conflict) as cm:
            self.store.create_model_turn(
                actor=self.actor,
                conversation_id=self.conversation,
                content="Base content",
                mode="chat",
                provider="MUTATED_provider",
                model="base_m",
                request_id="req-digest-base",
                digest="digest-original",
                context=self.base_context,
            )
        self.assertIn("Request ID reused with different parameters", str(cm.exception))

    def test_reused_request_id_with_mutated_model_raises_conflict(self):
        with self.assertRaises(Conflict) as cm:
            self.store.create_model_turn(
                actor=self.actor,
                conversation_id=self.conversation,
                content="Base content",
                mode="chat",
                provider="base_p",
                model="MUTATED_model",
                request_id="req-digest-base",
                digest="digest-original",
                context=self.base_context,
            )
        self.assertIn("Request ID reused with different parameters", str(cm.exception))

    def test_reused_request_id_with_mutated_mode_raises_conflict(self):
        with self.assertRaises(Conflict) as cm:
            self.store.create_model_turn(
                actor=self.actor,
                conversation_id=self.conversation,
                content="Base content",
                mode="plan",
                provider="base_p",
                model="base_m",
                request_id="req-digest-base",
                digest="digest-original",
                context=self.base_context,
            )
        self.assertIn("Request ID reused with different parameters", str(cm.exception))

    def test_reused_request_id_with_mutated_digest_raises_conflict(self):
        with self.assertRaises(Conflict) as cm:
            self.store.create_model_turn(
                actor=self.actor,
                conversation_id=self.conversation,
                content="Base content",
                mode="chat",
                provider="base_p",
                model="base_m",
                request_id="req-digest-base",
                digest="MUTATED_digest",
                context=self.base_context,
            )
        self.assertIn("Request ID reused with different parameters", str(cm.exception))

    def test_identical_replay_returns_existing_turn_without_side_effects(self):
        msg_count_before = len(self.store.messages(self.actor, self.conversation))
        event_count_before = len(self.store.events(self.actor, self.project))

        returned_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conversation,
            content="Base content",
            mode="chat",
            provider="base_p",
            model="base_m",
            request_id="req-digest-base",
            digest="digest-original",
            context=self.base_context,
        )
        self.assertEqual(returned_id, self.turn_id)
        self.assertEqual(len(self.store.messages(self.actor, self.conversation)), msg_count_before)
        self.assertEqual(len(self.store.events(self.actor, self.project)), event_count_before)

    def test_scoped_request_id_in_different_conversation_does_not_conflict(self):
        conv2 = self.store.create_conversation(self.actor, self.project)
        turn2 = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=conv2,
            content="Base content",
            mode="chat",
            provider="base_p",
            model="base_m",
            request_id="req-digest-base",
            digest="digest-original",
            context=self.base_context,
        )
        self.assertNotEqual(turn2, self.turn_id)


class TestUserMessageIntegrity(unittest.TestCase):
    """Adversarial tests for initiating user-message references and validation (Section 6)."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_user_msg.sqlite3")
        self.store = CodingStore(self.db_path)
        self.actor = "alice"
        self.project = self.store.create_project(self.actor, "UserMsgProj")
        self.conversation = self.store.create_conversation(self.actor, self.project)

    def tearDown(self):
        self.store.close()

    def test_valid_pre_existing_initiating_user_message_accepted(self):
        user_msg = self.store.append_message(
            self.actor, self.conversation, "user", "Existing prompt", "req-user-msg-1"
        )
        turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conversation,
            content="Existing prompt",
            mode="chat",
            provider="p",
            model="m",
            request_id="req-t-user-msg",
            digest="d-user-msg",
            context={},
            user_message=user_msg,
        )
        turn = self.store.get_model_turn(self.actor, turn_id)
        self.assertEqual(turn["user_message"], user_msg)
        msgs = self.store.messages(self.actor, self.conversation)
        self.assertEqual(len(msgs), 1)  # No duplicate message created

    def test_missing_initiating_user_message_rejected(self):
        with self.assertRaises(Conflict) as cm:
            self.store.create_model_turn(
                actor=self.actor,
                conversation_id=self.conversation,
                content="Prompt",
                mode="chat",
                provider="p",
                model="m",
                request_id="req-missing-msg",
                digest="d1",
                context={},
                user_message=999999,
            )
        self.assertIn("does not exist", str(cm.exception))

    def test_initiating_user_message_from_different_conversation_rejected(self):
        conv2 = self.store.create_conversation(self.actor, self.project)
        msg_in_conv2 = self.store.append_message(
            self.actor, conv2, "user", "Prompt in other conv", "req-c2"
        )

        with self.assertRaises(Conflict) as cm:
            self.store.create_model_turn(
                actor=self.actor,
                conversation_id=self.conversation,
                content="Prompt in other conv",
                mode="chat",
                provider="p",
                model="m",
                request_id="req-diff-conv-msg",
                digest="d1",
                context={},
                user_message=msg_in_conv2,
            )
        self.assertIn("different conversation", str(cm.exception))

    def test_initiating_message_with_assistant_role_rejected(self):
        asst_msg = self.store.append_message(
            self.actor, self.conversation, "assistant", "Answer", "req-asst-1"
        )
        with self.assertRaises(Conflict) as cm:
            self.store.create_model_turn(
                actor=self.actor,
                conversation_id=self.conversation,
                content="Answer",
                mode="chat",
                provider="p",
                model="m",
                request_id="req-asst-as-user",
                digest="d1",
                context={},
                user_message=asst_msg,
            )
        self.assertIn("must have role 'user'", str(cm.exception))

    def test_initiating_message_with_tool_role_rejected(self):
        tool_msg = self.store.append_message(
            self.actor, self.conversation, "tool", "Receipt", "req-tool-1"
        )
        with self.assertRaises(Conflict) as cm:
            self.store.create_model_turn(
                actor=self.actor,
                conversation_id=self.conversation,
                content="Receipt",
                mode="chat",
                provider="p",
                model="m",
                request_id="req-tool-as-user",
                digest="d1",
                context={},
                user_message=tool_msg,
            )
        self.assertIn("must have role 'user'", str(cm.exception))

    def test_initiating_message_content_mismatch_rejected(self):
        user_msg = self.store.append_message(
            self.actor, self.conversation, "user", "Actual content", "req-actual"
        )
        with self.assertRaises(Conflict) as cm:
            self.store.create_model_turn(
                actor=self.actor,
                conversation_id=self.conversation,
                content="Different content",
                mode="chat",
                provider="p",
                model="m",
                request_id="req-mismatch-msg",
                digest="d1",
                context={},
                user_message=user_msg,
            )
        self.assertIn("content mismatch", str(cm.exception))


class TestAssistantMessageIntegrityAndIdempotency(unittest.TestCase):
    """Adversarial tests for assistant message references, replay idempotency, and atomicity (Section 7)."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_asst_msg.sqlite3")
        self.store = CodingStore(self.db_path)
        self.actor = "alice"
        self.project = self.store.create_project(self.actor, "AsstMsgProj")
        self.conversation = self.store.create_conversation(self.actor, self.project)
        self.turn_id = self.store.create_model_turn(
            self.actor, self.conversation, "Hello", "chat", "p", "m", "req-asst-t", "d-asst-t", {}
        )
        self.store.start_model_turn(self.actor, self.turn_id)

    def tearDown(self):
        self.store.close()

    def test_complete_creates_assistant_message_atomically(self):
        completed = self.store.complete_model_turn(
            self.actor, self.turn_id, reply="Hello human!"
        )
        self.assertEqual(completed["state"], "completed")
        asst_msg_id = completed["assistant_message"]
        self.assertIsNotNone(asst_msg_id)

        # Inspect messages table directly
        msg = self.store.db.execute("SELECT * FROM messages WHERE id=?", (asst_msg_id,)).fetchone()
        self.assertIsNotNone(msg)
        self.assertEqual(msg["conversation"], self.conversation)
        self.assertEqual(msg["role"], "assistant")
        self.assertEqual(msg["content"], "Hello human!")
        self.assertEqual(msg["request_id"], f"model-assistant:{self.turn_id}")

    def test_identical_callback_replay_is_idempotent(self):
        first_res = self.store.complete_model_turn(
            self.actor, self.turn_id, reply="Idempotent response", usage={"total_tokens": 50}
        )
        msgs_before = len(self.store.messages(self.actor, self.conversation))
        events_before = len(self.store.events(self.actor, self.project))

        # Replay completion with identical reply
        second_res = self.store.complete_model_turn(
            self.actor, self.turn_id, reply="Idempotent response", usage={"total_tokens": 50}
        )
        self.assertEqual(first_res["id"], second_res["id"])
        self.assertEqual(first_res["assistant_message"], second_res["assistant_message"])

        # No duplicate message appended
        msgs_after = len(self.store.messages(self.actor, self.conversation))
        self.assertEqual(msgs_before, msgs_after)

        # No duplicate completion event emitted
        events_after = len(self.store.events(self.actor, self.project))
        self.assertEqual(events_before, events_after)

    def test_conflicting_callback_replay_does_not_overwrite(self):
        self.store.complete_model_turn(
            self.actor, self.turn_id, reply="Original answer"
        )
        # Attempt completion with different reply
        with self.assertRaises(Conflict) as cm:
            self.store.complete_model_turn(
                self.actor, self.turn_id, reply="CONFLICTING answer"
            )
        self.assertIn("already completed with different response", str(cm.exception))

        # Stored turn remains unchanged
        turn = self.store.get_model_turn(self.actor, self.turn_id)
        self.assertEqual(turn["response"]["reply"], "Original answer")


class TestStateTransitionsAndConstraints(unittest.TestCase):
    """Adversarial tests for state machine transitions, repeated calls, and database corruption (Sections 8 & 9)."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_states.sqlite3")
        self.store = CodingStore(self.db_path)
        self.actor = "alice"
        self.project = self.store.create_project(self.actor, "StatesProj")
        self.conversation = self.store.create_conversation(self.actor, self.project)

    def tearDown(self):
        self.store.close()

    def test_repeated_start_is_idempotent(self):
        t = self.store.create_model_turn(self.actor, self.conversation, "p", "chat", "p", "m", "r1", "d1", {})
        res1 = self.store.start_model_turn(self.actor, t)
        self.assertEqual(res1["state"], "generating")
        res2 = self.store.start_model_turn(self.actor, t)
        self.assertEqual(res2["state"], "generating")

    def test_repeated_interruption_raises_conflict(self):
        t = self.store.create_model_turn(self.actor, self.conversation, "p", "chat", "p", "m", "r2", "d2", {})
        self.store.interrupt_model_turn(self.actor, t)
        with self.assertRaises(Conflict) as cm:
            self.store.interrupt_model_turn(self.actor, t)
        self.assertIn("Turn is terminal", str(cm.exception))

    def test_repeated_failure_matching_is_idempotent(self):
        t = self.store.create_model_turn(self.actor, self.conversation, "p", "chat", "p", "m", "r3", "d3", {})
        f1 = self.store.fail_model_turn(self.actor, t, "dispatch_failed")
        self.assertEqual(f1["state"], "failed")
        f2 = self.store.fail_model_turn(self.actor, t, "dispatch_failed")
        self.assertEqual(f2["state"], "failed")

    def test_repeated_failure_conflicting_raises_conflict(self):
        t = self.store.create_model_turn(self.actor, self.conversation, "p", "chat", "p", "m", "r4", "d4", {})
        self.store.fail_model_turn(self.actor, t, "dispatch_failed")
        with self.assertRaises(Conflict) as cm:
            self.store.fail_model_turn(self.actor, t, "timeout")
        self.assertIn("already failed with different error", str(cm.exception))

    def test_direct_sql_corrupted_state_rejected(self):
        t = self.store.create_model_turn(self.actor, self.conversation, "p", "chat", "p", "m", "r5", "d5", {})
        self.store.db.execute("UPDATE model_turns SET state='INVALID_STATE_VALUE' WHERE id=?", (t,))
        with self.assertRaises(Conflict) as cm:
            self.store.get_model_turn(self.actor, t)
        self.assertIn("invalid state", str(cm.exception))

    def test_direct_sql_corrupted_mode_rejected(self):
        t = self.store.create_model_turn(self.actor, self.conversation, "p", "chat", "p", "m", "r6", "d6", {})
        self.store.db.execute("UPDATE model_turns SET mode='INVALID_MODE' WHERE id=?", (t,))
        with self.assertRaises(Conflict) as cm:
            self.store.get_model_turn(self.actor, t)
        self.assertIn("invalid mode", str(cm.exception))


class TestConcurrentTerminalTransitions(unittest.TestCase):
    """Mandatory concurrency gate: multi-threaded race conditions on WAL databases (Section 10)."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_concurrent.sqlite3")
        self.store = CodingStore(self.db_path)
        self.actor = "alice"
        self.project = self.store.create_project(self.actor, "ConcProj")
        self.conversation = self.store.create_conversation(self.actor, self.project)
        self.store.close()

    def test_race_completion_and_interruption(self):
        """Simulate completion racing interruption using independent store connections."""
        with CodingStore(self.db_path) as s:
            t = s.create_model_turn(self.actor, self.conversation, "Race prompt", "chat", "p", "m", "r-race-1", "d1", {})
            s.start_model_turn(self.actor, t)

        barrier = threading.Barrier(2)
        outcomes = {}

        def complete_worker():
            with CodingStore(self.db_path, timeout=15.0) as s:
                try:
                    barrier.wait(timeout=5.0)
                    res = s.complete_model_turn(self.actor, t, reply="Race completion reply")
                    outcomes["complete"] = ("success", res["state"])
                except Exception as e:
                    outcomes["complete"] = ("error", type(e).__name__)

        def interrupt_worker():
            with CodingStore(self.db_path, timeout=15.0) as s:
                try:
                    barrier.wait(timeout=5.0)
                    res = s.interrupt_model_turn(self.actor, t)
                    outcomes["interrupt"] = ("success", res["state"])
                except Exception as e:
                    outcomes["interrupt"] = ("error", type(e).__name__)

        th1 = threading.Thread(target=complete_worker)
        th2 = threading.Thread(target=interrupt_worker)
        th1.start()
        th2.start()
        th1.join()
        th2.join()

        # Exactly one outcome wins, the other raises Conflict
        with CodingStore(self.db_path) as s:
            final_turn = s.get_model_turn(self.actor, t)
            self.assertIn(final_turn["state"], ("completed", "interrupted"))
            msgs = s.messages(self.actor, self.conversation)
            if final_turn["state"] == "interrupted":
                # If interruption won, NO assistant message must exist
                asst_msgs = [m for m in msgs if m["role"] == "assistant"]
                self.assertEqual(len(asst_msgs), 0)
            else:
                # If completion won, exactly ONE assistant message must exist
                asst_msgs = [m for m in msgs if m["role"] == "assistant"]
                self.assertEqual(len(asst_msgs), 1)

    def test_race_duplicate_completion_with_conflicting_replies(self):
        with CodingStore(self.db_path) as s:
            t = s.create_model_turn(self.actor, self.conversation, "Prompt", "chat", "p", "m", "r-race-2", "d2", {})
            s.start_model_turn(self.actor, t)

        barrier = threading.Barrier(2)
        outcomes = []

        def worker(reply):
            with CodingStore(self.db_path, timeout=15.0) as s:
                try:
                    barrier.wait(timeout=5.0)
                    s.complete_model_turn(self.actor, t, reply=reply)
                    outcomes.append("success")
                except Conflict:
                    outcomes.append("conflict")

        t1 = threading.Thread(target=worker, args=("Reply A",))
        t2 = threading.Thread(target=worker, args=("Reply B",))
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        self.assertIn("success", outcomes)
        self.assertIn("conflict", outcomes)

        # Inspect final state: exactly one assistant message was created
        with CodingStore(self.db_path) as s:
            turn = s.get_model_turn(self.actor, t)
            self.assertEqual(turn["state"], "completed")
            msgs = s.messages(self.actor, self.conversation)
            asst_msgs = [m for m in msgs if m["role"] == "assistant"]
            self.assertEqual(len(asst_msgs), 1)

    def test_race_concurrent_creation_for_same_conversation(self):
        barrier = threading.Barrier(2)
        outcomes = []

        def worker(req_id):
            with CodingStore(self.db_path, timeout=15.0) as s:
                try:
                    barrier.wait(timeout=5.0)
                    tid = s.create_model_turn(
                        self.actor, self.conversation, f"Msg {req_id}", "chat", "p", "m", req_id, f"d-{req_id}", {}
                    )
                    outcomes.append(("success", tid))
                except Conflict:
                    outcomes.append(("conflict", None))

        t1 = threading.Thread(target=worker, args=("req-c-1",))
        t2 = threading.Thread(target=worker, args=("req-c-2",))
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        successes = [o for o in outcomes if o[0] == "success"]
        conflicts = [o for o in outcomes if o[0] == "conflict"]
        self.assertEqual(len(successes), 1)
        self.assertEqual(len(conflicts), 1)


class TestFailureInjectionAndRollback(unittest.TestCase):
    """Transactional failure injection tests verifying atomic rollback (Section 16)."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_failure_inj.sqlite3")
        self.store = CodingStore(self.db_path)
        self.actor = "alice"
        self.project = self.store.create_project(self.actor, "InjProj")
        self.conversation = self.store.create_conversation(self.actor, self.project)

    def tearDown(self):
        self.store.close()

    def test_failure_during_create_rolls_back_user_message(self):
        """Simulate an exception after append_message during create_model_turn using a native SQLite trigger."""
        self.store.db.execute(
            "CREATE TRIGGER fail_mt_insert BEFORE INSERT ON model_turns "
            "BEGIN SELECT RAISE(ABORT, 'Simulated disk error on model_turns insert'); END;"
        )
        try:
            with self.assertRaises(sqlite3.IntegrityError):
                self.store.create_model_turn(
                    self.actor, self.conversation, "Prompt that will fail", "chat", "p", "m", "r-fail", "d-fail", {}
                )
        finally:
            self.store.db.execute("DROP TRIGGER IF EXISTS fail_mt_insert;")

        # Verify rollback: zero messages appended
        msgs = self.store.messages(self.actor, self.conversation)
        self.assertEqual(len(msgs), 0)

        # PRAGMA foreign_key_check passes
        fk_errors = self.store.db.execute("PRAGMA foreign_key_check").fetchall()
        self.assertEqual(len(fk_errors), 0)

    def test_failure_during_complete_rolls_back_assistant_message(self):
        """Simulate an exception after append_message during complete_model_turn using a native SQLite trigger."""
        turn_id = self.store.create_model_turn(
            self.actor, self.conversation, "Prompt", "chat", "p", "m", "r-c-fail", "d-c-fail", {}
        )
        self.store.start_model_turn(self.actor, turn_id)

        self.store.db.execute(
            "CREATE TRIGGER fail_mt_complete BEFORE UPDATE OF state ON model_turns "
            "WHEN NEW.state = 'completed' "
            "BEGIN SELECT RAISE(ABORT, 'Simulated disk error on completion update'); END;"
        )
        try:
            with self.assertRaises(sqlite3.IntegrityError):
                self.store.complete_model_turn(self.actor, turn_id, reply="Will fail")
        finally:
            self.store.db.execute("DROP TRIGGER IF EXISTS fail_mt_complete;")

        # Turn remains in generating state
        turn = self.store.get_model_turn(self.actor, turn_id)
        self.assertEqual(turn["state"], "generating")
        self.assertIsNone(turn["assistant_message"])

        # Assistant message was rolled back
        msgs = self.store.messages(self.actor, self.conversation)
        asst_msgs = [m for m in msgs if m["role"] == "assistant"]
        self.assertEqual(len(asst_msgs), 0)

        # Integrity verified
        fk_errors = self.store.db.execute("PRAGMA foreign_key_check").fetchall()
        self.assertEqual(len(fk_errors), 0)

    def test_failure_during_event_emission_rolls_back_transaction(self):
        """Simulate failure during event emission and verify complete transaction rollback."""
        from unittest.mock import patch
        turn_id = self.store.create_model_turn(
            self.actor, self.conversation, "Prompt", "chat", "p", "m", "r-ev-fail", "d-ev-fail", {}
        )
        self.store.start_model_turn(self.actor, turn_id)

        with patch.object(self.store, "_event", side_effect=RuntimeError("Simulated event failure")):
            with self.assertRaises(RuntimeError):
                self.store.complete_model_turn(self.actor, turn_id, reply="Will fail on event")

        # Turn remains generating; assistant message rolled back
        turn = self.store.get_model_turn(self.actor, turn_id)
        self.assertEqual(turn["state"], "generating")
        msgs = self.store.messages(self.actor, self.conversation)
        asst_msgs = [m for m in msgs if m["role"] == "assistant"]
        self.assertEqual(len(asst_msgs), 0)


class TestAtomicAttachmentReferenceAdmissionAndRaceResolution(unittest.TestCase):
    """Work Order SKYRA-C-04C-F-D: Atomic attachment reference admission and reverse removal-race resolution."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_race.sqlite3")
        self.store = CodingStore(self.db_path)
        self.actor = "alice"
        self.project = self.store.create_project(self.actor, "Race Test Project")
        self.conversation = self.store.create_conversation(self.actor, self.project)

    def tearDown(self):
        self.store.close()

    def _create_attachment(self, name="file.txt", state="ready", conversation=None):
        conv = conversation or self.conversation
        req = identifier()
        sha = "a" * 64
        rec = self.store.reserve_attachment(self.actor, conv, name, 100, sha, req)
        att_id = rec["attachment_id"]
        if state in ("ready", "failed"):
            self.store.record_attachment_progress(
                self.actor, conv, att_id, 100, state=state, verified=(state == "ready")
            )
        elif state == "removed":
            self.store.record_attachment_progress(self.actor, conv, att_id, 100, state="ready", verified=True)
            self.store.mark_attachment_removed(self.actor, conv, att_id)
        return att_id

    # 1. Valid Reference Admission
    def test_valid_reference_admission_object_and_scalar_shapes(self):
        att1 = self._create_attachment("f1.txt", state="ready")
        att2 = self._create_attachment("f2.txt", state="ready")
        context = {
            "project_context": {
                "attachments": [
                    {"id": att1, "name": "f1.txt"},
                    att2,
                ]
            }
        }
        turn_id = self.store.create_model_turn(
            self.actor, self.conversation, "Valid prompt", "chat", "p", "m", "r-valid", "d-valid", context
        )
        self.assertIsInstance(turn_id, str)
        self.assertTrue(self.store.is_attachment_referenced(self.conversation, att1))
        self.assertTrue(self.store.is_attachment_referenced(self.conversation, att2))

    # 2. Reject Missing Attachment
    def test_rejects_missing_attachment_reference(self):
        fake_id = "0123456789abcdef0123456789abcdef"
        context = {"project_context": {"attachments": [{"id": fake_id}]}}
        with self.assertRaises(Conflict) as cm:
            self.store.create_model_turn(
                self.actor, self.conversation, "Prompt", "chat", "p", "m", "r-miss", "d-miss", context
            )
        self.assertIn("does not exist", str(cm.exception))
        # Verify rollback: zero messages appended
        self.assertEqual(len(self.store.messages(self.actor, self.conversation)), 0)

    # 3. Reject Non-Ready States
    def test_rejects_non_ready_attachment_states(self):
        att_up = self._create_attachment("up.txt", state="uploading")
        att_fail = self._create_attachment("fail.txt", state="failed")
        att_rem = self._create_attachment("rem.txt", state="removed")

        for bad_id, expected_state in [(att_up, "uploading"), (att_fail, "failed"), (att_rem, "removed")]:
            with self.assertRaises(Conflict) as cm:
                self.store.create_model_turn(
                    self.actor, self.conversation, "Prompt", "chat", "p", "m",
                    f"r-{expected_state}", f"d-{expected_state}",
                    {"project_context": {"attachments": [bad_id]}},
                )
            self.assertIn(f"is not ready (state='{expected_state}')", str(cm.exception))

    # 4. Reject Cross-Conversation Attachment
    def test_rejects_cross_conversation_attachment_reference(self):
        conv2 = self.store.create_conversation(self.actor, self.project)
        att_c2 = self._create_attachment("c2.txt", state="ready", conversation=conv2)

        context = {"project_context": {"attachments": [{"id": att_c2}]}}
        with self.assertRaises(Denied) as cm:
            self.store.create_model_turn(
                self.actor, self.conversation, "Prompt", "chat", "p", "m", "r-cross", "d-cross", context
            )
        self.assertIn("belongs to a different conversation", str(cm.exception))

    # 5. Reject Malformed Declared Reference Structures
    def test_rejects_malformed_declared_reference_structures(self):
        att_valid = self._create_attachment("valid.txt", state="ready")
        malformed_cases = [
            ("attachments is str", {"project_context": {"attachments": "not-a-list"}}),
            ("attachments is dict", {"project_context": {"attachments": {"id": att_valid}}}),
            ("null item", {"project_context": {"attachments": [None]}}),
            ("int item", {"project_context": {"attachments": [123]}}),
            ("bool item", {"project_context": {"attachments": [True]}}),
            ("object missing id", {"project_context": {"attachments": [{"name": "file.txt"}]}}),
            ("object id is int", {"project_context": {"attachments": [{"id": 12345}]}}),
            ("id invalid format", {"project_context": {"attachments": ["not-a-32-hex-id"]}}),
            ("nested list", {"project_context": {"attachments": [[att_valid]]}}),
        ]
        for label, ctx in malformed_cases:
            with self.assertRaises(ValueError, msg=f"Failed on: {label}"):
                self.store.create_model_turn(
                    self.actor, self.conversation, "Prompt", "chat", "p", "m",
                    f"r-mal-{label[:6]}", f"d-mal-{label[:6]}", ctx
                )

    # 6. Multiple Attachments Atomic Validation
    def test_multiple_attachments_atomic_validation_and_rollback(self):
        att1 = self._create_attachment("m1.txt", state="ready")
        att2 = self._create_attachment("m2.txt", state="ready")
        att_bad = self._create_attachment("bad.txt", state="uploading")

        context = {"project_context": {"attachments": [{"id": att1}, att2, {"id": att_bad}]}}
        with self.assertRaises(Conflict) as cm:
            self.store.create_model_turn(
                self.actor, self.conversation, "Prompt", "chat", "p", "m", "r-multi", "d-multi", context
            )
        self.assertIn("is not ready", str(cm.exception))
        # Ensure zero turns created, and att1, att2 remain completely unreferenced
        self.assertFalse(self.store.is_attachment_referenced(self.conversation, att1))
        self.assertFalse(self.store.is_attachment_referenced(self.conversation, att2))
        self.assertEqual(len(self.store.messages(self.actor, self.conversation)), 0)

    # 7. Idempotent Replay with Attachments
    def test_idempotent_replay_with_attachments(self):
        att = self._create_attachment("idemp.txt", state="ready")
        context = {"project_context": {"attachments": [att]}}
        t1 = self.store.create_model_turn(
            self.actor, self.conversation, "Prompt", "chat", "p", "m", "r-idemp", "d-idemp", context
        )
        # Replay identical
        t2 = self.store.create_model_turn(
            self.actor, self.conversation, "Prompt", "chat", "p", "m", "r-idemp", "d-idemp", context
        )
        self.assertEqual(t1, t2)
        # Verify single turn and message
        turns = self.store.list_model_turns(self.actor, self.conversation)
        self.assertEqual(len(turns), 1)

    # 8. Context Update Atomic Validation
    def test_update_model_turn_context_atomic_validation(self):
        turn_id = self.store.create_model_turn(
            self.actor, self.conversation, "Initial", "chat", "p", "m", "r-upd", "d-upd", {}
        )
        att = self._create_attachment("upd.txt", state="ready")
        self.assertFalse(self.store.is_attachment_referenced(self.conversation, att))

        # Update planned turn with valid attachment
        self.store.update_model_turn_context(self.actor, turn_id, {"project_context": {"attachments": [att]}})
        self.assertTrue(self.store.is_attachment_referenced(self.conversation, att))

        # Update with missing attachment fails
        with self.assertRaises(Conflict):
            self.store.update_model_turn_context(
                self.actor, turn_id, {"project_context": {"attachments": ["0" * 32]}}
            )

        # Update non-planned turn fails
        self.store.start_model_turn(self.actor, turn_id)
        with self.assertRaises(Conflict):
            self.store.update_model_turn_context(self.actor, turn_id, {})

    # 9. Deterministic Race: Reference Wins
    def test_deterministic_race_reference_wins(self):
        att = self._create_attachment("race1.txt", state="ready")
        self.store.close()

        # Conn A creates model turn referencing att
        with CodingStore(self.db_path, timeout=10.0) as s_a:
            t = s_a.create_model_turn(
                self.actor, self.conversation, "Prompt", "chat", "p", "m", "r-win", "d-win",
                {"project_context": {"attachments": [att]}},
            )
            self.assertIsInstance(t, str)

        # Conn B attempts to remove the attachment -> Must fail with Conflict
        with CodingStore(self.db_path, timeout=10.0) as s_b:
            with self.assertRaises(Conflict) as cm:
                s_b.mark_attachment_removed(self.actor, self.conversation, att)
            self.assertIn("saved chat history", str(cm.exception))
            # Attachment remains ready
            att_rec = s_b.get_attachment(self.actor, self.conversation, att)
            self.assertEqual(att_rec["state"], "ready")

        self.store = CodingStore(self.db_path)

    # 10. Deterministic Race: Removal Wins
    def test_deterministic_race_removal_wins(self):
        att = self._create_attachment("race2.txt", state="ready")
        self.store.close()

        # Conn B removes the attachment first
        with CodingStore(self.db_path, timeout=10.0) as s_b:
            rem = s_b.mark_attachment_removed(self.actor, self.conversation, att)
            self.assertEqual(rem["state"], "removed")

        # Conn A attempts to create model turn referencing att -> Must fail with Conflict
        with CodingStore(self.db_path, timeout=10.0) as s_a:
            with self.assertRaises(Conflict) as cm:
                s_a.create_model_turn(
                    self.actor, self.conversation, "Prompt", "chat", "p", "m", "r-rem-win", "d-rem-win",
                    {"project_context": {"attachments": [att]}},
                )
            self.assertIn("is not ready (state='removed')", str(cm.exception))
            # Zero turns or messages committed
            turns = s_a.list_model_turns(self.actor, self.conversation)
            self.assertEqual(len(turns), 0)

        self.store = CodingStore(self.db_path)

    # 11. Deterministic Context Update Race
    def test_deterministic_context_update_race(self):
        att = self._create_attachment("race3.txt", state="ready")
        turn_id = self.store.create_model_turn(
            self.actor, self.conversation, "Prompt", "chat", "p", "m", "r-upd-race", "d-upd-race", {}
        )
        self.store.close()

        # Update wins: Conn A updates context with att
        with CodingStore(self.db_path, timeout=10.0) as s_a:
            s_a.update_model_turn_context(
                self.actor, turn_id, {"project_context": {"attachments": [att]}}
            )

        # Conn B removal fails
        with CodingStore(self.db_path, timeout=10.0) as s_b:
            with self.assertRaises(Conflict):
                s_b.mark_attachment_removed(self.actor, self.conversation, att)

        self.store = CodingStore(self.db_path)

    # 12. Historical Context Compatibility
    def test_historical_context_compatibility_and_tool_messages(self):
        # Historical context without project_context
        t1 = self.store.create_model_turn(
            self.actor, self.conversation, "Hist 1", "chat", "p", "m", "r-h1", "d-h1",
            {"files": ["a.py", "b.py"], "system": "You are assistant"}
        )
        self.assertIsInstance(t1, str)
        self.store.start_model_turn(self.actor, t1)
        self.store.complete_model_turn(self.actor, t1, reply="ok1")

        # Historical context with empty attachments list
        t2 = self.store.create_model_turn(
            self.actor, self.conversation, "Hist 2", "chat", "p", "m", "r-h2", "d-h2",
            {"project_context": {"attachments": []}}
        )
        self.assertIsInstance(t2, str)

        # Direct SQL legacy turn with corrupt context does not break is_attachment_referenced
        corrupt_turn_id = identifier()
        self.store.db.execute(
            """INSERT INTO model_turns(
                id, conversation, project, request_id, digest,
                provider, model, mode, state, context,
                response, usage, error, user_message, assistant_message, created
            ) VALUES (?, ?, ?, 'req-corrupt', 'dig-c', 'p', 'm', 'chat', 'completed', '{CORRUPT_JSON', NULL, NULL, NULL, 1, 2, ?)""",
            (corrupt_turn_id, self.conversation, self.project, self.store.clock())
        )
        # Fails closed (returns True) on corrupted context to protect any attachment
        self.assertTrue(self.store.is_attachment_referenced(self.conversation, "any-id"))


if __name__ == "__main__":
    unittest.main()
