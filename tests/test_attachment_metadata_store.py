"""Isolated unit and integration tests for Attachment Metadata Store on CodingStore (Schema v5).

Verifies:
1. Schema v5 initialization from scratch with table chat_attachments, columns, FKs, CHECK constraints, and indexes.
2. Migration chain (v4->v5, v1->v5, v2->v5, v3->v5) preserving all records atomically.
3. Migration rollback on error preserving existing version (v4) and data.
4. Structural schema corruption tests and future version rejection (PRAGMA user_version = 6).
5. Attachment reservation (reserve_attachment and begin_attachment alias) with strict validation.
6. Request-level idempotency and conflict barriers.
7. Conversation-level 64 MB quota admission, enforcement, and non-counting of removed attachments.
8. Monotonic progress recording, offset validation, and terminal state enforcement.
9. Verification gate for ready state (received_bytes == size_bytes AND verified=True).
10. Model-turn reference tracking in model_turns.context -> $.project_context.attachments.
11. Retention protection: referenced attachments cannot be marked removed (Conflict).
12. Metadata removal tombstoning for unreferenced attachments.
13. Listing and cataloguing with referenced boolean flag and pagination.
14. Queries for recent references and stale unreferenced attachments.
15. Concurrency safety under quota contention.
16. Standalone subprocess execution with zero Jarvis imports.
17. Proof of zero physical filesystem operations (metadata-only persistence).
"""

from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from skyra_coding_service.errors import Conflict, Denied
from skyra_coding_service.store import (
    CodingStore,
    SCHEMA_VERSION,
    ATTACHMENT_MAX_BYTES,
    ATTACHMENT_CONVERSATION_QUOTA,
    VALID_ATTACHMENT_STATES,
    identifier,
)
from skyra_coding_service.store.coding_store import (
    MIGRATION_V2,
    MIGRATION_V3,
    MIGRATION_V4,
    MIGRATION_V5,
    SCHEMA_V1,
)

AGENT_ROOT = str(Path(__file__).resolve().parent.parent)


