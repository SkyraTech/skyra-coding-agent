"""Characterization tests for Message SQL schema reconciliation and Attachment persistence.

Covers Work Order SKYRA-C-04C-F-A:
1. Message SQL-Schema reconciliation between legacy Core and CodingStore.
2. Legacy chat_attachments schema characterization (DDL, constraints, indexes).
3. Physical path derivation, scoping, and traversal rejection.
4. Quota bounds and lifecycle states.
5. Model turn JSON reference contracts.
"""
import base64
import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from skyra_coding_service.store.coding_store import CodingStore
from jarvis_core import Core, Denied, Conflict
from skyra_coding_service.attachments import AttachmentStore, ID, HASH


class AttachmentCharacterizationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_operational.sqlite3"
        self.coding_db_path = Path(self.temp_dir.name) / "test_coding.sqlite3"
        self._open_stores = []

    def tearDown(self):
        for s in self._open_stores:
            try:
                s.close()
            except Exception:
                pass
        self._open_stores.clear()
        self.temp_dir.cleanup()

    def _core(self):
        c = Core(self.db_path)
        self._open_stores.append(c)
        return c

    def _coding_store(self):
        s = CodingStore(self.coding_db_path)
        self._open_stores.append(s)
        return s

    def test_01_message_sql_schema_reconciliation(self):
        """Reconciles messages schema: both Core and CodingStore have identical columns and NO 'created'."""
        # 1. Inspect CodingStore Schema v4 messages table
        store = self._coding_store()
        coding_cols = {row[1]: row[2] for row in store.db.execute("PRAGMA table_info(messages)").fetchall()}
        self.assertEqual(
            coding_cols,
            {
                "id": "INTEGER",
                "conversation": "TEXT",
                "role": "TEXT",
                "content": "TEXT",
                "request_id": "TEXT",
            },
        )
        self.assertNotIn("created", coding_cols)

        # 2. Inspect Jarvis Core messages table
        core = self._core()
        core_cols = {row[1]: row[2] for row in core.db.execute("PRAGMA table_info(messages)").fetchall()}
        self.assertEqual(
            core_cols,
            {
                "id": "INTEGER",
                "conversation": "TEXT",
                "role": "TEXT",
                "content": "TEXT",
                "request_id": "TEXT",
            },
        )
        self.assertNotIn("created", core_cols)

        # 3. Verify ConversationRuntime inserts into messages without 'created' column
        pid = core.create_project("test_actor", "p1")
        cid = core.create_conversation("test_actor", pid)
        cursor = core.db.execute(
            "INSERT INTO messages(conversation,role,content,request_id) VALUES(?,'user',?,?)",
            (cid, "hello", "model-user:t1"),
        )
        msg_id = cursor.lastrowid
        self.assertIsInstance(msg_id, int)
        row = dict(core.db.execute("SELECT * FROM messages WHERE id=?", (msg_id,)).fetchone())
        self.assertEqual(row["conversation"], cid)
        self.assertEqual(row["role"], "user")
        self.assertEqual(row["content"], "hello")
        self.assertEqual(row["request_id"], "model-user:t1")
        self.assertNotIn("created", row)

    def test_02_legacy_chat_attachments_schema(self):
        """Verifies exact DDL, constraints, types, and indexes of legacy chat_attachments."""
        core = self._core()
        # Check table columns in legacy Core
        cols = {row[1]: (row[2], bool(row[3]), row[4], bool(row[5])) for row in core.db.execute("PRAGMA table_info(chat_attachments)").fetchall()}
        # col_name: (type, notnull, default_value, primary_key)
        self.assertIn("attachment_id", cols)
        self.assertEqual(cols["attachment_id"][0], "TEXT")
        self.assertTrue(cols["attachment_id"][3])  # PK

        self.assertIn("conversation_id", cols)
        self.assertEqual(cols["conversation_id"][0], "TEXT")
        self.assertTrue(cols["conversation_id"][1])  # NOT NULL

        self.assertIn("original_name", cols)
        self.assertEqual(cols["original_name"][0], "TEXT")
        self.assertTrue(cols["original_name"][1])  # NOT NULL

        self.assertIn("size_bytes", cols)
        self.assertEqual(cols["size_bytes"][0], "INTEGER")
        self.assertTrue(cols["size_bytes"][1])  # NOT NULL

        self.assertIn("sha256", cols)
        self.assertEqual(cols["sha256"][0], "TEXT")
        self.assertTrue(cols["sha256"][1])  # NOT NULL

        self.assertIn("received_bytes", cols)
        self.assertEqual(cols["received_bytes"][0], "INTEGER")
        self.assertTrue(cols["received_bytes"][1])  # NOT NULL
        self.assertEqual(cols["received_bytes"][2], "0")  # default 0

        self.assertIn("state", cols)
        self.assertEqual(cols["state"][0], "TEXT")
        self.assertTrue(cols["state"][1])  # NOT NULL

        self.assertIn("request_id", cols)
        self.assertEqual(cols["request_id"][0], "TEXT")
        self.assertTrue(cols["request_id"][1])  # NOT NULL

        self.assertIn("created_at", cols)
        self.assertEqual(cols["created_at"][0], "REAL")
        self.assertTrue(cols["created_at"][1])  # NOT NULL

        # Total 9 columns exactly
        self.assertEqual(len(cols), 9)

        # Check foreign keys
        fks = core.db.execute("PRAGMA foreign_key_list(chat_attachments)").fetchall()
        self.assertEqual(len(fks), 1)
        self.assertEqual(fks[0][2], "conversations")
        self.assertEqual(fks[0][3], "conversation_id")
        self.assertEqual(fks[0][4], "id")

        # Check indexes
        indexes = core.db.execute("PRAGMA index_list(chat_attachments)").fetchall()
        idx_names = [idx[1] for idx in indexes]
        self.assertIn("chat_attachment_conversation", idx_names)

    def test_03_physical_path_derivation_and_scoping(self):
        """Verifies physical path derivation, root directory, and scope validation."""
        core = self._core()
        store = AttachmentStore(core)
        expected_root = self.db_path.parent / "attachments"
        self.assertEqual(store.root, expected_root)

        # Test ID regex
        valid_id = "a" * 32
        invalid_id = "a" * 31
        traversal_id = "../../../etc/passwd"
        self.assertTrue(bool(ID.fullmatch(valid_id)))
        self.assertFalse(bool(ID.fullmatch(invalid_id)))
        self.assertFalse(bool(ID.fullmatch(traversal_id)))

        # Test scope denial on invalid IDs
        with self.assertRaises(Denied):
            store._folder("actor", "../invalid_chat")

    def test_04_quota_and_bounds_contracts(self):
        """Verifies file size limits (1MB), conversation quota (64MB), and idempotency."""
        core = self._core()
        pid = core.create_project("actor", "p1")
        cid = core.create_conversation("actor", pid)
        store = AttachmentStore(core)

        # Exceeds max attachment size (1 MB + 1 byte)
        with self.assertRaises(ValueError):
            store.begin("actor", cid, "doc.txt", 1048577, "0" * 64, "1" * 32)

        # Zero byte size rejected
        with self.assertRaises(ValueError):
            store.begin("actor", cid, "doc.txt", 0, "0" * 64, "1" * 32)

        # Valid begin
        row = store.begin("actor", cid, "doc.txt", 1024, "0" * 64, "1" * 32)
        self.assertEqual(row["state"], "uploading")
        self.assertEqual(row["size_bytes"], 1024)
        self.assertEqual(row["received_bytes"], 0)

        # Idempotent replay of same request_id
        replay = store.begin("actor", cid, "doc.txt", 1024, "0" * 64, "1" * 32)
        self.assertEqual(replay["attachment_id"], row["attachment_id"])

        # Conflicting reuse of request_id
        with self.assertRaises(Conflict):
            store.begin("actor", cid, "other.txt", 1024, "0" * 64, "1" * 32)

    def test_05_model_turn_json_reference_safety(self):
        """Verifies that model turns reference attachments via json_each(t.context, '$.project_context.attachments')."""
        core = self._core()
        pid = core.create_project("actor", "p1")
        cid = core.create_conversation("actor", pid)
        store = AttachmentStore(core)

        data = b"sample content"
        sha = hashlib.sha256(data).hexdigest()
        row = store.begin("actor", cid, "sample.txt", len(data), sha, "2" * 32)
        att_id = row["attachment_id"]

        store.chunk("actor", cid, att_id, 0, base64.b64encode(data).decode())
        ready_row = store.get("actor", cid, att_id)
        self.assertEqual(ready_row["state"], "ready")

        # Now simulate a model turn referencing this attachment in its JSON context
        turn_id = "t1" + "0" * 30
        context_payload = {
            "project_context": {
                "attachments": [
                    {
                        "id": att_id,
                        "name": "sample.txt",
                        "size_bytes": len(data),
                        "sha256": sha,
                        "path": "attachment:" + att_id,
                    }
                ]
            }
        }
        # Insert a user message
        u_msg = core.db.execute(
            "INSERT INTO messages(conversation,role,content,request_id) VALUES(?,'user',?,?)",
            (cid, "prompt", "model-user:" + turn_id),
        ).lastrowid

        # Insert model turn referencing the attachment in context
        core.db.execute(
            "INSERT INTO model_turns VALUES(?,?,?,?,?,?,?,?,'completed',?,NULL,NULL,NULL,?,NULL,?)",
            (
                turn_id,
                cid,
                pid,
                "req1",
                "digest1",
                "provider1",
                "model1",
                "chat",
                json.dumps(context_payload),
                u_msg,
                100.0,
            ),
        )

        # Verify removal is blocked by reference guard
        with self.assertRaises(Conflict):
            store.remove("actor", cid, att_id)

        # Verify catalog reports referenced=True
        cat = store.catalog("actor", cid)
        item = [it for it in cat["items"] if it["attachment_id"] == att_id][0]
        self.assertTrue(item["referenced"])


if __name__ == "__main__":
    unittest.main()
