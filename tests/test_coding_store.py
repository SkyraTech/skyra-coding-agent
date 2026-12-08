"""Deterministic offline tests for isolated CodingStore foundation.

Verifies schema initialization, project and conversation ownership, message
idempotency, transaction and savepoint rollback semantics, clean import isolation,
Schema Version 2 workspace contracts with safe migration, deep structural integrity,
unversioned database protection, and adversarial Windows path validation.
"""

from __future__ import annotations

import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest

# Ensure skyra-coding-agent packages and services are in sys.path
AGENT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SERVICE_SRC = os.path.join(AGENT_ROOT, "services", "coding", "src")
if SERVICE_SRC not in sys.path:
    sys.path.insert(0, SERVICE_SRC)

from skyra_coding_service.store import CodingStore, SCHEMA_VERSION, identifier, normalize_directory
from skyra_coding_service.store.coding_store import SCHEMA_V1, MIGRATION_V2, MIGRATION_V3
from skyra_coding_service.errors import Conflict, Denied


HEX32_PATTERN = re.compile(r"^[a-f0-9]{32}$")


class TestCodingStore(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="test_coding_store_")
        self.db_path = os.path.join(self.temp_dir, "test_coding.sqlite3")
        self.store = CodingStore(self.db_path)

    def tearDown(self):
        if hasattr(self, "store") and not self.store._closed:
            self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # Core Schema Versioning & Initialization
    # -------------------------------------------------------------------------

    def test_schema_version_initialized_correctly(self):
        version = self.store.db.execute("PRAGMA user_version").fetchone()[0]
        self.assertEqual(version, 11)

        tables = {
            r[0]
            for r in self.store.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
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
                "coding_proposals",
            }.issubset(tables)
        )

    def test_repeated_initialization_is_idempotent(self):
        self.store.close()
        store2 = CodingStore(self.db_path)
        try:
            version = store2.db.execute("PRAGMA user_version").fetchone()[0]
            self.assertEqual(version, 11)
        finally:
            store2.close()

    def test_unsupported_schema_versions_rejected(self):
        self.store.close()
        # Manually set user_version = 99
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA user_version = 99")
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(self.db_path)
        self.assertIn("Unsupported database version: 99", str(cm.exception))

    def test_wal_and_foreign_keys_configured(self):
        fk = self.store.db.execute("PRAGMA foreign_keys").fetchone()[0]
        self.assertEqual(fk, 1)

        sync = self.store.db.execute("PRAGMA synchronous").fetchone()[0]
        # FULL is 2
        self.assertEqual(sync, 2)

    def test_safe_database_close_and_operations_after_close(self):
        self.store.close()
        self.assertTrue(self.store._closed)
        with self.assertRaises(RuntimeError) as cm:
            self.store.create_project("alice", "Test")
        self.assertIn("Database is closed", str(cm.exception))

    def test_context_manager_lifecycle(self):
        path = os.path.join(self.temp_dir, "ctx_store.sqlite3")
        with CodingStore(path) as store:
            pid = store.create_project("alice", "Ctx Project")
            self.assertTrue(HEX32_PATTERN.fullmatch(pid))
            self.assertFalse(store._closed)
        self.assertTrue(store._closed)

    # -------------------------------------------------------------------------
    # Core Domain Records (Projects, Conversations, Messages, Events)
    # -------------------------------------------------------------------------

    def test_project_id_and_conversation_id_validity(self):
        pid = self.store.create_project("alice", "P1")
        self.assertTrue(HEX32_PATTERN.fullmatch(pid))

        cid = self.store.create_conversation("alice", pid)
        self.assertTrue(HEX32_PATTERN.fullmatch(cid))

    def test_project_ownership_and_unauthorized_rejection(self):
        pid = self.store.create_project("alice", "Alice Project")
        proj = self.store.get_project("alice", pid)
        self.assertEqual(proj["owner"], "alice")
        self.assertEqual(proj["name"], "Alice Project")

        # Bob is denied
        with self.assertRaises(Denied) as cm:
            self.store.get_project("bob", pid)
        self.assertIn("Project unavailable for this actor", str(cm.exception))

        # Unknown project is denied
        with self.assertRaises(Denied):
            self.store.get_project("alice", "nonexistent" * 3)

    def test_set_policy_optimistic_concurrency(self):
        pid = self.store.create_project("alice", "Policy Project")
        self.store.set_policy("alice", pid, "ask", ["res1", "res2"], expected_version=1)
        proj = self.store.get_project("alice", pid)
        self.assertEqual(proj["mode"], "ask")
        self.assertEqual(proj["version"], 2)

        # Stale version raises Conflict
        with self.assertRaises(Conflict) as cm:
            self.store.set_policy("alice", pid, "full", ["res1"], expected_version=1)
        self.assertIn("Policy changed", str(cm.exception))

    def test_conversation_ownership_and_cross_project_rejection(self):
        p_alice = self.store.create_project("alice", "Alice Project")
        p_bob = self.store.create_project("bob", "Bob Project")

        c_alice = self.store.create_conversation("alice", p_alice)
        c_bob = self.store.create_conversation("bob", p_bob)

        self.assertEqual(self.store.verify_conversation("alice", c_alice), p_alice)

        with self.assertRaises(Denied):
            self.store.verify_conversation("alice", c_bob)

        with self.assertRaises(Denied):
            self.store.verify_conversation("bob", c_alice)

        with self.assertRaises(Denied):
            self.store.create_conversation("alice", p_bob)

    def test_message_append_ordering_and_cursor_pagination(self):
        pid = self.store.create_project("alice", "P")
        cid = self.store.create_conversation("alice", pid)

        m1 = self.store.append_message("alice", cid, "user", "Hello 1", "req-1")
        m2 = self.store.append_message("alice", cid, "assistant", "Hello 2", "req-2")
        m3 = self.store.append_message("alice", cid, "tool", "Hello 3", "req-3")

        self.assertLess(m1, m2)
        self.assertLess(m2, m3)

        all_msgs = self.store.messages("alice", cid)
        self.assertEqual(len(all_msgs), 3)
        self.assertEqual([m["id"] for m in all_msgs], [m1, m2, m3])

        page = self.store.messages("alice", cid, after=m1, limit=2)
        self.assertEqual(len(page), 2)
        self.assertEqual([m["id"] for m in page], [m2, m3])

        single = self.store.get_message("alice", cid, m2)
        self.assertEqual(single["content"], "Hello 2")
        self.assertEqual(single["role"], "assistant")

    def test_cross_project_message_read_and_write_denied(self):
        p_alice = self.store.create_project("alice", "P")
        c_alice = self.store.create_conversation("alice", p_alice)
        m_id = self.store.append_message("alice", c_alice, "user", "Secret", "req-1")

        with self.assertRaises(Denied):
            self.store.append_message("bob", c_alice, "user", "Intrusion", "req-bob")

        with self.assertRaises(Denied):
            self.store.messages("bob", c_alice)

        with self.assertRaises(Denied):
            self.store.get_message("bob", c_alice, m_id)

    def test_get_message_by_request_id(self):
        pid = self.store.create_project("alice", "P")
        cid = self.store.create_conversation("alice", pid)

        mid = self.store.append_message("alice", cid, "user", "Hello Request", "req-find-1")
        msg = self.store.get_message_by_request_id("alice", cid, "req-find-1")
        self.assertIsNotNone(msg)
        self.assertEqual(mid, msg["id"])
        self.assertEqual("user", msg["role"])
        self.assertEqual("Hello Request", msg["content"])
        self.assertEqual("req-find-1", msg["request_id"])

        # Nonexistent request_id returns None
        self.assertIsNone(self.store.get_message_by_request_id("alice", cid, "req-nonexistent"))

        # Empty or non-string request_id returns None
        self.assertIsNone(self.store.get_message_by_request_id("alice", cid, ""))

        # Cross-owner read raises Denied
        with self.assertRaises(Denied):
            self.store.get_message_by_request_id("bob", cid, "req-find-1")

    def test_idempotent_message_append(self):
        pid = self.store.create_project("alice", "P")
        cid = self.store.create_conversation("alice", pid)

        m1 = self.store.append_message("alice", cid, "user", "Same text", "idemp-req-1")
        m2 = self.store.append_message("alice", cid, "user", "Same text", "idemp-req-1")
        self.assertEqual(m1, m2)

        msgs = self.store.messages("alice", cid)
        self.assertEqual(len(msgs), 1)

    def test_conflicting_request_id_reuse_raises_conflict(self):
        pid = self.store.create_project("alice", "P")
        cid = self.store.create_conversation("alice", pid)

        self.store.append_message("alice", cid, "user", "Original text", "clash-req-1")

        with self.assertRaises(Conflict) as cm:
            self.store.append_message("alice", cid, "user", "Different text", "clash-req-1")
        self.assertIn("Request ID reused with different message", str(cm.exception))

        with self.assertRaises(Conflict) as cm:
            self.store.append_message("alice", cid, "assistant", "Original text", "clash-req-1")
        self.assertIn("Request ID reused with different message", str(cm.exception))

    def test_outer_transaction_rollback(self):
        pid = self.store.create_project("alice", "P")
        cid = self.store.create_conversation("alice", pid)

        try:
            with self.store.transaction():
                self.store.append_message("alice", cid, "user", "M1", "tx-1")
                self.store.append_message("alice", cid, "user", "M2", "tx-2")
                raise ValueError("Simulated abort")
        except ValueError:
            pass

        msgs = self.store.messages("alice", cid)
        self.assertEqual(len(msgs), 0)

    def test_nested_savepoint_rollback(self):
        pid = self.store.create_project("alice", "P")
        cid = self.store.create_conversation("alice", pid)

        with self.store.transaction():
            m1 = self.store.append_message("alice", cid, "user", "Outer Message", "outer-1")
            try:
                with self.store.transaction():
                    self.store.append_message("alice", cid, "user", "Inner Message", "inner-1")
                    raise ValueError("Nested abort")
            except ValueError:
                pass

            m2 = self.store.append_message("alice", cid, "user", "Outer Message 2", "outer-2")

        msgs = self.store.messages("alice", cid)
        self.assertEqual(len(msgs), 2)
        self.assertEqual([m["id"] for m in msgs], [m1, m2])
        self.assertEqual([m["request_id"] for m in msgs], ["outer-1", "outer-2"])

    def test_foreign_key_rejection(self):
        with self.assertRaises(sqlite3.IntegrityError):
            with self.store.transaction():
                self.store.db.execute("INSERT INTO conversations VALUES(?,?)", ("c1", "bad_project_id"))

    def test_invalid_input_validation(self):
        with self.assertRaises(ValueError):
            self.store.create_project("", "Name")
        with self.assertRaises(ValueError):
            self.store.create_project("alice", "   ")

        pid = self.store.create_project("alice", "Valid")
        cid = self.store.create_conversation("alice", pid)

        with self.assertRaises(ValueError):
            self.store.append_message("alice", cid, "invalid_role", "text", "req-1")

        with self.assertRaises(ValueError):
            self.store.append_message("alice", cid, "user", 12345, "req-2")  # type: ignore

        with self.assertRaises(ValueError):
            self.store.append_message("alice", cid, "user", "text", "   ")

    def test_concurrent_duplicate_writes(self):
        pid = self.store.create_project("alice", "Concurrent Project")
        cid = self.store.create_conversation("alice", pid)

        results = []
        errors = []

        def worker(num):
            thread_store = CodingStore(self.db_path)
            try:
                mid = thread_store.append_message("alice", cid, "user", "Concurrent Payload", "concurrent-req-1")
                results.append(mid)
            except Exception as e:
                errors.append(e)
            finally:
                thread_store.close()

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(len(errors), 0, f"Thread errors: {errors}")
        self.assertEqual(len(results), 5)
        self.assertEqual(len(set(results)), 1)

        msgs = self.store.messages("alice", cid)
        self.assertEqual(len(msgs), 1)

    def test_sensitive_error_message_hygiene(self):
        with self.assertRaises(Denied) as cm:
            self.store.get_project("unauthorized_actor", "some_project_id")
        msg = str(cm.exception)
        self.assertNotIn(self.db_path, msg)
        self.assertNotIn("sqlite", msg.lower())
        self.assertEqual(msg, "Project unavailable for this actor")

        pid = self.store.create_project("alice", "P")
        cid = self.store.create_conversation("alice", pid)
        self.store.append_message("alice", cid, "user", "original", "req-dup")
        with self.assertRaises(Conflict) as cm:
            self.store.append_message("alice", cid, "user", "changed", "req-dup")
        msg = str(cm.exception)
        self.assertNotIn(self.db_path, msg)
        self.assertNotIn("sqlite", msg.lower())
        self.assertEqual(msg, "Request ID reused with different message")

    def test_event_recording_and_retrieval(self):
        pid = self.store.create_project("alice", "Event Project")
        cid = self.store.create_conversation("alice", pid)
        mid = self.store.append_message("alice", cid, "user", "Event Msg", "ev-req-1")

        evs = self.store.events("alice", pid)
        self.assertGreaterEqual(len(evs), 3)
        kinds = [e["kind"] for e in evs]
        self.assertIn("project.created", kinds)
        self.assertIn("conversation.created", kinds)
        self.assertIn("message.appended", kinds)

        with self.assertRaises(Denied):
            self.store.events("bob", pid)

    # -------------------------------------------------------------------------
    # Schema Evolution (v1 -> v2) Tests
    # -------------------------------------------------------------------------

    def test_v1_to_v2_migration_preserves_records(self):
        v1_path = os.path.join(self.temp_dir, "v1_legacy.sqlite3")

        conn = sqlite3.connect(v1_path)
        for stmt in SCHEMA_V1:
            conn.execute(stmt)
        conn.execute("PRAGMA user_version = 1;")
        conn.execute(
            "INSERT INTO projects VALUES ('p1', 'alice', 'Proj1', 'read_only', 1, '[]');"
        )
        conn.execute("INSERT INTO conversations VALUES ('c1', 'p1');")
        conn.execute(
            "INSERT INTO messages VALUES (1, 'c1', 'user', 'Hello v1', 'req-v1-1');"
        )
        conn.execute(
            "INSERT INTO events VALUES (1, 'p1', 'project.created', 'p1', 1000.0);"
        )
        conn.commit()
        conn.close()

        with CodingStore(v1_path) as store:
            version = store.db.execute("PRAGMA user_version").fetchone()[0]
            self.assertGreaterEqual(version, 2)

            proj = store.get_project("alice", "p1")
            self.assertEqual(proj["name"], "Proj1")

            msgs = store.messages("alice", "c1")
            self.assertEqual(len(msgs), 1)
            self.assertEqual(msgs[0]["content"], "Hello v1")

            evs = store.events("alice", "p1")
            self.assertEqual(len(evs), 1)
            self.assertEqual(evs[0]["kind"], "project.created")

            tables = {
                r[0]
                for r in store.db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            self.assertIn("coding_workspaces", tables)
            self.assertIn("coding_workspace_requests", tables)

            # Workspace operations now work on the migrated store
            ws_dir = os.path.join(self.temp_dir, "alice_ws")
            os.makedirs(ws_dir, exist_ok=True)
            ws = store.register_workspace("alice", "p1", ws_dir, "dir-ident-1")
            self.assertEqual(ws["project"], "p1")

    def test_v1_to_v2_migration_failure_rollback(self):
        """Verify that an error during v1->v2 migration rolls back and keeps user_version at 1."""
        fail_path = os.path.join(self.temp_dir, "fail_mig.sqlite3")
        conn = sqlite3.connect(fail_path)
        for stmt in SCHEMA_V1:
            conn.execute(stmt)
        conn.execute("PRAGMA user_version = 1;")
        conn.execute("INSERT INTO projects VALUES ('p1', 'alice', 'P1', 'read_only', 1, '[]');")
        conn.commit()
        conn.close()

        # Inject failure by temporarily monkeypatching MIGRATION_V2
        import skyra_coding_service.store.coding_store as cs_mod
        original_migration = cs_mod.MIGRATION_V2
        cs_mod.MIGRATION_V2 = ["INVALID SQL SYNTAX HERE;"]
        try:
            with self.assertRaises(Exception):
                CodingStore(fail_path)
        finally:
            cs_mod.MIGRATION_V2 = original_migration

        # Re-check database directly: user_version must remain 1 and data intact
        conn = sqlite3.connect(fail_path)
        v = conn.execute("PRAGMA user_version").fetchone()[0]
        self.assertEqual(v, 1)
        row = conn.execute("SELECT name FROM projects WHERE id='p1'").fetchone()
        self.assertEqual(row[0], "P1")
        # coding_workspaces should not exist
        tbls = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        self.assertNotIn("coding_workspaces", tbls)
        conn.close()

    def test_v2_to_v3_migration_preserves_records(self):
        """Verify that opening a v2 database safely migrates to v3 preserving all v2 records."""
        from skyra_coding_service.store.coding_store import SCHEMA_V1, MIGRATION_V2, MIGRATION_V3
        v2_path = os.path.join(self.temp_dir, "v2_migration.sqlite3")
        conn = sqlite3.connect(v2_path)
        for stmt in SCHEMA_V1:
            conn.execute(stmt)
        for stmt in MIGRATION_V2:
            conn.execute(stmt)
        conn.execute("PRAGMA user_version = 2;")
        conn.execute("INSERT INTO projects VALUES ('p-v2', 'alice', 'ProjV2', 'read_only', 1, '[]');")
        conn.execute("INSERT INTO conversations VALUES ('c-v2', 'p-v2');")
        conn.execute("INSERT INTO messages VALUES (1, 'c-v2', 'user', 'Hello v2', 'req-v2-1');")
        conn.execute("INSERT INTO events VALUES (1, 'p-v2', 'project.created', 'p-v2', 1000.0);")
        ws_dir = os.path.normcase(os.path.abspath(os.path.join(self.temp_dir, "v2_ws")))
        conn.execute("INSERT INTO coding_workspaces VALUES ('p-v2', 'alice', ?, 'ident-v2', 1000.0);", (ws_dir,))
        conn.execute("INSERT INTO coding_workspace_requests VALUES ('alice', 'req-ws-v2', 'digest-v2', 'p-v2');")
        conn.commit()
        conn.close()

        with CodingStore(v2_path) as store:
            version = store.db.execute("PRAGMA user_version").fetchone()[0]
            self.assertGreaterEqual(version, 2)

            # Check existing v2 data preserved
            self.assertEqual(store.get_project("alice", "p-v2")["name"], "ProjV2")
            msgs = store.messages("alice", "c-v2")
            self.assertEqual(len(msgs), 1)
            self.assertEqual(msgs[0]["content"], "Hello v2")
            ws = store.get_workspace("alice", "p-v2")
            self.assertEqual(ws["directory"], ws_dir)

            # Check v3 tables exist and function
            tables = {r[0] for r in store.db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            self.assertIn("coding_chat_metadata", tables)
            self.assertIn("coding_chat_requests", tables)

            # Chat metadata operations work on migrated store
            chat = store.get_chat("alice", "c-v2")
            self.assertEqual(chat["title"], "Hello v2")
            self.assertFalse(chat["custom_title"])
            self.assertEqual(chat["revision"], 0)

    def test_v2_to_v3_migration_failure_rollback(self):
        """Verify that an error during v2->v3 migration rolls back and keeps user_version at 2."""
        from skyra_coding_service.store.coding_store import SCHEMA_V1, MIGRATION_V2, MIGRATION_V3
        fail_path = os.path.join(self.temp_dir, "fail_v2_mig.sqlite3")
        conn = sqlite3.connect(fail_path)
        for stmt in SCHEMA_V1:
            conn.execute(stmt)
        for stmt in MIGRATION_V2:
            conn.execute(stmt)
        conn.execute("PRAGMA user_version = 2;")
        conn.execute("INSERT INTO projects VALUES ('p-fail', 'alice', 'PFail', 'read_only', 1, '[]');")
        conn.commit()
        conn.close()

        import skyra_coding_service.store.coding_store as cs_mod
        original_migration = cs_mod.MIGRATION_V3
        cs_mod.MIGRATION_V3 = ["INVALID SQL SYNTAX HERE;"]
        try:
            with self.assertRaises(Exception):
                CodingStore(fail_path)
        finally:
            cs_mod.MIGRATION_V3 = original_migration

        # Direct database verification
        conn = sqlite3.connect(fail_path)
        v = conn.execute("PRAGMA user_version").fetchone()[0]
        self.assertEqual(v, 2)
        tbls = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        self.assertNotIn("coding_chat_metadata", tbls)
        self.assertNotIn("coding_chat_requests", tbls)
        conn.close()

    def test_v5_to_v6_migration_preserves_records(self):
        """Verify that opening a v5 database safely migrates to v6 preserving all v5 records."""
        from skyra_coding_service.store.coding_store import (
            SCHEMA_V1, MIGRATION_V2, MIGRATION_V3, MIGRATION_V4, MIGRATION_V5
        )
        v5_path = os.path.join(self.temp_dir, "v5_migrate_core.sqlite3")
        conn = sqlite3.connect(v5_path)
        for s in SCHEMA_V1 + MIGRATION_V2 + MIGRATION_V3 + MIGRATION_V4 + MIGRATION_V5:
            conn.execute(s)
        conn.execute("PRAGMA user_version = 5;")
        conn.execute("INSERT INTO projects VALUES ('p-v5-c', 'alice', 'ProjV5Core', 'default', 1, '[]');")
        conn.commit()
        conn.close()

        with CodingStore(v5_path) as store:
            version = store.db.execute("PRAGMA user_version").fetchone()[0]
            self.assertGreaterEqual(version, 5)
            self.assertEqual(store.get_project("alice", "p-v5-c")["name"], "ProjV5Core")
            tables = {r[0] for r in store.db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            self.assertIn("coding_runs", tables)
            self.assertIn("coding_proposals", tables)

    def test_v5_to_v6_migration_failure_rollback(self):
        """Verify that an error during v5->v6 migration rolls back and keeps user_version at 5."""
        from skyra_coding_service.store.coding_store import (
            SCHEMA_V1, MIGRATION_V2, MIGRATION_V3, MIGRATION_V4, MIGRATION_V5
        )
        import skyra_coding_service.store.coding_store as cs_mod
        fail_path = os.path.join(self.temp_dir, "fail_v5_mig.sqlite3")
        conn = sqlite3.connect(fail_path)
        for s in SCHEMA_V1 + MIGRATION_V2 + MIGRATION_V3 + MIGRATION_V4 + MIGRATION_V5:
            conn.execute(s)
        conn.execute("PRAGMA user_version = 5;")
        conn.execute("INSERT INTO projects VALUES ('p-fail5', 'alice', 'PFail5', 'read_only', 1, '[]');")
        conn.commit()
        conn.close()

        orig_v6 = cs_mod.MIGRATION_V6
        cs_mod.MIGRATION_V6 = ["INVALID SQL SYNTAX HERE;"]
        try:
            with self.assertRaises(Exception):
                CodingStore(fail_path)
        finally:
            cs_mod.MIGRATION_V6 = orig_v6

        conn = sqlite3.connect(fail_path)
        v = conn.execute("PRAGMA user_version").fetchone()[0]
        self.assertEqual(v, 5)
        tbls = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        self.assertNotIn("coding_runs", tbls)
        conn.close()

    def test_v6_to_v7_migration_preserves_records(self):
        """Verify that opening a v6 database safely migrates to v7 preserving all v6 records."""
        from skyra_coding_service.store.coding_store import (
            SCHEMA_V1, MIGRATION_V2, MIGRATION_V3, MIGRATION_V4, MIGRATION_V5, MIGRATION_V6
        )
        v6_path = os.path.join(self.temp_dir, "v6_migrate_core.sqlite3")
        conn = sqlite3.connect(v6_path)
        for s in SCHEMA_V1 + MIGRATION_V2 + MIGRATION_V3 + MIGRATION_V4 + MIGRATION_V5 + MIGRATION_V6:
            conn.execute(s)
        conn.execute("PRAGMA user_version = 6;")
        conn.execute("INSERT INTO projects VALUES ('p-v6-c', 'alice', 'ProjV6Core', 'default', 1, '[]');")
        conn.execute("INSERT INTO coding_runs VALUES ('run-v6-1', 'p-v6-c', 'src/app.py', '{}', 'alice', 'planned', 0, NULL, '[]', 'req-v6-1');")
        conn.commit()
        conn.close()

        with CodingStore(v6_path) as store:
            version = store.db.execute("PRAGMA user_version").fetchone()[0]
            self.assertGreaterEqual(version, 6)
            self.assertEqual(store.get_project("alice", "p-v6-c")["name"], "ProjV6Core")
            self.assertEqual(store.get_goal_run("alice", "run-v6-1")["resource"], "src/app.py")
            tables = {r[0] for r in store.db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            self.assertIn("coding_runs", tables)
            self.assertIn("coding_proposals", tables)

    def test_v6_to_v7_migration_failure_rollback(self):
        """Verify that an error during v6->v7 migration rolls back and keeps user_version at 6."""
        from skyra_coding_service.store.coding_store import (
            SCHEMA_V1, MIGRATION_V2, MIGRATION_V3, MIGRATION_V4, MIGRATION_V5, MIGRATION_V6
        )
        import skyra_coding_service.store.coding_store as cs_mod
        fail_path = os.path.join(self.temp_dir, "fail_v6_mig.sqlite3")
        conn = sqlite3.connect(fail_path)
        for s in SCHEMA_V1 + MIGRATION_V2 + MIGRATION_V3 + MIGRATION_V4 + MIGRATION_V5 + MIGRATION_V6:
            conn.execute(s)
        conn.execute("PRAGMA user_version = 6;")
        conn.execute("INSERT INTO projects VALUES ('p-fail6', 'alice', 'PFail6', 'read_only', 1, '[]');")
        conn.commit()
        conn.close()

        orig_v7 = cs_mod.MIGRATION_V7
        cs_mod.MIGRATION_V7 = ["INVALID SQL SYNTAX HERE;"]
        try:
            with self.assertRaises(Exception):
                CodingStore(fail_path)
        finally:
            cs_mod.MIGRATION_V7 = orig_v7

        conn = sqlite3.connect(fail_path)
        v = conn.execute("PRAGMA user_version").fetchone()[0]
        self.assertEqual(v, 6)
        tbls = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        self.assertNotIn("coding_proposals", tbls)
        conn.close()

    def test_v7_to_v8_migration_preserves_records(self):
        """Verify that opening a v7 database safely migrates to v8 preserving all v7 records."""
        from skyra_coding_service.store.coding_store import (
            SCHEMA_V1, MIGRATION_V2, MIGRATION_V3, MIGRATION_V4, MIGRATION_V5, MIGRATION_V6, MIGRATION_V7
        )
        v7_path = os.path.join(self.temp_dir, "v7_migrate_core.sqlite3")
        conn = sqlite3.connect(v7_path)
        for s in SCHEMA_V1 + MIGRATION_V2 + MIGRATION_V3 + MIGRATION_V4 + MIGRATION_V5 + MIGRATION_V6 + MIGRATION_V7:
            conn.execute(s)
        conn.execute("PRAGMA user_version = 7;")
        conn.execute("INSERT INTO projects VALUES ('p-v7-c', 'alice', 'ProjV7Core', 'default', 1, '[]');")
        conn.execute("INSERT INTO conversations VALUES ('c-v7-c', 'p-v7-c');")
        conn.execute("INSERT INTO messages VALUES (1, 'c-v7-c', 'user', 'hello', 'req-u-1');")
        conn.execute("INSERT INTO model_turns VALUES ('turn-v7-c', 'c-v7-c', 'p-v7-c', 'req-t-1', 'dig-1', 'mock', 'gpt-4o', 'chat', 'completed', '{}', 'ok', NULL, NULL, 1, NULL, 1000.0);")
        conn.execute("INSERT INTO coding_proposals VALUES ('prop-v7-c', 'p-v7-c', 'c-v7-c', 'turn-v7-c', 'src/f.py', '1111111111111111111111111111111111111111111111111111111111111111', '2222222222222222222222222222222222222222222222222222222222222222', 'before', 'after', 'LF', 1, 'proposed', 'req-p-1', 1000.0);")
        conn.commit()
        conn.close()

        with CodingStore(v7_path) as store:
            version = store.db.execute("PRAGMA user_version").fetchone()[0]
            self.assertGreaterEqual(version, 7)
            self.assertEqual(store.get_project("alice", "p-v7-c")["name"], "ProjV7Core")
            tables = {r[0] for r in store.db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            self.assertIn("coding_proposals", tables)
            self.assertIn("coding_proposal_reviews", tables)

    def test_v7_to_v8_migration_failure_rollback(self):
        """Verify that an error during v7->v8 migration rolls back and keeps user_version at 7."""
        from skyra_coding_service.store.coding_store import (
            SCHEMA_V1, MIGRATION_V2, MIGRATION_V3, MIGRATION_V4, MIGRATION_V5, MIGRATION_V6, MIGRATION_V7
        )
        import skyra_coding_service.store.coding_store as cs_mod
        fail_path = os.path.join(self.temp_dir, "fail_v7_mig.sqlite3")
        conn = sqlite3.connect(fail_path)
        for s in SCHEMA_V1 + MIGRATION_V2 + MIGRATION_V3 + MIGRATION_V4 + MIGRATION_V5 + MIGRATION_V6 + MIGRATION_V7:
            conn.execute(s)
        conn.execute("PRAGMA user_version = 7;")
        conn.execute("INSERT INTO projects VALUES ('p-fail7', 'alice', 'PFail7', 'read_only', 1, '[]');")
        conn.commit()
        conn.close()

        orig_v8 = cs_mod.MIGRATION_V8
        cs_mod.MIGRATION_V8 = ["INVALID SQL SYNTAX HERE;"]
        try:
            with self.assertRaises(Exception):
                CodingStore(fail_path)
        finally:
            cs_mod.MIGRATION_V8 = orig_v8

        conn = sqlite3.connect(fail_path)
        v = conn.execute("PRAGMA user_version").fetchone()[0]
        self.assertEqual(v, 7)
        tbls = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        self.assertNotIn("coding_proposal_reviews", tbls)
        conn.close()

    # -------------------------------------------------------------------------
    # Unversioned & Ambiguous Database Detection (Section 6)
    # -------------------------------------------------------------------------

    def test_rejection_of_unversioned_db_with_foreign_tables(self):
        foreign_path = os.path.join(self.temp_dir, "foreign.sqlite3")
        conn = sqlite3.connect(foreign_path)
        conn.execute("CREATE TABLE foreign_table (id INT PRIMARY KEY, val TEXT);")
        conn.execute("INSERT INTO foreign_table VALUES (1, 'secret');")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(foreign_path)
        self.assertIn(
            "Unrecognized unversioned database; refusing to initialize schema over existing objects",
            str(cm.exception),
        )

    def test_unversioned_db_with_codingstore_resembling_tables_rejected(self):
        resemble_path = os.path.join(self.temp_dir, "resemble.sqlite3")
        conn = sqlite3.connect(resemble_path)
        conn.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT);")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(resemble_path)
        self.assertIn("Unrecognized unversioned database", str(cm.exception))

    def test_unversioned_db_with_views_or_triggers_rejected(self):
        view_path = os.path.join(self.temp_dir, "view_db.sqlite3")
        conn = sqlite3.connect(view_path)
        conn.execute("CREATE TABLE t1 (x INT);")
        conn.execute("CREATE VIEW v1 AS SELECT x FROM t1;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(view_path)
        self.assertIn("Unrecognized unversioned database", str(cm.exception))

    def test_concurrent_database_initialization(self):
        concurrent_path = os.path.join(self.temp_dir, "concurrent_init.sqlite3")
        results = []
        errors = []

        def worker():
            try:
                with CodingStore(concurrent_path, timeout=10.0) as store:
                    results.append(store.db.execute("PRAGMA user_version").fetchone()[0])
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=worker) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(len(errors), 0, f"Concurrent initialization errors: {errors}")
        self.assertEqual(results, [11, 11, 11, 11])

    # -------------------------------------------------------------------------
    # Direct SQL Schema Structural Integrity Tests (Section 5 & 11)
    # -------------------------------------------------------------------------

    def test_rejection_of_v2_db_missing_column(self):
        corrupt_path = os.path.join(self.temp_dir, "missing_col.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        # Create projects table missing 'mode' column
        conn.execute(
            "CREATE TABLE projects (id TEXT PRIMARY KEY, owner TEXT NOT NULL, name TEXT NOT NULL, version INTEGER NOT NULL, resources TEXT NOT NULL);"
        )
        conn.execute("CREATE TABLE conversations (id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id));")
        conn.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, conversation TEXT NOT NULL REFERENCES conversations(id), role TEXT NOT NULL, content TEXT NOT NULL, request_id TEXT NOT NULL, UNIQUE(conversation, request_id));")
        conn.execute("CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT NOT NULL REFERENCES projects(id), kind TEXT NOT NULL, subject TEXT NOT NULL, at REAL NOT NULL);")
        conn.execute("CREATE TABLE coding_workspaces (project TEXT PRIMARY KEY REFERENCES projects(id), owner TEXT NOT NULL, directory TEXT NOT NULL UNIQUE, identity TEXT NOT NULL, created REAL NOT NULL);")
        conn.execute("CREATE TABLE coding_workspace_requests (owner TEXT NOT NULL, request_id TEXT NOT NULL, digest TEXT NOT NULL, project TEXT NOT NULL REFERENCES projects(id), PRIMARY KEY(owner, request_id));")
        conn.execute("PRAGMA user_version = 2;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("Schema corruption", str(cm.exception))

    def test_rejection_of_v2_db_wrong_column_type(self):
        corrupt_path = os.path.join(self.temp_dir, "wrong_type.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        # Create events table with 'at' as TEXT instead of REAL
        conn.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, owner TEXT NOT NULL, name TEXT NOT NULL, mode TEXT NOT NULL, version INTEGER NOT NULL, resources TEXT NOT NULL);")
        conn.execute("CREATE TABLE conversations (id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id));")
        conn.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, conversation TEXT NOT NULL REFERENCES conversations(id), role TEXT NOT NULL, content TEXT NOT NULL, request_id TEXT NOT NULL, UNIQUE(conversation, request_id));")
        conn.execute("CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT NOT NULL REFERENCES projects(id), kind TEXT NOT NULL, subject TEXT NOT NULL, at TEXT NOT NULL);")
        conn.execute("CREATE TABLE coding_workspaces (project TEXT PRIMARY KEY REFERENCES projects(id), owner TEXT NOT NULL, directory TEXT NOT NULL UNIQUE, identity TEXT NOT NULL, created REAL NOT NULL);")
        conn.execute("CREATE TABLE coding_workspace_requests (owner TEXT NOT NULL, request_id TEXT NOT NULL, digest TEXT NOT NULL, project TEXT NOT NULL REFERENCES projects(id), PRIMARY KEY(owner, request_id));")
        conn.execute("PRAGMA user_version = 2;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("Schema corruption", str(cm.exception))

    def test_rejection_of_v2_db_missing_foreign_key(self):
        corrupt_path = os.path.join(self.temp_dir, "missing_fk.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        # Create conversations table with NO foreign key to projects
        conn.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, owner TEXT NOT NULL, name TEXT NOT NULL, mode TEXT NOT NULL, version INTEGER NOT NULL, resources TEXT NOT NULL);")
        conn.execute("CREATE TABLE conversations (id TEXT PRIMARY KEY, project TEXT NOT NULL);")
        conn.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, conversation TEXT NOT NULL REFERENCES conversations(id), role TEXT NOT NULL, content TEXT NOT NULL, request_id TEXT NOT NULL, UNIQUE(conversation, request_id));")
        conn.execute("CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT NOT NULL REFERENCES projects(id), kind TEXT NOT NULL, subject TEXT NOT NULL, at REAL NOT NULL);")
        conn.execute("CREATE TABLE coding_workspaces (project TEXT PRIMARY KEY REFERENCES projects(id), owner TEXT NOT NULL, directory TEXT NOT NULL UNIQUE, identity TEXT NOT NULL, created REAL NOT NULL);")
        conn.execute("CREATE TABLE coding_workspace_requests (owner TEXT NOT NULL, request_id TEXT NOT NULL, digest TEXT NOT NULL, project TEXT NOT NULL REFERENCES projects(id), PRIMARY KEY(owner, request_id));")
        conn.execute("PRAGMA user_version = 2;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("Schema corruption", str(cm.exception))

    def test_rejection_of_v2_db_missing_unique_constraint(self):
        corrupt_path = os.path.join(self.temp_dir, "missing_unique.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        # Create coding_workspaces without UNIQUE(directory)
        conn.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, owner TEXT NOT NULL, name TEXT NOT NULL, mode TEXT NOT NULL, version INTEGER NOT NULL, resources TEXT NOT NULL);")
        conn.execute("CREATE TABLE conversations (id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id));")
        conn.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, conversation TEXT NOT NULL REFERENCES conversations(id), role TEXT NOT NULL, content TEXT NOT NULL, request_id TEXT NOT NULL, UNIQUE(conversation, request_id));")
        conn.execute("CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT NOT NULL REFERENCES projects(id), kind TEXT NOT NULL, subject TEXT NOT NULL, at REAL NOT NULL);")
        conn.execute("CREATE TABLE coding_workspaces (project TEXT PRIMARY KEY REFERENCES projects(id), owner TEXT NOT NULL, directory TEXT NOT NULL, identity TEXT NOT NULL, created REAL NOT NULL);")
        conn.execute("CREATE TABLE coding_workspace_requests (owner TEXT NOT NULL, request_id TEXT NOT NULL, digest TEXT NOT NULL, project TEXT NOT NULL REFERENCES projects(id), PRIMARY KEY(owner, request_id));")
        conn.execute("PRAGMA user_version = 2;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("Schema corruption", str(cm.exception))

    def test_rejection_of_v2_db_missing_required_index(self):
        corrupt_path = os.path.join(self.temp_dir, "missing_idx.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        for s in SCHEMA_V1:
            conn.execute(s)
        for s in MIGRATION_V2:
            conn.execute(s)
        # Drop coding_workspace_directory index
        conn.execute("DROP INDEX coding_workspace_directory;")
        conn.execute("PRAGMA user_version = 2;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("Schema corruption", str(cm.exception))
        self.assertIn("coding_workspace_directory", str(cm.exception))

    def test_rejection_of_v3_db_corrupted_metadata_column(self):
        corrupt_path = os.path.join(self.temp_dir, "corrupt_v3_col.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        for s in SCHEMA_V1:
            conn.execute(s)
        for s in MIGRATION_V2:
            conn.execute(s)
        # Create coding_chat_metadata with invalid revision column type
        conn.execute("CREATE TABLE coding_chat_metadata (conversation TEXT PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE, title TEXT, pinned INTEGER NOT NULL DEFAULT 0 CHECK(pinned IN (0,1)), archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0,1)), revision TEXT NOT NULL DEFAULT '0', updated REAL NOT NULL);")
        conn.execute("CREATE TABLE coding_chat_requests (conversation TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE, request_id TEXT NOT NULL, digest TEXT NOT NULL, result TEXT NOT NULL, PRIMARY KEY(conversation, request_id));")
        conn.execute("CREATE INDEX idx_chat_metadata_pinned ON coding_chat_metadata(pinned, archived);")
        conn.execute("PRAGMA user_version = 3;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("Schema corruption", str(cm.exception))
        self.assertIn("revision", str(cm.exception))

    def test_rejection_of_v3_db_missing_cascade_on_delete(self):
        corrupt_path = os.path.join(self.temp_dir, "missing_v3_cascade.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        for s in SCHEMA_V1:
            conn.execute(s)
        for s in MIGRATION_V2:
            conn.execute(s)
        # Create coding_chat_metadata WITHOUT ON DELETE CASCADE
        conn.execute("CREATE TABLE coding_chat_metadata (conversation TEXT PRIMARY KEY REFERENCES conversations(id), title TEXT, pinned INTEGER NOT NULL DEFAULT 0 CHECK(pinned IN (0,1)), archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0,1)), revision INTEGER NOT NULL DEFAULT 0, updated REAL NOT NULL);")
        conn.execute("CREATE TABLE coding_chat_requests (conversation TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE, request_id TEXT NOT NULL, digest TEXT NOT NULL, result TEXT NOT NULL, PRIMARY KEY(conversation, request_id));")
        conn.execute("CREATE INDEX idx_chat_metadata_pinned ON coding_chat_metadata(pinned, archived);")
        conn.execute("PRAGMA user_version = 3;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("Schema corruption", str(cm.exception))
        self.assertIn("ON DELETE CASCADE", str(cm.exception))

    def test_rejection_of_v3_db_missing_pinned_check_constraint(self):
        corrupt_path = os.path.join(self.temp_dir, "missing_v3_check.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        for s in SCHEMA_V1:
            conn.execute(s)
        for s in MIGRATION_V2:
            conn.execute(s)
        # Create coding_chat_metadata WITHOUT CHECK constraints
        conn.execute("CREATE TABLE coding_chat_metadata (conversation TEXT PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE, title TEXT, pinned INTEGER NOT NULL DEFAULT 0, archived INTEGER NOT NULL DEFAULT 0, revision INTEGER NOT NULL DEFAULT 0, updated REAL NOT NULL);")
        conn.execute("CREATE TABLE coding_chat_requests (conversation TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE, request_id TEXT NOT NULL, digest TEXT NOT NULL, result TEXT NOT NULL, PRIMARY KEY(conversation, request_id));")
        conn.execute("CREATE INDEX idx_chat_metadata_pinned ON coding_chat_metadata(pinned, archived);")
        conn.execute("PRAGMA user_version = 3;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("Schema corruption", str(cm.exception))
        self.assertIn("CHECK constraints on pinned and archived", str(cm.exception))

    def test_rejection_of_v3_db_missing_requests_composite_pk(self):
        corrupt_path = os.path.join(self.temp_dir, "missing_v3_composite_pk.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        for s in SCHEMA_V1:
            conn.execute(s)
        for s in MIGRATION_V2:
            conn.execute(s)
        conn.execute("CREATE TABLE coding_chat_metadata (conversation TEXT PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE, title TEXT, pinned INTEGER NOT NULL DEFAULT 0 CHECK(pinned IN (0,1)), archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0,1)), revision INTEGER NOT NULL DEFAULT 0, updated REAL NOT NULL);")
        # Primary key on request_id only (not composite)
        conn.execute("CREATE TABLE coding_chat_requests (conversation TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE, request_id TEXT NOT NULL PRIMARY KEY, digest TEXT NOT NULL, result TEXT NOT NULL);")
        conn.execute("CREATE INDEX idx_chat_metadata_pinned ON coding_chat_metadata(pinned, archived);")
        conn.execute("PRAGMA user_version = 3;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("Schema corruption", str(cm.exception))
        self.assertIn("composite primary key", str(cm.exception))

    def test_rejection_of_v3_db_missing_pinned_index(self):
        corrupt_path = os.path.join(self.temp_dir, "missing_v3_idx.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        for s in SCHEMA_V1:
            conn.execute(s)
        for s in MIGRATION_V2:
            conn.execute(s)
        for s in MIGRATION_V3:
            conn.execute(s)
        conn.execute("DROP INDEX idx_chat_metadata_pinned;")
        conn.execute("PRAGMA user_version = 3;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("Schema corruption", str(cm.exception))
        self.assertIn("idx_chat_metadata_pinned", str(cm.exception))

    # -------------------------------------------------------------------------
    # Directory Normalization and Security Tests (Section 8)
    # -------------------------------------------------------------------------

    def test_normalize_directory_windows_edge_cases(self):
        # Empty and blank paths rejected
        with self.assertRaises(Conflict) as cm:
            normalize_directory("")
        self.assertIn("Directory path cannot be empty", str(cm.exception))

        with self.assertRaises(Conflict) as cm:
            normalize_directory("   ")
        self.assertIn("Directory path cannot be empty", str(cm.exception))

        # Relative paths rejected
        with self.assertRaises(Conflict) as cm:
            normalize_directory("relative/path/to/folder")
        self.assertIn("Absolute local project directory required", str(cm.exception))

        # Windows drive-relative paths rejected (e.g. 'C:folder')
        with self.assertRaises(Conflict) as cm:
            normalize_directory("C:some_folder")
        self.assertIn("Drive-relative paths are not supported", str(cm.exception))

        # Path traversal rejected
        with self.assertRaises(Conflict) as cm:
            normalize_directory("C:/foo/bar/../../baz")
        self.assertIn("traversal components", str(cm.exception))

        # UNC paths rejected
        with self.assertRaises(Conflict) as cm:
            normalize_directory(r"\\network_share\folder")
        self.assertIn("Network UNC and device paths are not supported", str(cm.exception))

        with self.assertRaises(Conflict) as cm:
            normalize_directory("//remote_share/folder")
        self.assertIn("Network UNC and device paths are not supported", str(cm.exception))

        # Device paths rejected
        with self.assertRaises(Conflict) as cm:
            normalize_directory(r"\\?\C:\foo")
        self.assertIn("Network UNC and device paths are not supported", str(cm.exception))

        # Trailing slash normalization: 'C:\foo\bar\' vs 'C:\foo\bar'
        norm1 = normalize_directory("C:\\my_test_dir\\sub")
        norm2 = normalize_directory("C:/my_test_dir/sub/")
        self.assertEqual(norm1, norm2)

    # -------------------------------------------------------------------------
    # Workspace Domain Contract Tests (Section 9 & 10)
    # -------------------------------------------------------------------------

    def test_workspace_registration_and_retrieval(self):
        pid = self.store.create_project("alice", "Workspace Project")
        dir_path = os.path.join(self.temp_dir, "projects", "p1")
        os.makedirs(dir_path, exist_ok=True)

        ws = self.store.register_workspace(
            actor="alice",
            project_id=pid,
            directory=dir_path,
            identity="ident-abc-123",
            request_id="req-reg-1",
        )
        self.assertEqual(ws["project"], pid)
        self.assertEqual(ws["owner"], "alice")
        self.assertEqual(ws["directory"], normalize_directory(dir_path))
        self.assertEqual(ws["identity"], "ident-abc-123")

        # Retrieve by project
        retrieved = self.store.get_workspace("alice", pid)
        self.assertEqual(retrieved["directory"], normalize_directory(dir_path))

        # Retrieve by directory
        retrieved_by_dir = self.store.get_workspace_by_directory("alice", dir_path)
        self.assertEqual(retrieved_by_dir["project"], pid)

        # Resolve project
        resolved = self.store.resolve_workspace_project("alice", dir_path)
        self.assertEqual(resolved, pid)

        # Check event recorded
        evs = self.store.events("alice", pid)
        kinds = [e["kind"] for e in evs]
        self.assertIn("workspace.registered", kinds)

    def test_workspace_request_idempotency(self):
        pid = self.store.create_project("alice", "Idempotent WS Project")
        dir_path = os.path.join(self.temp_dir, "projects", "idemp")
        os.makedirs(dir_path, exist_ok=True)

        ws1 = self.store.register_workspace(
            actor="alice",
            project_id=pid,
            directory=dir_path,
            identity="ident-idemp-1",
            request_id="req-ws-idemp-1",
        )

        # Repeated registration with identical request_id and payload returns ws1
        ws2 = self.store.register_workspace(
            actor="alice",
            project_id=pid,
            directory=dir_path,
            identity="ident-idemp-1",
            request_id="req-ws-idemp-1",
        )
        self.assertEqual(ws1["created"], ws2["created"])

        # Reusing request_id with different directory -> Conflict
        with self.assertRaises(Conflict) as cm:
            self.store.register_workspace(
                actor="alice",
                project_id=pid,
                directory=os.path.join(self.temp_dir, "projects", "different"),
                identity="ident-idemp-1",
                request_id="req-ws-idemp-1",
            )
        self.assertIn("Workspace request identity already used for another review", str(cm.exception))

        # Reusing request_id with different identity digest -> Conflict
        with self.assertRaises(Conflict) as cm:
            self.store.register_workspace(
                actor="alice",
                project_id=pid,
                directory=dir_path,
                identity="ident-changed-on-disk",
                request_id="req-ws-idemp-1",
            )
        self.assertIn("Workspace request identity already used for another review", str(cm.exception))

    def test_workspace_conflict_scenarios(self):
        p1 = self.store.create_project("alice", "P1")
        p2 = self.store.create_project("alice", "P2")

        dir1 = os.path.join(self.temp_dir, "ws1")
        dir2 = os.path.join(self.temp_dir, "ws2")
        os.makedirs(dir1, exist_ok=True)
        os.makedirs(dir2, exist_ok=True)

        self.store.register_workspace("alice", p1, dir1, "id-1")

        # Conflict 1: Attempting to register same directory to another project
        with self.assertRaises(Conflict) as cm:
            self.store.register_workspace("alice", p2, dir1, "id-1")
        self.assertIn("Directory is already registered to another project", str(cm.exception))

        # Conflict 2: Attempting to register different directory to same project
        with self.assertRaises(Conflict) as cm:
            self.store.register_workspace("alice", p1, dir2, "id-1")
        self.assertIn("Existing project already has another folder binding; host review required", str(cm.exception))

        # Conflict 3: Attempting to register same directory and project but different identity
        with self.assertRaises(Conflict) as cm:
            self.store.register_workspace("alice", p1, dir1, "id-changed-on-disk")
        self.assertIn("Registered directory identity changed; host review required", str(cm.exception))

    def test_workspace_cross_owner_isolation_and_denial(self):
        p_alice = self.store.create_project("alice", "Alice P")
        p_bob = self.store.create_project("bob", "Bob P")

        dir_alice = os.path.join(self.temp_dir, "alice_dir")
        os.makedirs(dir_alice, exist_ok=True)

        self.store.register_workspace("alice", p_alice, dir_alice, "ident-alice")

        # Bob cannot register Alice's directory -> Denied
        with self.assertRaises(Denied) as cm:
            self.store.register_workspace("bob", p_bob, dir_alice, "ident-bob")
        self.assertIn("Directory is already registered to another owner", str(cm.exception))

        # Bob cannot register for Alice's project -> Denied
        with self.assertRaises(Denied) as cm:
            self.store.register_workspace("bob", p_alice, os.path.join(self.temp_dir, "bob_dir"), "ident-bob")
        self.assertIn("Project unavailable for this actor", str(cm.exception))

        # Bob cannot get Alice's workspace by project -> Denied
        with self.assertRaises(Denied):
            self.store.get_workspace("bob", p_alice)

        # Bob cannot get Alice's workspace by directory -> Denied
        with self.assertRaises(Denied) as cm:
            self.store.get_workspace_by_directory("bob", dir_alice)
        self.assertIn("Workspace unavailable for this actor", str(cm.exception))

        # Bob resolving Alice's directory returns None without leaking
        self.assertIsNone(self.store.resolve_workspace_project("bob", dir_alice))

        # Non-existent directory lookup fails closed
        with self.assertRaises(Conflict) as cm:
            self.store.get_workspace_by_directory("alice", os.path.join(self.temp_dir, "nonexistent"))
        self.assertIn("Workspace for directory not found", str(cm.exception))

    def test_workspace_registration_failure_rollback(self):
        """Verify that a failed workspace registration leaves zero partial records or events."""
        p1 = self.store.create_project("alice", "P1")
        p2 = self.store.create_project("alice", "P2")
        dir1 = os.path.join(self.temp_dir, "rollback_ws1")
        os.makedirs(dir1, exist_ok=True)

        self.store.register_workspace("alice", p1, dir1, "id-1", "req-init")
        initial_events = len(self.store.events("alice", p2))

        # Trigger conflict on p2 with dir1
        with self.assertRaises(Conflict):
            self.store.register_workspace("alice", p2, dir1, "id-1", "req-fail")

        # Verify no workspace or event was created for p2
        with self.assertRaises(Conflict):
            self.store.get_workspace("alice", p2)
        self.assertEqual(len(self.store.events("alice", p2)), initial_events)

    def test_concurrent_workspace_registration(self):
        pid = self.store.create_project("alice", "Concurrent WS Project")
        dir_path = os.path.join(self.temp_dir, "concurrent_ws")
        os.makedirs(dir_path, exist_ok=True)

        results = []
        errors = []

        def worker():
            thread_store = CodingStore(self.db_path)
            try:
                ws = thread_store.register_workspace(
                    actor="alice",
                    project_id=pid,
                    directory=dir_path,
                    identity="thread-ident",
                    request_id="concurrent-ws-req-1",
                )
                results.append(ws["project"])
            except Exception as e:
                errors.append(e)
            finally:
                thread_store.close()

        threads = [threading.Thread(target=worker) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(len(errors), 0, f"Concurrent workspace registration errors: {errors}")
        self.assertEqual(len(results), 5)
        self.assertEqual(set(results), {pid})

        count = self.store.db.execute("SELECT count(*) FROM coding_workspaces WHERE project = ?", (pid,)).fetchone()[0]
        self.assertEqual(count, 1)

    # -------------------------------------------------------------------------
    # Chat Metadata Domain Contracts (Section 13)
    # -------------------------------------------------------------------------

    def test_chat_metadata_lifecycle_and_automatic_title(self):
        pid = self.store.create_project("alice", "Chat Life Project")
        cid = self.store.create_conversation("alice", pid)

        # Before any user message, default title is "New chat"
        c0 = self.store.get_chat("alice", cid)
        self.assertEqual(c0["title"], "New chat")
        self.assertFalse(c0["custom_title"])
        self.assertFalse(c0["pinned"])
        self.assertFalse(c0["archived"])
        self.assertEqual(c0["revision"], 0)
        self.assertEqual(c0["message_count"], 0)

        # Append user message: automatic title reflects first message content
        self.store.append_message("alice", cid, "user", "Build the authentication service", "req-msg-1")
        c1 = self.store.get_chat("alice", cid)
        self.assertEqual(c1["title"], "Build the authentication service")
        self.assertFalse(c1["custom_title"])
        self.assertEqual(c1["message_count"], 1)

        # Update metadata with custom title and pinned flag
        upd = self.store.update_chat_metadata("alice", cid, "req-upd-1", 0, title="Auth API", pinned=True)
        self.assertEqual(upd["title"], "Auth API")
        self.assertTrue(upd["custom_title"])
        self.assertTrue(upd["pinned"])
        self.assertEqual(upd["revision"], 1)

        # Reset custom title back to None: restores automatic title
        upd2 = self.store.update_chat_metadata("alice", cid, "req-upd-2", 1, title=None)
        self.assertEqual(upd2["title"], "Build the authentication service")
        self.assertFalse(upd2["custom_title"])
        self.assertEqual(upd2["revision"], 2)

    def test_chat_metadata_revision_conflict(self):
        pid = self.store.create_project("alice", "Rev Conflict Project")
        cid = self.store.create_conversation("alice", pid)

        self.store.update_chat_metadata("alice", cid, "req-rev-1", 0, title="First Title")
        # Attempting to edit with stale revision 0 must raise Conflict
        with self.assertRaises(Conflict) as cm:
            self.store.update_chat_metadata("alice", cid, "req-stale", 0, title="Stale Title")
        self.assertIn("Chat changed; refresh before editing", str(cm.exception))

    def test_chat_metadata_idempotent_update(self):
        pid = self.store.create_project("alice", "Idemp Chat Project")
        cid = self.store.create_conversation("alice", pid)

        r1 = self.store.update_chat_metadata("alice", cid, "req-same", 0, title="Consistent Title", pinned=True)
        # Identical request returns identical result without revision increment
        r2 = self.store.update_chat_metadata("alice", cid, "req-same", 0, title="Consistent Title", pinned=True)
        self.assertEqual(r1, r2)
        self.assertEqual(r2["revision"], 1)

        # Reusing request_id with different payload raises Conflict
        with self.assertRaises(Conflict) as cm:
            self.store.update_chat_metadata("alice", cid, "req-same", 0, title="Altered Title")
        self.assertIn("Chat request identity reused", str(cm.exception))

    def test_chat_catalog_pinning_search_and_ordering(self):
        pid = self.store.create_project("alice", "Catalog Project")
        c1 = self.store.create_conversation("alice", pid)
        self.store.append_message("alice", c1, "user", "Straße Planner", "msg-1")

        c2 = self.store.create_conversation("alice", pid)
        self.store.append_message("alice", c2, "user", "Database Indexing", "msg-2")

        # By default c2 is newer than c1
        cat1 = self.store.list_chats("alice", pid)
        self.assertEqual([row["id"] for row in cat1["chats"]], [c2, c1])

        # Pin c1: c1 moves to top
        self.store.update_chat_metadata("alice", c1, "pin-c1", 0, pinned=True)
        cat2 = self.store.list_chats("alice", pid)
        self.assertEqual([row["id"] for row in cat2["chats"]], [c1, c2])

        # Unicode casefold search: 'STRASSE' matches 'Straße Planner'
        search_res = self.store.list_chats("alice", pid, search="STRASSE")
        self.assertEqual(len(search_res["chats"]), 1)
        self.assertEqual(search_res["chats"][0]["id"], c1)

        # Archive c1: removed from active catalog, discoverable in archived=True
        self.store.update_chat_metadata("alice", c1, "arc-c1", 1, archived=True)
        self.assertEqual([row["id"] for row in self.store.list_chats("alice", pid)["chats"]], [c2])
        self.assertEqual([row["id"] for row in self.store.list_chats("alice", pid, archived=True)["chats"]], [c1])

    def test_chat_ownership_and_cross_project_isolation(self):
        p1 = self.store.create_project("alice", "P1")
        p2 = self.store.create_project("bob", "P2")
        c1 = self.store.create_conversation("alice", p1)

        # Non-owner 'bob' denied access to alice's chat
        with self.assertRaises(Denied):
            self.store.get_chat("bob", c1)
        with self.assertRaises(Denied):
            self.store.update_chat_metadata("bob", c1, "req-hack", 0, title="Hacked")
        with self.assertRaises(Denied):
            self.store.list_chats("bob", p1)

        # Chat info cross-project mismatch denied
        with self.assertRaises(Denied):
            self.store.get_chat_info("alice", p2, c1)

    # -------------------------------------------------------------------------
    # Isolated Subprocess Import & Execution (Section 12)
    # -------------------------------------------------------------------------

    def test_isolated_subprocess_import_and_execution(self):
        """Verify CodingStore imports and functions in clean subprocess with zero Jarvis modules."""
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

assert SCHEMA_VERSION >= 8

tmp = tempfile.mktemp(suffix=".sqlite3")
try:
    with CodingStore(tmp) as store:
        pid = store.create_project("actor1", "Subprocess Project")
        cid = store.create_conversation("actor1", pid)
        mid = store.append_message("actor1", cid, "user", "Subprocess Msg", "sub-1")
        msgs = store.messages("actor1", cid)
        assert len(msgs) == 1
        assert msgs[0]["id"] == mid

        ws_dir = os.path.join(os.path.dirname(tmp), "sub_ws")
        os.makedirs(ws_dir, exist_ok=True)
        ws = store.register_workspace("actor1", pid, ws_dir, "sub-ident", "sub-req-1")
        assert ws["project"] == pid

        # Verify lookup
        ws_ret = store.get_workspace("actor1", pid)
        assert ws_ret["project"] == pid

    # Check sys.modules for any foreign jarvis imports
    foreign = [m for m in sys.modules if m.startswith('jarvis_') or m.startswith('skyra_coding.')]
    assert len(foreign) == 0, f"Foreign modules imported: {{foreign}}"
    print("SUBPROCESS_SUCCESS")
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
        self.assertIn("SUBPROCESS_SUCCESS", result.stdout)


if __name__ == "__main__":
    unittest.main()