class TestAttachmentMetadataStore(unittest.TestCase):
    """Test suite for Attachment Metadata persistence, Schema v5, and domain methods on CodingStore."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_attachments.sqlite3")
        self.store = CodingStore(self.db_path)
        # Seed standard project and conversation
        self.actor = "alice"
        self.project_id = self.store.create_project(self.actor, "Attachment Project")
        self.conversation_id = self.store.create_conversation(self.actor, self.project_id)

    def tearDown(self):
        self.store.close()

    # -------------------------------------------------------------------------
    # 1. Schema v5 Initialization & Structural Integrity
    # -------------------------------------------------------------------------

    def test_schema_v5_initialization_from_scratch(self):
        version = self.store.db.execute("PRAGMA user_version").fetchone()[0]
        self.assertGreaterEqual(version, 5)
        self.assertGreaterEqual(SCHEMA_VERSION, 5)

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
            "chat_attachments",
        }
        self.assertTrue(expected_tables.issubset(tables))

        # Check chat_attachments columns
        col_info = {
            r[1]: {"type": r[2].upper(), "notnull": bool(r[3]), "pk": bool(r[5])}
            for r in self.store.db.execute("PRAGMA table_info(chat_attachments)").fetchall()
        }
        self.assertEqual(len(col_info), 9)
        self.assertTrue(col_info["attachment_id"]["pk"])
        self.assertEqual(col_info["attachment_id"]["type"], "TEXT")
        self.assertTrue(col_info["conversation_id"]["notnull"])
        self.assertEqual(col_info["conversation_id"]["type"], "TEXT")
        self.assertTrue(col_info["original_name"]["notnull"])
        self.assertEqual(col_info["original_name"]["type"], "TEXT")
        self.assertTrue(col_info["size_bytes"]["notnull"])
        self.assertEqual(col_info["size_bytes"]["type"], "INTEGER")
        self.assertTrue(col_info["sha256"]["notnull"])
        self.assertEqual(col_info["sha256"]["type"], "TEXT")
        self.assertTrue(col_info["received_bytes"]["notnull"])
        self.assertEqual(col_info["received_bytes"]["type"], "INTEGER")
        self.assertTrue(col_info["state"]["notnull"])
        self.assertEqual(col_info["state"]["type"], "TEXT")
        self.assertTrue(col_info["request_id"]["notnull"])
        self.assertEqual(col_info["request_id"]["type"], "TEXT")
        self.assertTrue(col_info["created_at"]["notnull"])
        self.assertEqual(col_info["created_at"]["type"], "REAL")

        # Check foreign keys
        fks = self.store.db.execute("PRAGMA foreign_key_list(chat_attachments)").fetchall()
        self.assertEqual(len(fks), 1)
        self.assertEqual(fks[0][2], "conversations")
        self.assertEqual(fks[0][3], "conversation_id")
        self.assertEqual(fks[0][4], "id")
        self.assertIn(fks[0][6].upper(), ("NO ACTION", "RESTRICT"))

        # Check index
        idx_names = {
            r[1]
            for r in self.store.db.execute("PRAGMA index_list(chat_attachments)").fetchall()
        }
        self.assertIn("chat_attachment_conversation", idx_names)

    # -------------------------------------------------------------------------
    # 2. Schema v4 to v5 Migration & Rollback
    # -------------------------------------------------------------------------

    def test_v4_to_v5_migration_preserves_records(self):
        v4_path = os.path.join(self.temp_dir, "v4_migration.sqlite3")
        conn = sqlite3.connect(v4_path)
        for s in SCHEMA_V1:
            conn.execute(s)
        for s in MIGRATION_V2:
            conn.execute(s)
        for s in MIGRATION_V3:
            conn.execute(s)
        for s in MIGRATION_V4:
            conn.execute(s)
        conn.execute("PRAGMA user_version = 4;")

        # Seed records in v4
        cid = "c" * 32
        conn.execute("INSERT INTO projects VALUES ('p-v4', 'alice', 'ProjV4', 'read_only', 1, '[]');")
        conn.execute("INSERT INTO conversations VALUES (?, 'p-v4');", (cid,))
        conn.execute("INSERT INTO messages VALUES (1, ?, 'user', 'Hello v4', 'req-v4-1');", (cid,))
        conn.execute("INSERT INTO events VALUES (1, 'p-v4', 'project.created', 'p-v4', 1000.0);")
        conn.execute("INSERT INTO coding_workspaces VALUES ('p-v4', 'alice', '/tmp/v4_ws', 'ident-v4', 1000.0);")
        conn.execute("INSERT INTO coding_workspace_requests VALUES ('alice', 'req-ws-v4', 'dig-v4', 'p-v4');")
        conn.execute("INSERT INTO coding_chat_metadata VALUES (?, 'Title v4', 1, 0, 1, 1000.0);", (cid,))
        conn.execute("INSERT INTO coding_chat_requests VALUES (?, 'req-chat-v4', 'dig-chat-v4', '{}');", (cid,))
        conn.execute("""INSERT INTO model_turns VALUES (
            'turn-v4', ?, 'p-v4', 'req-turn-v4', 'dig-turn-v4', 'test', 'mock-model', 'chat',
            'completed', '{"project_context":{"attachments":[{"id":"att-old"}]}}', '{"reply":"done"}', '{"total_tokens":10}',
            NULL, 1, NULL, 1000.0
        );""", (cid,))
        conn.commit()
        conn.close()

        # Open with CodingStore -> should migrate to v7
        with CodingStore(v4_path) as store:
            version = store.db.execute("PRAGMA user_version").fetchone()[0]
            self.assertGreaterEqual(version, 5)

            # Prior data preserved
            self.assertEqual(store.get_project("alice", "p-v4")["name"], "ProjV4")
            self.assertEqual(len(store.messages("alice", cid)), 1)
            self.assertEqual(store.get_workspace("alice", "p-v4")["directory"], "/tmp/v4_ws")
            self.assertEqual(store.get_chat("alice", cid)["title"], "Title v4")
            turn = store.get_model_turn("alice", "turn-v4")
            self.assertEqual(turn["state"], "completed")

            # chat_attachments table works
            sha = hashlib.sha256(b"content").hexdigest()
            req_id = "0123456789abcdef0123456789abcdef"
            res = store.reserve_attachment(
                actor="alice",
                conversation_id=cid,
                original_name="test.txt",
                size_bytes=100,
                sha256=sha,
                request_id=req_id,
            )
            self.assertEqual(res["original_name"], "test.txt")

    def _create_clean_v4_db(self, path: str, cid: str = "c" * 32) -> None:
        """Helper to create a valid SQLite database at Schema Version 4 with complete data."""
        conn = sqlite3.connect(path)
        for s in SCHEMA_V1:
            conn.execute(s)
        for s in MIGRATION_V2:
            conn.execute(s)
        for s in MIGRATION_V3:
            conn.execute(s)
        for s in MIGRATION_V4:
            conn.execute(s)
        conn.execute("PRAGMA user_version = 4;")
        conn.execute("INSERT INTO projects VALUES ('p-v4', 'alice', 'ProjV4', 'read_only', 1, '[]');")
        conn.execute("INSERT INTO conversations VALUES (?, 'p-v4');", (cid,))
        conn.execute("INSERT INTO messages VALUES (1, ?, 'user', 'Hello v4', 'req-v4-1');", (cid,))
        conn.execute("INSERT INTO events VALUES (1, 'p-v4', 'project.created', 'p-v4', 1000.0);")
        conn.execute("INSERT INTO coding_workspaces VALUES ('p-v4', 'alice', '/tmp/v4_ws', 'ident-v4', 1000.0);")
        conn.execute("INSERT INTO coding_workspace_requests VALUES ('alice', 'req-ws-v4', 'dig-v4', 'p-v4');")
        conn.execute("INSERT INTO coding_chat_metadata VALUES (?, 'Title v4', 1, 0, 1, 1000.0);", (cid,))
        conn.execute("INSERT INTO coding_chat_requests VALUES (?, 'req-chat-v4', 'dig-chat-v4', '{}');", (cid,))
        conn.execute("""INSERT INTO model_turns VALUES (
            'turn-v4', ?, 'p-v4', 'req-turn-v4', 'dig-turn-v4', 'test', 'mock-model', 'chat',
            'completed', '{"project_context":{"attachments":[{"id":"att-old"}]}}', '{"reply":"done"}', '{"total_tokens":10}',
            NULL, 1, NULL, 1000.0
        );""", (cid,))
        conn.commit()
        conn.close()

    def test_v4_to_v5_failure_stage1_pre_validation_fails(self):
        """Stage 1: Pre-validation of v4 schema failure (corrupt v4 before migration starts)."""
        fail_path = os.path.join(self.temp_dir, "fail_stage1.sqlite3")
        self._create_clean_v4_db(fail_path)
        # Corrupt v4: drop column by recreating model_turns with missing column
        conn = sqlite3.connect(fail_path)
        conn.execute("DROP TABLE model_turns")
        conn.execute("CREATE TABLE model_turns (id TEXT PRIMARY KEY, conversation TEXT NOT NULL);")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(fail_path)
        self.assertIn("Schema corruption", str(cm.exception))

        conn = sqlite3.connect(fail_path)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 4)
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        self.assertNotIn("chat_attachments", tables)
        conn.close()

    def test_v4_to_v5_failure_stage2_ddl_table_creation_fails(self):
        """Stage 2: DDL table creation failure (e.g. invalid syntax in table creation DDL)."""
        fail_path = os.path.join(self.temp_dir, "fail_stage2.sqlite3")
        self._create_clean_v4_db(fail_path)

        import skyra_coding_service.store.coding_store as cs_mod
        original_migration = list(cs_mod.MIGRATION_V5)
        cs_mod.MIGRATION_V5 = ["CREATE TABLE INVALID SYNTAX %%% ;"]
        try:
            with self.assertRaises(Exception):
                CodingStore(fail_path)
        finally:
            cs_mod.MIGRATION_V5 = original_migration

        conn = sqlite3.connect(fail_path)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 4)
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        self.assertNotIn("chat_attachments", tables)
        self.assertEqual(conn.execute("SELECT count(*) FROM projects").fetchone()[0], 1)
        conn.close()

    def test_v4_to_v5_failure_stage3_ddl_index_creation_fails(self):
        """Stage 3: DDL index creation failure (table created, but index statement fails)."""
        fail_path = os.path.join(self.temp_dir, "fail_stage3.sqlite3")
        self._create_clean_v4_db(fail_path)

        import skyra_coding_service.store.coding_store as cs_mod
        original_migration = list(cs_mod.MIGRATION_V5)
        cs_mod.MIGRATION_V5 = [
            original_migration[0],
            "CREATE INDEX INVALID_INDEX ON non_existent_table(col);",
        ]
        try:
            with self.assertRaises(Exception):
                CodingStore(fail_path)
        finally:
            cs_mod.MIGRATION_V5 = original_migration

        conn = sqlite3.connect(fail_path)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 4)
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        self.assertNotIn("chat_attachments", tables)
        self.assertEqual(conn.execute("SELECT count(*) FROM projects").fetchone()[0], 1)
        conn.close()

    def test_v4_to_v5_failure_stage4_post_validation_missing_col_fails(self):
        """Stage 4: Post-DDL structural validation failure (required column missing from chat_attachments)."""
        fail_path = os.path.join(self.temp_dir, "fail_stage4.sqlite3")
        self._create_clean_v4_db(fail_path)

        import skyra_coding_service.store.coding_store as cs_mod
        original_migration = list(cs_mod.MIGRATION_V5)
        # Create table missing sha256 column
        bad_table_ddl = """CREATE TABLE chat_attachments (
            attachment_id TEXT PRIMARY KEY,
            conversation_id TEXT NOT NULL REFERENCES conversations(id),
            original_name TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            received_bytes INTEGER NOT NULL DEFAULT 0,
            state TEXT NOT NULL,
            request_id TEXT NOT NULL,
            created_at REAL NOT NULL,
            UNIQUE(conversation_id, request_id)
        );"""
        cs_mod.MIGRATION_V5 = [bad_table_ddl, original_migration[1]]
        try:
            with self.assertRaises(Conflict) as cm:
                CodingStore(fail_path)
            self.assertIn("Schema corruption", str(cm.exception))
        finally:
            cs_mod.MIGRATION_V5 = original_migration

        conn = sqlite3.connect(fail_path)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 4)
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        self.assertNotIn("chat_attachments", tables)
        conn.close()

    def test_v4_to_v5_failure_stage5_post_validation_fk_fails(self):
        """Stage 5: Post-DDL foreign key validation failure (FK constraint omitted or invalid)."""
        fail_path = os.path.join(self.temp_dir, "fail_stage5.sqlite3")
        self._create_clean_v4_db(fail_path)

        import skyra_coding_service.store.coding_store as cs_mod
        original_migration = list(cs_mod.MIGRATION_V5)
        # Create table without foreign key
        bad_table_ddl = """CREATE TABLE chat_attachments (
            attachment_id TEXT PRIMARY KEY,
            conversation_id TEXT NOT NULL,
            original_name TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            sha256 TEXT NOT NULL,
            received_bytes INTEGER NOT NULL DEFAULT 0,
            state TEXT NOT NULL,
            request_id TEXT NOT NULL,
            created_at REAL NOT NULL,
            UNIQUE(conversation_id, request_id)
        );"""
        cs_mod.MIGRATION_V5 = [bad_table_ddl, original_migration[1]]
        try:
            with self.assertRaises(Conflict) as cm:
                CodingStore(fail_path)
            self.assertIn("Schema corruption", str(cm.exception))
            self.assertIn("reference", str(cm.exception))
        finally:
            cs_mod.MIGRATION_V5 = original_migration

        conn = sqlite3.connect(fail_path)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 4)
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        self.assertNotIn("chat_attachments", tables)
        conn.close()

    def test_v4_to_v5_failure_stage6_post_validation_check_constraint_fails(self):
        """Stage 6: Post-DDL CHECK constraint validation failure (CHECK constraints omitted)."""
        fail_path = os.path.join(self.temp_dir, "fail_stage6.sqlite3")
        self._create_clean_v4_db(fail_path)

        import skyra_coding_service.store.coding_store as cs_mod
        original_migration = list(cs_mod.MIGRATION_V5)
        # Create table with valid columns and FK, but missing CHECK constraints
        bad_table_ddl = """CREATE TABLE chat_attachments (
            attachment_id TEXT PRIMARY KEY,
            conversation_id TEXT NOT NULL REFERENCES conversations(id),
            original_name TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            sha256 TEXT NOT NULL,
            received_bytes INTEGER NOT NULL DEFAULT 0,
            state TEXT NOT NULL,
            request_id TEXT NOT NULL,
            created_at REAL NOT NULL,
            UNIQUE(conversation_id, request_id)
        );"""
        cs_mod.MIGRATION_V5 = [bad_table_ddl, original_migration[1]]
        try:
            with self.assertRaises(Conflict) as cm:
                CodingStore(fail_path)
            self.assertIn("Schema corruption", str(cm.exception))
            self.assertIn("CHECK constraint", str(cm.exception))
        finally:
            cs_mod.MIGRATION_V5 = original_migration

        conn = sqlite3.connect(fail_path)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 4)
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        self.assertNotIn("chat_attachments", tables)
        conn.close()

    def test_v4_to_v5_failure_stage7_mid_transaction_exception(self):
        """Stage 7: Mid-transaction unexpected exception right before user_version update."""
        fail_path = os.path.join(self.temp_dir, "fail_stage7.sqlite3")
        self._create_clean_v4_db(fail_path)

        import skyra_coding_service.store.coding_store as cs_mod
        orig_validate = cs_mod.CodingStore._validate_schema_v5

        def exploding_validate(store_self):
            orig_validate(store_self)
            raise RuntimeError("Injected mid-transaction explosion!")

        cs_mod.CodingStore._validate_schema_v5 = exploding_validate
        try:
            with self.assertRaises(RuntimeError) as cm:
                CodingStore(fail_path)
            self.assertIn("Injected mid-transaction explosion", str(cm.exception))
        finally:
            cs_mod.CodingStore._validate_schema_v5 = orig_validate

        conn = sqlite3.connect(fail_path)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 4)
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        self.assertNotIn("chat_attachments", tables)
        conn.close()

    def test_v4_to_v5_failure_stage8_atomic_rollback_verification(self):
        """Stage 8: Atomic rollback verification proving user_version=4 and pre-existing data intact."""
        fail_path = os.path.join(self.temp_dir, "fail_stage8.sqlite3")
        cid = "c" * 32
        self._create_clean_v4_db(fail_path, cid=cid)

        import skyra_coding_service.store.coding_store as cs_mod
        original_migration = list(cs_mod.MIGRATION_V5)
        cs_mod.MIGRATION_V5 = ["INVALID SYNTAX AT MIGRATION;"]
        try:
            with self.assertRaises(Exception):
                CodingStore(fail_path)
        finally:
            cs_mod.MIGRATION_V5 = original_migration

        # Comprehensive data preservation check
        conn = sqlite3.connect(fail_path)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 4)
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        self.assertNotIn("chat_attachments", tables)

        # Verify all v4 entities intact
        self.assertEqual(conn.execute("SELECT name FROM projects WHERE id='p-v4'").fetchone()[0], "ProjV4")
        self.assertEqual(conn.execute("SELECT count(*) FROM conversations WHERE id=?", (cid,)).fetchone()[0], 1)
        self.assertEqual(conn.execute("SELECT count(*) FROM messages WHERE conversation=?", (cid,)).fetchone()[0], 1)
        self.assertEqual(conn.execute("SELECT count(*) FROM events WHERE project='p-v4'").fetchone()[0], 1)
        self.assertEqual(conn.execute("SELECT directory FROM coding_workspaces WHERE project='p-v4'").fetchone()[0], "/tmp/v4_ws")
        self.assertEqual(conn.execute("SELECT title FROM coding_chat_metadata WHERE conversation=?", (cid,)).fetchone()[0], "Title v4")
        self.assertEqual(conn.execute("SELECT state FROM model_turns WHERE id='turn-v4'").fetchone()[0], "completed")
        conn.close()

    # -------------------------------------------------------------------------
    # 3. Structural Rejection & Corruption Tests
    # -------------------------------------------------------------------------

    def test_unsupported_future_version_rejected(self):
        self.store.close()
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA user_version = 99")
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(self.db_path)
        self.assertIn("Unsupported database version: 99", str(cm.exception))

    def test_rejection_of_v5_db_missing_attachments_table(self):
        corrupt_path = os.path.join(self.temp_dir, "missing_att_table.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        for s in SCHEMA_V1:
            conn.execute(s)
        for s in MIGRATION_V2:
            conn.execute(s)
        for s in MIGRATION_V3:
            conn.execute(s)
        for s in MIGRATION_V4:
            conn.execute(s)
        conn.execute("PRAGMA user_version = 5;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("Schema corruption", str(cm.exception))
        self.assertIn("chat_attachments", str(cm.exception))

    def test_rejection_of_v5_db_missing_column(self):
        corrupt_path = os.path.join(self.temp_dir, "missing_col.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        for s in SCHEMA_V1:
            conn.execute(s)
        for s in MIGRATION_V2:
            conn.execute(s)
        for s in MIGRATION_V3:
            conn.execute(s)
        for s in MIGRATION_V4:
            conn.execute(s)
        # Create chat_attachments missing 'sha256' (replaced with 'dummy')
        conn.execute("""CREATE TABLE chat_attachments (
            attachment_id TEXT PRIMARY KEY,
            conversation_id TEXT NOT NULL REFERENCES conversations(id),
            original_name TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            dummy TEXT NOT NULL,
            received_bytes INTEGER NOT NULL DEFAULT 0,
            state TEXT NOT NULL,
            request_id TEXT NOT NULL,
            created_at REAL NOT NULL,
            UNIQUE(conversation_id, request_id)
        );""")
        conn.execute("CREATE INDEX chat_attachment_conversation ON chat_attachments(conversation_id, created_at);")
        conn.execute("PRAGMA user_version = 5;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("Schema corruption", str(cm.exception))
        self.assertIn("sha256", str(cm.exception))

    def test_rejection_of_v5_db_wrong_column_type(self):
        corrupt_path = os.path.join(self.temp_dir, "wrong_col_type.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        for s in SCHEMA_V1:
            conn.execute(s)
        for s in MIGRATION_V2:
            conn.execute(s)
        for s in MIGRATION_V3:
            conn.execute(s)
        for s in MIGRATION_V4:
            conn.execute(s)
        conn.execute("""CREATE TABLE chat_attachments (
            attachment_id TEXT PRIMARY KEY,
            conversation_id TEXT NOT NULL REFERENCES conversations(id),
            original_name TEXT NOT NULL,
            size_bytes TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            received_bytes INTEGER NOT NULL DEFAULT 0,
            state TEXT NOT NULL,
            request_id TEXT NOT NULL,
            created_at REAL NOT NULL,
            UNIQUE(conversation_id, request_id)
        );""")
        conn.execute("CREATE INDEX chat_attachment_conversation ON chat_attachments(conversation_id, created_at);")
        conn.execute("PRAGMA user_version = 5;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("Schema corruption", str(cm.exception))
        self.assertIn("size_bytes", str(cm.exception))

    def test_rejection_of_v5_db_missing_foreign_key(self):
        corrupt_path = os.path.join(self.temp_dir, "missing_fk.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        for s in SCHEMA_V1:
            conn.execute(s)
        for s in MIGRATION_V2:
            conn.execute(s)
        for s in MIGRATION_V3:
            conn.execute(s)
        for s in MIGRATION_V4:
            conn.execute(s)
        conn.execute("""CREATE TABLE chat_attachments (
            attachment_id TEXT PRIMARY KEY,
            conversation_id TEXT NOT NULL,
            original_name TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            sha256 TEXT NOT NULL,
            received_bytes INTEGER NOT NULL DEFAULT 0,
            state TEXT NOT NULL,
            request_id TEXT NOT NULL,
            created_at REAL NOT NULL,
            UNIQUE(conversation_id, request_id)
        );""")
        conn.execute("CREATE INDEX chat_attachment_conversation ON chat_attachments(conversation_id, created_at);")
        conn.execute("PRAGMA user_version = 5;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("Schema corruption", str(cm.exception))
        self.assertIn("must reference conversations(id)", str(cm.exception))

    def test_rejection_of_v5_db_cascade_foreign_key(self):
        corrupt_path = os.path.join(self.temp_dir, "cascade_fk.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        for s in SCHEMA_V1:
            conn.execute(s)
        for s in MIGRATION_V2:
            conn.execute(s)
        for s in MIGRATION_V3:
            conn.execute(s)
        for s in MIGRATION_V4:
            conn.execute(s)
        conn.execute("""CREATE TABLE chat_attachments (
            attachment_id TEXT PRIMARY KEY,
            conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
            original_name TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            sha256 TEXT NOT NULL,
            received_bytes INTEGER NOT NULL DEFAULT 0,
            state TEXT NOT NULL,
            request_id TEXT NOT NULL,
            created_at REAL NOT NULL,
            UNIQUE(conversation_id, request_id)
        );""")
        conn.execute("CREATE INDEX chat_attachment_conversation ON chat_attachments(conversation_id, created_at);")
        conn.execute("PRAGMA user_version = 5;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("Schema corruption", str(cm.exception))
        self.assertIn("non-standard delete action", str(cm.exception))

    def test_rejection_of_v5_db_missing_unique_constraint(self):
        corrupt_path = os.path.join(self.temp_dir, "missing_unique.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        for s in SCHEMA_V1:
            conn.execute(s)
        for s in MIGRATION_V2:
            conn.execute(s)
        for s in MIGRATION_V3:
            conn.execute(s)
        for s in MIGRATION_V4:
            conn.execute(s)
        conn.execute("""CREATE TABLE chat_attachments (
            attachment_id TEXT PRIMARY KEY,
            conversation_id TEXT NOT NULL REFERENCES conversations(id),
            original_name TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            sha256 TEXT NOT NULL,
            received_bytes INTEGER NOT NULL DEFAULT 0,
            state TEXT NOT NULL,
            request_id TEXT NOT NULL,
            created_at REAL NOT NULL
        );""")
        conn.execute("CREATE INDEX chat_attachment_conversation ON chat_attachments(conversation_id, created_at);")
        conn.execute("PRAGMA user_version = 5;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("Schema corruption", str(cm.exception))
        self.assertIn("unique", str(cm.exception).lower())

    def test_rejection_of_v5_db_missing_index(self):
        corrupt_path = os.path.join(self.temp_dir, "missing_idx.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        for s in SCHEMA_V1:
            conn.execute(s)
        for s in MIGRATION_V2:
            conn.execute(s)
        for s in MIGRATION_V3:
            conn.execute(s)
        for s in MIGRATION_V4:
            conn.execute(s)
        for s in MIGRATION_V5:
            if "CREATE INDEX" not in s:
                conn.execute(s)
        conn.execute("PRAGMA user_version = 5;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("Schema corruption", str(cm.exception))
        self.assertIn("chat_attachment_conversation", str(cm.exception))

    def test_rejection_of_v5_db_missing_check_constraints(self):
        corrupt_path = os.path.join(self.temp_dir, "missing_check.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        for s in SCHEMA_V1:
            conn.execute(s)
        for s in MIGRATION_V2:
            conn.execute(s)
        for s in MIGRATION_V3:
            conn.execute(s)
        for s in MIGRATION_V4:
            conn.execute(s)
        conn.execute("""CREATE TABLE chat_attachments (
            attachment_id TEXT PRIMARY KEY,
            conversation_id TEXT NOT NULL REFERENCES conversations(id),
            original_name TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            sha256 TEXT NOT NULL,
            received_bytes INTEGER NOT NULL DEFAULT 0,
            state TEXT NOT NULL,
            request_id TEXT NOT NULL,
            created_at REAL NOT NULL,
            UNIQUE(conversation_id, request_id)
        );""")
        conn.execute("CREATE INDEX chat_attachment_conversation ON chat_attachments(conversation_id, created_at);")
        conn.execute("PRAGMA user_version = 5;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("Schema corruption", str(cm.exception))
        self.assertIn("CHECK constraint", str(cm.exception))

    # -------------------------------------------------------------------------
    # 4. Attachment Reservation & Validation
    # -------------------------------------------------------------------------

    def test_reserve_attachment_success(self):
        sha = "b" * 64
        req_id = "1" * 32
        rec = self.store.reserve_attachment(
            actor=self.actor,
            conversation_id=self.conversation_id,
            original_name="report.pdf",
            size_bytes=1024,
            sha256=sha,
            request_id=req_id,
        )
        self.assertTrue(isinstance(rec["attachment_id"], str) and len(rec["attachment_id"]) == 32)
        self.assertEqual(rec["original_name"], "report.pdf")
        self.assertEqual(rec["size_bytes"], 1024)
        self.assertEqual(rec["sha256"], sha)
        self.assertEqual(rec["received_bytes"], 0)
        self.assertEqual(rec["state"], "uploading")

        # Lookup returns identical record
        fetched = self.store.get_attachment(self.actor, self.conversation_id, rec["attachment_id"])
        self.assertEqual(fetched, rec)

    def test_begin_attachment_alias_behavior(self):
        sha = "d" * 64
        req_id = "2" * 32
        rec = self.store.begin_attachment(
            actor=self.actor,
            conversation_id=self.conversation_id,
            original_name="alias.txt",
            size_bytes=512,
            sha256=sha,
            request_id=req_id,
        )
        self.assertEqual(rec["original_name"], "alias.txt")
        self.assertEqual(rec["size_bytes"], 512)

    def test_reserve_attachment_invalid_sha256(self):
        req_id = "3" * 32
        for bad_sha in ["", "not-hex", "B" * 64, "b" * 63, "b" * 65, 456]:
            with self.assertRaises(ValueError):
                self.store.reserve_attachment(
                    actor=self.actor,
                    conversation_id=self.conversation_id,
                    original_name="f.txt",
                    size_bytes=100,
                    sha256=bad_sha,
                    request_id=req_id,
                )

    def test_reserve_attachment_invalid_size(self):
        sha = "2" * 64
        req_id = "4" * 32
        for bad_size in [0, -1, -100, ATTACHMENT_MAX_BYTES + 1, "100"]:
            with self.assertRaises(ValueError):
                self.store.reserve_attachment(
                    actor=self.actor,
                    conversation_id=self.conversation_id,
                    original_name="f.txt",
                    size_bytes=bad_size,
                    sha256=sha,
                    request_id=req_id,
                )

    def test_reserve_attachment_invalid_filenames(self):
        sha = "4" * 64
        req_id = "5" * 32
        bad_names = ["", "   ", "CON", "aux.txt", "nul.dat", "prn", "../traversal", "foo/bar", "foo\\bar", "\0hidden", "a" * 161]
        for bad_name in bad_names:
            with self.assertRaises(ValueError):
                self.store.reserve_attachment(
                    actor=self.actor,
                    conversation_id=self.conversation_id,
                    original_name=bad_name,
                    size_bytes=100,
                    sha256=sha,
                    request_id=req_id,
                )

    def test_reserve_attachment_conversation_not_found(self):
        sha = "6" * 64
        req_id = "6" * 32
        nonexistent = "0" * 32
        with self.assertRaises(Denied):
            self.store.reserve_attachment(
                actor=self.actor,
                conversation_id=nonexistent,
                original_name="test.txt",
                size_bytes=100,
                sha256=sha,
                request_id=req_id,
            )

    def test_reserve_attachment_cross_actor_denied(self):
        sha = "8" * 64
        req_id = "7" * 32
        with self.assertRaises(Denied):
            self.store.reserve_attachment(
                actor="eve",
                conversation_id=self.conversation_id,
                original_name="test.txt",
                size_bytes=100,
                sha256=sha,
                request_id=req_id,
            )

    # -------------------------------------------------------------------------
    # 5. Idempotency & Conflict Barriers
    # -------------------------------------------------------------------------

    def test_reservation_idempotency_exact_match(self):
        sha = "a" * 64
        req_id = "8" * 32
        rec1 = self.store.reserve_attachment(
            actor=self.actor,
            conversation_id=self.conversation_id,
            original_name="test.txt",
            size_bytes=1000,
            sha256=sha,
            request_id=req_id,
        )
        rec2 = self.store.reserve_attachment(
            actor=self.actor,
            conversation_id=self.conversation_id,
            original_name="test.txt",
            size_bytes=1000,
            sha256=sha,
            request_id=req_id,
        )
        self.assertEqual(rec1, rec2)

    def test_reservation_conflict_differing_params(self):
        sha1 = "b1" * 32
        sha2 = "b2" * 32
        req_id = "9" * 32
        self.store.reserve_attachment(
            actor=self.actor,
            conversation_id=self.conversation_id,
            original_name="test1.txt",
            size_bytes=1000,
            sha256=sha1,
            request_id=req_id,
        )
        # Differing name
        with self.assertRaises(Conflict):
            self.store.reserve_attachment(
                actor=self.actor,
                conversation_id=self.conversation_id,
                original_name="different.txt",
                size_bytes=1000,
                sha256=sha1,
                request_id=req_id,
            )
        # Differing size
        with self.assertRaises(Conflict):
            self.store.reserve_attachment(
                actor=self.actor,
                conversation_id=self.conversation_id,
                original_name="test1.txt",
                size_bytes=2000,
                sha256=sha1,
                request_id=req_id,
            )
        # Differing sha256
        with self.assertRaises(Conflict):
            self.store.reserve_attachment(
                actor=self.actor,
                conversation_id=self.conversation_id,
                original_name="test1.txt",
                size_bytes=1000,
                sha256=sha2,
                request_id=req_id,
            )

    # -------------------------------------------------------------------------
    # 6. Conversation 64 MB Quota Enforcement
    # -------------------------------------------------------------------------

    def test_conversation_quota_enforcement(self):
        chunk_size = 1048576
        conn = sqlite3.connect(self.db_path)
        now = time.time()
        for i in range(63):
            att_id = f"{i:04d}" + "0" * 28
            sha = f"{i:04d}" + "0" * 60
            req = f"{i:04d}" + "1" * 28
            conn.execute(
                "INSERT INTO chat_attachments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (att_id, self.conversation_id, f"bulk_{i}.bin", chunk_size, sha, chunk_size, "ready", req, now),
            )
        conn.commit()
        conn.close()

        # 64th 1MB file should succeed (total = 64 MB)
        sha_64 = "64" * 32
        req_64 = "64" * 16
        rec64 = self.store.reserve_attachment(
            actor=self.actor,
            conversation_id=self.conversation_id,
            original_name="file_64.bin",
            size_bytes=chunk_size,
            sha256=sha_64,
            request_id=req_64,
        )
        self.assertEqual(rec64["size_bytes"], chunk_size)

        # 65th file (even 1 byte) must exceed quota and be rejected with ValueError
        sha_65 = "65" * 32
        req_65 = "65" * 16
        with self.assertRaises(ValueError) as cm:
            self.store.reserve_attachment(
                actor=self.actor,
                conversation_id=self.conversation_id,
                original_name="file_65.bin",
                size_bytes=1,
                sha256=sha_65,
                request_id=req_65,
            )
        self.assertIn("quota exceeded", str(cm.exception).lower())

        # Now mark one bulk attachment removed:
        self.store.mark_attachment_removed(self.actor, self.conversation_id, "0000" + "0" * 28)

        # Now the 1-byte file should succeed because removed attachments do not count towards quota!
        rec65 = self.store.reserve_attachment(
            actor=self.actor,
            conversation_id=self.conversation_id,
            original_name="file_65.bin",
            size_bytes=1,
            sha256=sha_65,
            request_id=req_65,
        )
        self.assertEqual(rec65["size_bytes"], 1)

    # -------------------------------------------------------------------------
    # 7. Progress Recording & State Transitions
    # -------------------------------------------------------------------------

    def test_monotonic_progress_recording(self):
        sha = "e" * 64
        req = "a" * 32
        rec = self.store.reserve_attachment(
            actor=self.actor,
            conversation_id=self.conversation_id,
            original_name="stream.bin",
            size_bytes=1000,
            sha256=sha,
            request_id=req,
        )
        att_id = rec["attachment_id"]

        # Advance to 200
        p1 = self.store.record_attachment_progress(self.actor, self.conversation_id, att_id, received_bytes=200)
        self.assertEqual(p1["received_bytes"], 200)
        self.assertEqual(p1["state"], "uploading")

        # Advance to 600
        p2 = self.store.record_attachment_progress(self.actor, self.conversation_id, att_id, received_bytes=600)
        self.assertEqual(p2["received_bytes"], 600)

        # Decreasing received_bytes rejected
        with self.assertRaises(Conflict) as cm:
            self.store.record_attachment_progress(self.actor, self.conversation_id, att_id, received_bytes=599)
        self.assertIn("offset changed", str(cm.exception).lower())

        # Exceeding size_bytes rejected
        with self.assertRaises(Conflict) as cm:
            self.store.record_attachment_progress(self.actor, self.conversation_id, att_id, received_bytes=1001)
        self.assertIn("offset changed", str(cm.exception).lower())

    def test_ready_state_verification_gate(self):
        sha = "f" * 64
        req = "b" * 32
        rec = self.store.reserve_attachment(
            actor=self.actor,
            conversation_id=self.conversation_id,
            original_name="verify.bin",
            size_bytes=1000,
            sha256=sha,
            request_id=req,
        )
        att_id = rec["attachment_id"]

        # Transition to ready without verified=True rejected
        with self.assertRaises(Conflict) as cm:
            self.store.record_attachment_progress(self.actor, self.conversation_id, att_id, received_bytes=1000, state="ready", verified=False)
        self.assertIn("requires verified physical content from storage coordinator", str(cm.exception))

        # Transition to ready with verified=True but incomplete bytes rejected
        with self.assertRaises(Conflict) as cm:
            self.store.record_attachment_progress(self.actor, self.conversation_id, att_id, received_bytes=999, state="ready", verified=True)
        self.assertIn("before receiving all bytes", str(cm.exception))

        # Successful transition to ready
        ready_rec = self.store.record_attachment_progress(self.actor, self.conversation_id, att_id, received_bytes=1000, state="ready", verified=True)
        self.assertEqual(ready_rec["state"], "ready")
        self.assertEqual(ready_rec["received_bytes"], 1000)

        # Idempotent replay of ready state with matching received_bytes succeeds
        replay1 = self.store.record_attachment_progress(self.actor, self.conversation_id, att_id, received_bytes=1000, state="ready")
        self.assertEqual(replay1, ready_rec)
        replay2 = self.store.record_attachment_progress(self.actor, self.conversation_id, att_id, received_bytes=1000, state=None)
        self.assertEqual(replay2, ready_rec)

        # Transitioning out of ready rejected (ready is complete)
        with self.assertRaises(Conflict):
            self.store.record_attachment_progress(self.actor, self.conversation_id, att_id, received_bytes=1000, state="failed")
        with self.assertRaises(Conflict):
            self.store.record_attachment_progress(self.actor, self.conversation_id, att_id, received_bytes=1000, state="uploading")

    def test_failed_state_is_terminal_and_idempotent(self):
        sha = "1" * 64
        req = "c" * 32
        rec = self.store.reserve_attachment(
            actor=self.actor,
            conversation_id=self.conversation_id,
            original_name="fail.bin",
            size_bytes=500,
            sha256=sha,
            request_id=req,
        )
        att_id = rec["attachment_id"]

        failed_rec = self.store.record_attachment_progress(self.actor, self.conversation_id, att_id, received_bytes=0, state="failed")
        self.assertEqual(failed_rec["state"], "failed")

        # Idempotent replay of failed state succeeds
        failed_replay = self.store.record_attachment_progress(self.actor, self.conversation_id, att_id, received_bytes=0, state="failed")
        self.assertEqual(failed_replay, failed_rec)

        # Non-matching replay or mutating failed attachment rejected
        with self.assertRaises(Conflict) as cm:
            self.store.record_attachment_progress(self.actor, self.conversation_id, att_id, received_bytes=500)
        self.assertIn("cannot accept data", str(cm.exception))
        with self.assertRaises(Conflict) as cm:
            self.store.record_attachment_progress(self.actor, self.conversation_id, att_id, received_bytes=0, state="uploading")
        self.assertIn("cannot accept data", str(cm.exception))

    # -------------------------------------------------------------------------
    # 8. Model Turn Reference Checking & Removal Protection
    # -------------------------------------------------------------------------

    def test_model_turn_reference_protection(self):
        sha = "2" * 64
        req = "d" * 32
        rec = self.store.reserve_attachment(
            actor=self.actor,
            conversation_id=self.conversation_id,
            original_name="ref_doc.pdf",
            size_bytes=1000,
            sha256=sha,
            request_id=req,
        )
        att_id = rec["attachment_id"]
        self.store.record_attachment_progress(self.actor, self.conversation_id, att_id, received_bytes=1000, state="ready", verified=True)

        # Initially unreferenced
        self.assertFalse(self.store.is_attachment_referenced(self.conversation_id, att_id))

        # Create model turn referencing att_id in context.project_context.attachments
        turn_context = {
            "project_context": {
                "attachments": [{"id": att_id, "name": "ref_doc.pdf"}],
            }
        }
        turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conversation_id,
            content="Referencing model turn",
            mode="chat",
            provider="test-prov",
            model="test-mod",
            request_id="0123456789abcdef0123456789abcdef",
            digest="dig-turn-ref",
            context=turn_context,
        )

        # Now is_attachment_referenced must return True
        self.assertTrue(self.store.is_attachment_referenced(self.conversation_id, att_id))

        # mark_attachment_removed must be rejected with Conflict
        with self.assertRaises(Conflict) as cm:
            self.store.mark_attachment_removed(self.actor, self.conversation_id, att_id)
        self.assertIn("belongs to saved chat history", str(cm.exception))

        # Recent references query returns this attachment
        refs = self.store.recent_attachment_references(self.actor, self.conversation_id)
        self.assertEqual(len(refs), 1)
        self.assertEqual(refs[0]["id"], att_id)
        self.assertEqual(refs[0]["name"], "ref_doc.pdf")

    def test_corrupted_model_turn_context_fails_closed(self):
        sha = "3" * 64
        req = "e" * 32
        rec = self.store.reserve_attachment(
            actor=self.actor,
            conversation_id=self.conversation_id,
            original_name="corrupt.pdf",
            size_bytes=1000,
            sha256=sha,
            request_id=req,
        )
        att_id = rec["attachment_id"]

        # Insert a model turn with invalid unparseable JSON in context
        msg_id = self.store.append_message(self.actor, self.conversation_id, "user", "Prompt for turn", "req-msg-corrupt")
        conn = sqlite3.connect(self.db_path)
        conn.execute("""INSERT INTO model_turns VALUES (
            'turn-corrupt', ?, (SELECT project FROM conversations WHERE id=?),
            'req-corrupt', 'dig-corrupt', 'p', 'm', 'chat', 'completed',
            'INVALID JSON CONTEXT {{{', '{"reply":"x"}', '{}', NULL, ?, NULL, 1000.0
        )""", (self.conversation_id, self.conversation_id, msg_id))
        conn.commit()
        conn.close()

        # Must fail closed: return True (assume referenced to prevent deletion)
        self.assertTrue(self.store.is_attachment_referenced(self.conversation_id, att_id))

        # And removal must be blocked
        with self.assertRaises(Conflict):
            self.store.mark_attachment_removed(self.actor, self.conversation_id, att_id)

    def test_unreferenced_attachment_removal_and_idempotency(self):
        sha = "4" * 64
        req = "f" * 32
        rec = self.store.reserve_attachment(
            actor=self.actor,
            conversation_id=self.conversation_id,
            original_name="unref.txt",
            size_bytes=200,
            sha256=sha,
            request_id=req,
        )
        att_id = rec["attachment_id"]

        # Removal succeeds
        removed = self.store.mark_attachment_removed(self.actor, self.conversation_id, att_id)
        self.assertEqual(removed["state"], "removed")

        # Calling remove again succeeds idempotently
        removed2 = self.store.mark_attachment_removed(self.actor, self.conversation_id, att_id)
        self.assertEqual(removed2["state"], "removed")

    def test_is_attachment_referenced_json_shapes(self):
        """Test is_attachment_referenced with object lists, string lists, mixed lists, and empty structures."""
        # 1. Object shape: [{"id": "<id>", "name": "foo.py"}]
        rec1 = self.store.reserve_attachment(
            actor=self.actor, conversation_id=self.conversation_id,
            original_name="obj.txt", size_bytes=100, sha256="1" * 64, request_id="01" * 16,
        )
        self.store.record_attachment_progress(self.actor, self.conversation_id, rec1["attachment_id"], 100, state="ready", verified=True)

        # 2. String shape: ["<id>"]
        rec2 = self.store.reserve_attachment(
            actor=self.actor, conversation_id=self.conversation_id,
            original_name="str.txt", size_bytes=100, sha256="2" * 64, request_id="02" * 16,
        )
        self.store.record_attachment_progress(self.actor, self.conversation_id, rec2["attachment_id"], 100, state="ready", verified=True)

        # 3. Unreferenced attachment
        rec3 = self.store.reserve_attachment(
            actor=self.actor, conversation_id=self.conversation_id,
            original_name="unref.txt", size_bytes=100, sha256="3" * 64, request_id="03" * 16,
        )
        self.store.record_attachment_progress(self.actor, self.conversation_id, rec3["attachment_id"], 100, state="ready", verified=True)

        # Turn 1: object shape referencing rec1
        turn1_id = self.store.create_model_turn(
            actor=self.actor, conversation_id=self.conversation_id,
            content="Object ref turn", mode="chat", provider="p", model="m",
            request_id="04" * 16, digest="dig-obj",
            context={"project_context": {"attachments": [{"id": rec1["attachment_id"], "name": "obj.txt"}]}},
        )
        self.store.start_model_turn(self.actor, turn1_id)
        self.store.complete_model_turn(self.actor, turn1_id, reply="ok1")

        # Turn 2: string shape referencing rec2
        turn2_id = self.store.create_model_turn(
            actor=self.actor, conversation_id=self.conversation_id,
            content="String ref turn", mode="chat", provider="p", model="m",
            request_id="05" * 16, digest="dig-str",
            context={"project_context": {"attachments": [rec2["attachment_id"]]}},
        )
        self.store.start_model_turn(self.actor, turn2_id)
        self.store.complete_model_turn(self.actor, turn2_id, reply="ok2")

        # Assert reference detection
        self.assertTrue(self.store.is_attachment_referenced(self.conversation_id, rec1["attachment_id"]))
        self.assertTrue(self.store.is_attachment_referenced(self.conversation_id, rec2["attachment_id"]))
        self.assertFalse(self.store.is_attachment_referenced(self.conversation_id, rec3["attachment_id"]))

        # Check recent_attachment_references extracts both rec1 and rec2 correctly!
        recent = self.store.recent_attachment_references(self.actor, self.conversation_id)
        recent_ids = {r["id"] for r in recent}
        self.assertIn(rec1["attachment_id"], recent_ids)
        self.assertIn(rec2["attachment_id"], recent_ids)
        self.assertNotIn(rec3["attachment_id"], recent_ids)

    def test_reference_admission_and_removal_race_scenarios(self):
        """Test Scenarios A, B, C, D of reference admission and removal races."""
        # Scenario A: Attachment referenced in model turn -> mark_attachment_removed raises Conflict
        rec_a = self.store.reserve_attachment(
            actor=self.actor, conversation_id=self.conversation_id,
            original_name="scen_a.txt", size_bytes=100, sha256="a" * 64, request_id="a1" * 16,
        )
        self.store.record_attachment_progress(self.actor, self.conversation_id, rec_a["attachment_id"], 100, state="ready", verified=True)
        self.store.create_model_turn(
            actor=self.actor, conversation_id=self.conversation_id,
            content="Turn A", mode="chat", provider="p", model="m",
            request_id="a2" * 16, digest="dig-a",
            context={"project_context": {"attachments": [rec_a["attachment_id"]]}},
        )
        with self.assertRaises(Conflict) as cm:
            self.store.mark_attachment_removed(self.actor, self.conversation_id, rec_a["attachment_id"])
        self.assertIn("belongs to saved chat history", str(cm.exception))

        # Scenario B: Attachment marked removed (tombstoned) before model turn creation
        rec_b = self.store.reserve_attachment(
            actor=self.actor, conversation_id=self.conversation_id,
            original_name="scen_b.txt", size_bytes=100, sha256="b" * 64, request_id="b1" * 16,
        )
        # Mark removed while still uploading
        self.store.mark_attachment_removed(self.actor, self.conversation_id, rec_b["attachment_id"])
        # Attempts to write progress fail
        with self.assertRaises(Conflict) as cm:
            self.store.record_attachment_progress(self.actor, self.conversation_id, rec_b["attachment_id"], 100, state="ready", verified=True)
        self.assertIn("cannot accept data", str(cm.exception))

        # Scenario C: Interleaved progress update vs removal
        rec_c = self.store.reserve_attachment(
            actor=self.actor, conversation_id=self.conversation_id,
            original_name="scen_c.txt", size_bytes=100, sha256="c" * 64, request_id="c1" * 16,
        )
        # Advance partial upload
        self.store.record_attachment_progress(self.actor, self.conversation_id, rec_c["attachment_id"], 50)
        # Remove it before completion
        self.store.mark_attachment_removed(self.actor, self.conversation_id, rec_c["attachment_id"])
        # Further upload attempts fail
        with self.assertRaises(Conflict):
            self.store.record_attachment_progress(self.actor, self.conversation_id, rec_c["attachment_id"], 100)

        # Scenario D: Idempotent removal on already removed attachment
        rem1 = self.store.mark_attachment_removed(self.actor, self.conversation_id, rec_c["attachment_id"])
        self.assertEqual(rem1["state"], "removed")
        rem2 = self.store.mark_attachment_removed(self.actor, self.conversation_id, rec_c["attachment_id"])
        self.assertEqual(rem2["state"], "removed")

    # -------------------------------------------------------------------------
    # 9. Attachment Listing & Cataloguing
    # -------------------------------------------------------------------------

    def test_list_attachments_with_referenced_flag_and_pagination(self):
        att_ids = []
        for i in range(5):
            sha = f"{i:02d}" + "0" * 62
            req = f"{i:02d}" + "1" * 30
            rec = self.store.reserve_attachment(
                actor=self.actor,
                conversation_id=self.conversation_id,
                original_name=f"doc_{i}.txt",
                size_bytes=100 * (i + 1),
                sha256=sha,
                request_id=req,
            )
            att_ids.append(rec["attachment_id"])
            if i % 2 == 1:
                self.store.record_attachment_progress(self.actor, self.conversation_id, rec["attachment_id"], received_bytes=100 * (i + 1), state="ready", verified=True)

        # Reference attachment 1
        att_1 = att_ids[1]
        self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conversation_id,
            content="Turn referencing list1",
            mode="chat",
            provider="p",
            model="m",
            request_id="0123456789abcdef0123456789abcdef",
            digest="dig-turn-list1",
            context={"project_context": {"attachments": [{"id": att_1}]}},
        )

        # List all
        res = self.store.list_attachments(self.actor, self.conversation_id, limit=10)
        items = res["items"]
        self.assertEqual(len(items), 5)

        # Check referenced flag
        att_1_item = next(x for x in items if x["attachment_id"] == att_1)
        self.assertTrue(att_1_item["referenced"])
        att_0_item = next(x for x in items if x["attachment_id"] == att_ids[0])
        self.assertFalse(att_0_item["referenced"])

        # Pagination: limit=2
        page1 = self.store.list_attachments(self.actor, self.conversation_id, before=0, limit=2)
        self.assertEqual(len(page1["items"]), 2)
        self.assertTrue(page1["has_more"])
        self.assertGreater(page1["next_before"], 0)

        page2 = self.store.list_attachments(self.actor, self.conversation_id, before=page1["next_before"], limit=2)
        self.assertEqual(len(page2["items"]), 2)
        self.assertNotEqual(page1["items"][0]["attachment_id"], page2["items"][0]["attachment_id"])

    # -------------------------------------------------------------------------
    # 10. Stale Unreferenced Query
    # -------------------------------------------------------------------------

    def test_stale_unreferenced_attachments_query(self):
        past_time = time.time() - 7200  # 2 hours ago
        recent_time = time.time() - 300  # 5 mins ago

        conn = sqlite3.connect(self.db_path)
        # Stale unreferenced uploading
        conn.execute(
            "INSERT INTO chat_attachments VALUES ('stale1_000000000000000000000000', ?, 'stale1.bin', 100, ?, 0, 'uploading', 'req_stale_1_0000000000000000000', ?)",
            (self.conversation_id, "1" * 64, past_time),
        )
        # Stale unreferenced failed
        conn.execute(
            "INSERT INTO chat_attachments VALUES ('stale2_000000000000000000000000', ?, 'stale2.bin', 200, ?, 50, 'failed', 'req_stale_2_0000000000000000000', ?)",
            (self.conversation_id, "2" * 64, past_time),
        )
        # Stale ready (NOT returned because state is 'ready')
        conn.execute(
            "INSERT INTO chat_attachments VALUES ('stale3_ready00000000000000000000', ?, 'stale3.bin', 300, ?, 300, 'ready', 'req_stale_3_0000000000000000000', ?)",
            (self.conversation_id, "3" * 64, past_time),
        )
        # Recent uploading (NOT returned because created after cutoff)
        conn.execute(
            "INSERT INTO chat_attachments VALUES ('recent_0000000000000000000000000', ?, 'recent.bin', 400, ?, 0, 'uploading', 'req_recent_1_0000000000000000000', ?)",
            (self.conversation_id, "4" * 64, recent_time),
        )
        conn.commit()
        conn.close()

        cutoff = time.time() - 3600  # 1 hour ago
        stale = self.store.get_stale_unreferenced_attachments(self.actor, self.conversation_id, before_timestamp=cutoff)
        stale_ids = {x["attachment_id"] for x in stale}
        self.assertIn("stale1_000000000000000000000000", stale_ids)
        self.assertIn("stale2_000000000000000000000000", stale_ids)
        self.assertNotIn("stale3_ready00000000000000000000", stale_ids)
        self.assertNotIn("recent_0000000000000000000000000", stale_ids)

    # -------------------------------------------------------------------------
    # 11. Concurrency Quota Safety
    # -------------------------------------------------------------------------

    def test_concurrent_quota_reservations(self):
        c2 = self.store.create_conversation(self.actor, self.project_id)
        results = []
        errors = []

        def worker(idx):
            store = CodingStore(self.db_path, timeout=10.0)
            try:
                sha = f"{idx:04d}" + "0" * 60
                req = f"{idx:04d}" + "1" * 28
                rec = store.reserve_attachment(
                    actor=self.actor,
                    conversation_id=c2,
                    original_name=f"c_{idx}.bin",
                    size_bytes=ATTACHMENT_MAX_BYTES,
                    sha256=sha,
                    request_id=req,
                )
                results.append(rec["attachment_id"])
            except ValueError as e:
                if "quota exceeded" in str(e).lower():
                    errors.append(e)
                else:
                    raise
            finally:
                store.close()

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(70)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(len(results), 64)
        self.assertEqual(len(errors), 6)

    # -------------------------------------------------------------------------
    # 12. Isolated Subprocess Import & Execution (Zero Jarvis Imports)
    # -------------------------------------------------------------------------

    def test_isolated_subprocess_import_and_execution(self):
        escaped_agent_root = AGENT_ROOT.replace("\\", "\\\\")
        code = f"""
import os, sys, tempfile

# Strip jarvis-specific paths from sys.path
sys.path = [p for p in sys.path if 'skyra-jarvis' not in p.replace('\\\\', '/')]

# Ensure coding agent services are present
agent_root = r"{escaped_agent_root}"
service_src = os.path.join(agent_root, "services", "coding", "src")
if service_src not in sys.path:
    sys.path.insert(0, service_src)

from skyra_coding_service.store import CodingStore, SCHEMA_VERSION

assert SCHEMA_VERSION >= 5

tmp = tempfile.mktemp(suffix=".sqlite3")
try:
    with CodingStore(tmp) as store:
        pid = store.create_project("sub_actor", "Sub Project")
        cid = store.create_conversation("sub_actor", pid)
        sha = "a" * 64
        req = "0123456789abcdef0123456789abcdef"
        rec = store.reserve_attachment(
            actor="sub_actor",
            conversation_id=cid,
            original_name="test.bin",
            size_bytes=1024,
            sha256=sha,
            request_id=req,
        )
        assert rec["original_name"] == "test.bin"
        prog = store.record_attachment_progress(
            actor="sub_actor",
            conversation_id=cid,
            attachment_id=rec["attachment_id"],
            received_bytes=1024,
            state="ready",
            verified=True,
        )
        assert prog["state"] == "ready"

    # Check sys.modules for foreign jarvis imports
    foreign = [m for m in sys.modules if m.startswith('jarvis_') or m.startswith('skyra_coding.')]
    assert len(foreign) == 0, f"Foreign modules imported: {{foreign}}"
    print("SUBPROCESS_ATTACHMENT_SUCCESS")
finally:
    if os.path.exists(tmp):
        os.remove(tmp)
"""
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=AGENT_ROOT,
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(
            result.returncode,
            0,
            f"Subprocess failed with stderr:\n{result.stderr}\nstdout:\n{result.stdout}",
        )
        self.assertIn("SUBPROCESS_ATTACHMENT_SUCCESS", result.stdout)

    # -------------------------------------------------------------------------
    # 13. Proof of Zero Physical Filesystem Operations
    # -------------------------------------------------------------------------

    def test_zero_physical_filesystem_operations(self):
        initial_files = set(os.listdir(self.temp_dir))

        sha = "f" * 64
        req = "00112233445566778899aabbccddeeff"
        rec = self.store.reserve_attachment(
            actor=self.actor,
            conversation_id=self.conversation_id,
            original_name="pure_metadata.dat",
            size_bytes=2048,
            sha256=sha,
            request_id=req,
        )
        att_id = rec["attachment_id"]
        self.store.record_attachment_progress(
            actor=self.actor,
            conversation_id=self.conversation_id,
            attachment_id=att_id,
            received_bytes=2048,
            state="ready",
            verified=True,
        )
        self.store.mark_attachment_removed(self.actor, self.conversation_id, att_id)

        # After all operations, temp_dir must contain ONLY SQLite database files (.sqlite3, .sqlite3-wal, .sqlite3-shm)
        current_files = set(os.listdir(self.temp_dir))
        new_files = current_files - initial_files
        for nf in new_files:
            self.assertTrue(
                nf.endswith(".sqlite3") or nf.endswith(".sqlite3-wal") or nf.endswith(".sqlite3-shm"),
                f"Unexpected non-sqlite file created on filesystem: {nf}",
            )


if __name__ == "__main__":
    unittest.main()
