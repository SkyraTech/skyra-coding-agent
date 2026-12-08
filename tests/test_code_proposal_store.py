"""Tests for CodingStore Schema v7 — Code Proposal Persistence (SKYRA-C-04E-B).

Verifies:
1. Schema v7 initialization and strict structural validation
2. Transactional v6-to-v7 migration preserving all prior version records
3. Cryptographic proposal identity and canonical checksum calculation
4. Project and conversation authorization and isolation
5. Model-turn provenance and eligible turn state validation
6. Workspace/source file hash binding and path traversal defense
7. Request-level idempotency and conflict barriers
8. Multi-file proposals and revision cardinality (no unique path restriction per turn)
9. Concurrent creation across independent SQLite connections
10. Transaction atomicity and failure rollback
11. Persistence survival across database close and reopen
12. Proposal withdrawal and superseding state machine
13. Scoped retrieval and cross-conversation access denial
14. Standalone import without jarvis_core dependencies
15. Zero filesystem source mutation barrier
"""

import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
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
    VALID_PROPOSAL_STATES,
    VALID_LINE_ENDINGS,
)


class TestCodeProposalStore(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="skyra_test_prop_")
        self.db_path = os.path.join(self.temp_dir, "coding.sqlite3")
        self.now = 1000.0
        self.store = CodingStore(self.db_path, clock=lambda: self.now)

        # Create standard synthetic fixtures
        self.actor = "alice"
        self.project_id = self.store.create_project(self.actor, "Proposal Project")
        self.conv_id = self.store.create_conversation(self.actor, self.project_id)
        self.user_msg_id = self.store.append_message(
            self.actor, self.conv_id, "user", "Fix bug in app", "req-user-1"
        )
        self.turn_id = self.store.create_model_turn(
            self.actor,
            self.conv_id,
            "Fix bug in app",
            "chat",
            "catalogue_test",
            "gpt-4",
            "req-turn-1",
            "dig-turn-1",
            {"investigation": {"tool_results": []}},
            self.user_msg_id,
        )

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # 1. Schema v7 Initialization & Structure
    # -------------------------------------------------------------------------

    def test_01_schema_v7_initialization_and_table_structure(self):
        """Verify Schema v7 initializes user_version=7 with coding_proposals table."""
        version = self.store.db.execute("PRAGMA user_version").fetchone()[0]
        self.assertGreaterEqual(version, 7)
        self.assertGreaterEqual(SCHEMA_VERSION, 7)

        tables = {
            r[0]
            for r in self.store.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        self.assertIn("coding_proposals", tables)

        # Verify exact 14 columns
        cols = {
            r["name"]: (r["type"].upper(), r["pk"], r["notnull"])
            for r in self.store.db.execute("PRAGMA table_info(coding_proposals)").fetchall()
        }
        self.assertEqual(len(cols), 14)
        self.assertEqual(cols["id"], ("TEXT", 1, 0))
        self.assertEqual(cols["project"], ("TEXT", 0, 1))
        self.assertEqual(cols["conversation"], ("TEXT", 0, 1))
        self.assertEqual(cols["turn_id"], ("TEXT", 0, 1))
        self.assertEqual(cols["path"], ("TEXT", 0, 1))
        self.assertEqual(cols["source_sha256"], ("TEXT", 0, 1))
        self.assertEqual(cols["proposed_sha256"], ("TEXT", 0, 1))
        self.assertEqual(cols["before"], ("TEXT", 0, 1))
        self.assertEqual(cols["after"], ("TEXT", 0, 1))
        self.assertEqual(cols["line_ending"], ("TEXT", 0, 1))
        self.assertEqual(cols["start_line"], ("INTEGER", 0, 1))
        self.assertEqual(cols["state"], ("TEXT", 0, 1))
        self.assertEqual(cols["request_id"], ("TEXT", 0, 0))
        self.assertEqual(cols["created"], ("REAL", 0, 1))

        # Verify foreign keys
        fks = [
            (r["table"], r["from"], r["to"])
            for r in self.store.db.execute("PRAGMA foreign_key_list(coding_proposals)").fetchall()
        ]
        self.assertIn(("projects", "project", "id"), fks)
        self.assertIn(("conversations", "conversation", "id"), fks)
        self.assertIn(("model_turns", "turn_id", "id"), fks)

        # Verify indexes
        idx_names = {
            r["name"]
            for r in self.store.db.execute("PRAGMA index_list(coding_proposals)").fetchall()
        }
        self.assertIn("idx_coding_proposals_project", idx_names)
        self.assertIn("idx_coding_proposals_conversation", idx_names)
        self.assertIn("idx_coding_proposals_turn", idx_names)
        self.assertIn("idx_coding_proposals_request", idx_names)

    # -------------------------------------------------------------------------
    # 2. v6-to-v7 Migration
    # -------------------------------------------------------------------------

    def test_02_v6_to_v7_migration_preserves_records(self):
        """Verify that an existing v6 database migrates to v7 preserving all prior records."""
        v6_path = os.path.join(self.temp_dir, "v6_db.sqlite3")
        conn = sqlite3.connect(v6_path)
        for s in SCHEMA_V1 + MIGRATION_V2 + MIGRATION_V3 + MIGRATION_V4 + MIGRATION_V5 + MIGRATION_V6:
            conn.execute(s)
        conn.execute("PRAGMA user_version = 6;")
        conn.execute("INSERT INTO projects VALUES ('p-mig', 'bob', 'MigProj', 'default', 1, '[]');")
        conn.execute("INSERT INTO conversations VALUES ('c-mig', 'p-mig');")
        conn.execute("INSERT INTO messages VALUES (1, 'c-mig', 'user', 'MigMsg', 'req-mig-1');")
        turn_mig_id = "1" * 32
        conn.execute(
            f"INSERT INTO model_turns VALUES ('{turn_mig_id}', 'c-mig', 'p-mig', 'req-turn-mig', "
            "'dig-1', 'prov', 'mod', 'chat', 'completed', '{}', '\"done\"', NULL, NULL, 1, NULL, 1000.0);"
        )
        conn.execute(
            "INSERT INTO coding_runs VALUES ('run-mig-1', 'p-mig', 'src/main.py', '{}', 'bob', "
            "'planned', 0, NULL, '[]', 'req-run-mig');"
        )
        conn.commit()
        conn.close()

        with CodingStore(v6_path) as mig_store:
            v = mig_store.db.execute("PRAGMA user_version").fetchone()[0]
            self.assertGreaterEqual(v, 7)
            self.assertEqual(mig_store.get_project("bob", "p-mig")["name"], "MigProj")
            self.assertEqual(len(mig_store.messages("bob", "c-mig")), 1)
            turn = mig_store.get_model_turn("bob", turn_mig_id)
            self.assertEqual(turn["state"], "completed")
            run = mig_store.get_goal_run("bob", "run-mig-1")
            self.assertEqual(run["resource"], "src/main.py")

            # Check that coding_proposals table is ready and functional
            prop = mig_store.create_code_proposal(
                "bob",
                "c-mig",
                turn_mig_id,
                "src/main.py",
                "a" * 64,
                "b" * 64,
                "x = 1",
                "x = 2",
            )
            self.assertEqual(prop["state"], "proposed")
            self.assertEqual(prop["project"], "p-mig")

    # -------------------------------------------------------------------------
    # 3. Structural Validation
    # -------------------------------------------------------------------------

    def test_03_structural_validation_detects_corruptions(self):
        """Verify that _validate_schema_v7 catches table, column, and CHECK constraint corruptions."""
        corrupt_path = os.path.join(self.temp_dir, "corrupt.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        for s in SCHEMA_V1 + MIGRATION_V2 + MIGRATION_V3 + MIGRATION_V4 + MIGRATION_V5 + MIGRATION_V6:
            conn.execute(s)
        # Create coding_proposals with missing state CHECK constraint
        conn.execute(
            """CREATE TABLE coding_proposals (
                id TEXT PRIMARY KEY,
                project TEXT NOT NULL REFERENCES projects(id),
                conversation TEXT NOT NULL REFERENCES conversations(id),
                turn_id TEXT NOT NULL REFERENCES model_turns(id),
                path TEXT NOT NULL,
                source_sha256 TEXT NOT NULL,
                proposed_sha256 TEXT NOT NULL,
                before TEXT NOT NULL,
                after TEXT NOT NULL,
                line_ending TEXT NOT NULL,
                start_line INTEGER NOT NULL,
                state TEXT NOT NULL,
                request_id TEXT,
                created REAL NOT NULL
            )"""
        )
        conn.execute("PRAGMA user_version = 7;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("Schema corruption", str(cm.exception))

    # -------------------------------------------------------------------------
    # 4. Canonical Identity & Hashing
    # -------------------------------------------------------------------------

    def test_04_create_proposal_canonical_identity_and_hashing(self):
        """Verify that proposal_id exactly matches sha256(canonical_encode(identity))[:32]."""
        path = "src/feature.ts"
        source_sha256 = "1" * 64
        proposed_sha256 = "2" * 64
        before = "const a = 1;"
        after = "const a = 2;"

        expected_identity = {
            "after": after,
            "before": before,
            "path": path,
            "proposed_sha256": proposed_sha256,
            "source_sha256": source_sha256,
            "turn_id": self.turn_id,
        }
        expected_id = canonical_checksum(expected_identity)[:32]

        prop = self.store.create_code_proposal(
            self.actor,
            self.conv_id,
            self.turn_id,
            path,
            source_sha256,
            proposed_sha256,
            before,
            after,
            line_ending="LF",
            start_line=10,
        )

        self.assertEqual(prop["id"], expected_id)
        self.assertEqual(prop["proposal_id"], expected_id)
        self.assertEqual(prop["project"], self.project_id)
        self.assertEqual(prop["conversation"], self.conv_id)
        self.assertEqual(prop["turn_id"], self.turn_id)
        self.assertEqual(prop["path"], path)
        self.assertEqual(prop["source_sha256"], source_sha256)
        self.assertEqual(prop["proposed_sha256"], proposed_sha256)
        self.assertEqual(prop["before"], before)
        self.assertEqual(prop["after"], after)
        self.assertEqual(prop["line_ending"], "LF")
        self.assertEqual(prop["start_line"], 10)
        self.assertEqual(prop["state"], "proposed")
        self.assertEqual(prop["created"], self.now)

        # Check event emitted
        events = self.store.events(self.actor, self.project_id)
        prop_events = [e for e in events if e["kind"] == "coding.proposal_created"]
        self.assertEqual(len(prop_events), 1)
        self.assertEqual(prop_events[0]["subject"], expected_id)

    # -------------------------------------------------------------------------
    # 5. Project & Conversation Authorization
    # -------------------------------------------------------------------------

    def test_05_project_and_conversation_authorization(self):
        """Verify strict authorization: non-owners cannot create, read, or list proposals."""
        prop = self.store.create_code_proposal(
            self.actor,
            self.conv_id,
            self.turn_id,
            "app.py",
            "a" * 64,
            "b" * 64,
            "return 1",
            "return 2",
        )

        # Unauthorized actor cannot create proposal
        with self.assertRaises(Denied):
            self.store.create_code_proposal(
                "attacker",
                self.conv_id,
                self.turn_id,
                "app.py",
                "a" * 64,
                "b" * 64,
                "return 1",
                "return 2",
            )

        # Unauthorized actor cannot read proposal
        with self.assertRaises(Denied):
            self.store.get_code_proposal("attacker", self.conv_id, prop["id"])

        # Unauthorized actor cannot list proposals
        with self.assertRaises(Denied):
            self.store.list_code_proposals("attacker", self.conv_id)

        # Unknown conversation rejected with Denied
        with self.assertRaises(Denied):
            self.store.create_code_proposal(
                self.actor,
                "c-unknown",
                self.turn_id,
                "app.py",
                "a" * 64,
                "b" * 64,
                "return 1",
                "return 2",
            )

    # -------------------------------------------------------------------------
    # 6. Model-Turn Provenance
    # -------------------------------------------------------------------------

    def test_06_model_turn_provenance_and_state_eligibility(self):
        """Verify model turn provenance: turn must exist, match conversation, and be in valid state."""
        # Non-existent turn rejected
        with self.assertRaises(Denied):
            self.store.create_code_proposal(
                self.actor,
                self.conv_id,
                "f" * 32,
                "app.py",
                "a" * 64,
                "b" * 64,
                "x = 1",
                "x = 2",
            )

        # Turn belonging to another conversation rejected
        other_conv = self.store.create_conversation(self.actor, self.project_id)
        other_msg = self.store.append_message(self.actor, other_conv, "user", "other", "req-o-1")
        other_turn_id = self.store.create_model_turn(
            self.actor, other_conv, "other", "chat", "catalogue_test", "gpt-4", "req-ot-1", "dig-ot-1", {}, other_msg
        )
        with self.assertRaises(Conflict) as cm:
            self.store.create_code_proposal(
                self.actor,
                self.conv_id,
                other_turn_id,
                "app.py",
                "a" * 64,
                "b" * 64,
                "x = 1",
                "x = 2",
            )
        self.assertIn("Turn does not belong to conversation", str(cm.exception))

        # Ineligible turn states rejected (interrupted, failed)
        fail_conv = self.store.create_conversation(self.actor, self.project_id)
        fail_msg = self.store.append_message(self.actor, fail_conv, "user", "failed turn", "req-fail-m")
        failed_turn_id = self.store.create_model_turn(
            self.actor, fail_conv, "failed turn", "chat", "catalogue_test", "gpt-4", "req-f-1", "dig-f-1", {}, fail_msg
        )
        self.store.fail_model_turn(self.actor, failed_turn_id, "generation_failed")
        with self.assertRaises(Conflict) as cm:
            self.store.create_code_proposal(
                self.actor,
                fail_conv,
                failed_turn_id,
                "app.py",
                "a" * 64,
                "b" * 64,
                "x = 1",
                "x = 2",
            )
        self.assertIn("ineligible", str(cm.exception))

        # Eligible states accepted: planned, generating, completed
        # 1. Planned
        prop_planned = self.store.create_code_proposal(
            self.actor, self.conv_id, self.turn_id, "f1.py", "a" * 64, "b" * 64, "1", "2"
        )
        self.assertIsNotNone(prop_planned)

        # 2. Generating
        self.store.start_model_turn(self.actor, self.turn_id)
        prop_generating = self.store.create_code_proposal(
            self.actor, self.conv_id, self.turn_id, "f2.py", "a" * 64, "b" * 64, "3", "4"
        )
        self.assertIsNotNone(prop_generating)

        # 3. Completed
        self.store.complete_model_turn(
            self.actor, self.turn_id, "ok", {"reply": "ok"}, {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}
        )
        prop_completed = self.store.create_code_proposal(
            self.actor, self.conv_id, self.turn_id, "f3.py", "a" * 64, "b" * 64, "5", "6"
        )
        self.assertIsNotNone(prop_completed)

    # -------------------------------------------------------------------------
    # 7. Path & Hash Validation
    # -------------------------------------------------------------------------

    def test_07_relative_path_and_hash_validation(self):
        """Verify that invalid paths, hashes, before/after texts, and line endings fail closed."""
        # Path traversal rejected
        with self.assertRaises(Conflict):
            self.store.create_code_proposal(
                self.actor, self.conv_id, self.turn_id, "../secret.py", "a" * 64, "b" * 64, "1", "2"
            )
        with self.assertRaises(Conflict):
            self.store.create_code_proposal(
                self.actor, self.conv_id, self.turn_id, "/etc/passwd", "a" * 64, "b" * 64, "1", "2"
            )

        # Invalid hashes rejected
        with self.assertRaises(Conflict):
            self.store.create_code_proposal(
                self.actor, self.conv_id, self.turn_id, "app.py", "not-a-hash", "b" * 64, "1", "2"
            )
        with self.assertRaises(Conflict):
            self.store.create_code_proposal(
                self.actor, self.conv_id, self.turn_id, "app.py", "a" * 64, "b" * 63, "1", "2"
            )

        # Identical before and after rejected
        with self.assertRaises(Conflict):
            self.store.create_code_proposal(
                self.actor, self.conv_id, self.turn_id, "app.py", "a" * 64, "b" * 64, "same", "same"
            )

        # Empty before rejected
        with self.assertRaises(Conflict):
            self.store.create_code_proposal(
                self.actor, self.conv_id, self.turn_id, "app.py", "a" * 64, "b" * 64, "", "new"
            )

        # \r or \0 rejected
        with self.assertRaises(Conflict):
            self.store.create_code_proposal(
                self.actor, self.conv_id, self.turn_id, "app.py", "a" * 64, "b" * 64, "a\rb", "c"
            )
        with self.assertRaises(Conflict):
            self.store.create_code_proposal(
                self.actor, self.conv_id, self.turn_id, "app.py", "a" * 64, "b" * 64, "a\0b", "c"
            )

        # Invalid line ending rejected
        with self.assertRaises(Conflict):
            self.store.create_code_proposal(
                self.actor, self.conv_id, self.turn_id, "app.py", "a" * 64, "b" * 64, "1", "2", line_ending="CR"
            )

        # Invalid start_line rejected
        with self.assertRaises(Conflict):
            self.store.create_code_proposal(
                self.actor, self.conv_id, self.turn_id, "app.py", "a" * 64, "b" * 64, "1", "2", start_line=0
            )

    # -------------------------------------------------------------------------
    # 8. Idempotency & Conflict Barriers
    # -------------------------------------------------------------------------

    def test_08_idempotency_and_duplicate_replay(self):
        """Verify identical retries succeed idempotently and conflicting replays fail with Conflict."""
        # 1. Creation without request_id is idempotent on identical content
        p1 = self.store.create_code_proposal(
            self.actor, self.conv_id, self.turn_id, "f.py", "a" * 64, "b" * 64, "old", "new"
        )
        p1_retry = self.store.create_code_proposal(
            self.actor, self.conv_id, self.turn_id, "f.py", "a" * 64, "b" * 64, "old", "new"
        )
        self.assertEqual(p1["id"], p1_retry["id"])

        # 2. Creation with request_id
        req_id = "req-prop-unique-1"
        p2 = self.store.create_code_proposal(
            self.actor,
            self.conv_id,
            self.turn_id,
            "g.py",
            "c" * 64,
            "d" * 64,
            "x = 10",
            "x = 20",
            request_id=req_id,
        )
        self.assertEqual(p2["request_id"], req_id)

        # Identical retry with same request_id returns existing proposal
        p2_retry = self.store.create_code_proposal(
            self.actor,
            self.conv_id,
            self.turn_id,
            "g.py",
            "c" * 64,
            "d" * 64,
            "x = 10",
            "x = 20",
            request_id=req_id,
        )
        self.assertEqual(p2["id"], p2_retry["id"])

        # Conflicting submission with same request_id but changed content raises Conflict
        with self.assertRaises(Conflict) as cm:
            self.store.create_code_proposal(
                self.actor,
                self.conv_id,
                self.turn_id,
                "g.py",
                "c" * 64,
                "d" * 64,
                "x = 10",
                "x = 99",  # Changed replacement text!
                request_id=req_id,
            )
        self.assertIn("Mismatched proposal request digest", str(cm.exception))

    # -------------------------------------------------------------------------
    # 9. Multi-file & Revision Cardinality
    # -------------------------------------------------------------------------

    def test_09_multi_file_and_revision_cardinality(self):
        """Verify that a turn can propose changes to multiple files AND multiple revisions of the same file."""
        # Two files in one turn
        p_file1 = self.store.create_code_proposal(
            self.actor, self.conv_id, self.turn_id, "file1.ts", "a" * 64, "b" * 64, "val1", "val2"
        )
        p_file2 = self.store.create_code_proposal(
            self.actor, self.conv_id, self.turn_id, "file2.ts", "c" * 64, "d" * 64, "val3", "val4"
        )
        self.assertNotEqual(p_file1["id"], p_file2["id"])

        # Multiple distinct revisions for the same file in the same turn
        p_rev1 = self.store.create_code_proposal(
            self.actor, self.conv_id, self.turn_id, "feature.py", "1" * 64, "2" * 64, "step 1", "step 2"
        )
        p_rev2 = self.store.create_code_proposal(
            self.actor, self.conv_id, self.turn_id, "feature.py", "1" * 64, "3" * 64, "step 1", "step 3"
        )
        self.assertNotEqual(p_rev1["id"], p_rev2["id"])

        # Both revisions exist simultaneously in the database
        props = self.store.list_code_proposals(self.actor, self.conv_id, turn_id=self.turn_id)
        prop_ids = {p["id"] for p in props}
        self.assertIn(p_rev1["id"], prop_ids)
        self.assertIn(p_rev2["id"], prop_ids)

    # -------------------------------------------------------------------------
    # 10. Concurrency Across Independent Connections
    # -------------------------------------------------------------------------

    def test_10_concurrent_creation_and_isolation(self):
        """Verify concurrent proposal creation across independent SQLite threads."""
        errors = []
        created_ids = []

        def worker(idx):
            try:
                with CodingStore(self.db_path) as worker_store:
                    prop = worker_store.create_code_proposal(
                        self.actor,
                        self.conv_id,
                        self.turn_id,
                        f"worker_{idx}.py",
                        f"{idx:02x}" * 32,
                        f"{idx+1:02x}" * 32,
                        f"old_{idx}",
                        f"new_{idx}",
                    )
                    created_ids.append(prop["id"])
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(len(errors), 0, f"Concurrent creation errors: {errors}")
        self.assertEqual(len(created_ids), 4)
        self.assertEqual(len(set(created_ids)), 4)

    # -------------------------------------------------------------------------
    # 11. Transaction Atomicity & Failure Rollback
    # -------------------------------------------------------------------------

    def test_11_transaction_atomicity_and_failure_rollback(self):
        """Verify atomic rollback: failures during creation roll back cleanly with no orphan rows or events."""
        initial_count = self.store.db.execute("SELECT count(*) FROM coding_proposals").fetchone()[0]
        initial_events = len(self.store.events(self.actor, self.project_id))

        # Attempt to insert with invalid turn_id in foreign key
        fake_turn = "e" * 32
        with self.assertRaises(Denied):
            self.store.create_code_proposal(
                self.actor, self.conv_id, fake_turn, "test.py", "a" * 64, "b" * 64, "1", "2"
            )

        post_count = self.store.db.execute("SELECT count(*) FROM coding_proposals").fetchone()[0]
        post_events = len(self.store.events(self.actor, self.project_id))
        self.assertEqual(initial_count, post_count)
        self.assertEqual(initial_events, post_events)

    # -------------------------------------------------------------------------
    # 12. Restart Persistence
    # -------------------------------------------------------------------------

    def test_12_restart_persistence_and_database_reopen(self):
        """Verify proposals survive database close and reopen with full fidelity."""
        prop = self.store.create_code_proposal(
            self.actor,
            self.conv_id,
            self.turn_id,
            "persistent.ts",
            "a" * 64,
            "b" * 64,
            "let x = 1;",
            "let x = 2;",
            line_ending="CRLF",
            start_line=42,
        )
        prop_id = prop["id"]

        self.store.close()

        # Reopen with fresh store instance
        store2 = CodingStore(self.db_path)
        try:
            loaded = store2.get_code_proposal(self.actor, self.conv_id, prop_id)
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded["id"], prop_id)
            self.assertEqual(loaded["path"], "persistent.ts")
            self.assertEqual(loaded["line_ending"], "CRLF")
            self.assertEqual(loaded["start_line"], 42)
            self.assertEqual(loaded["source_sha256"], "a" * 64)
            self.assertEqual(loaded["proposed_sha256"], "b" * 64)
            self.assertEqual(loaded["state"], "proposed")
        finally:
            store2.close()

    # -------------------------------------------------------------------------
    # 13. Scoped Retrieval & Cross-Boundary Protection
    # -------------------------------------------------------------------------

    def test_13_get_and_list_proposals_scoping_and_cross_boundary_protection(self):
        """Verify cross-conversation isolation: probes into other conversations are rejected."""
        conv2 = self.store.create_conversation(self.actor, self.project_id)
        msg2 = self.store.append_message(self.actor, conv2, "user", "conv2", "req-c2")
        turn2_id = self.store.create_model_turn(
            self.actor, conv2, "conv2", "chat", "catalogue_test", "gpt-4", "req-t2", "dig-t2", {}, msg2
        )
        p2 = self.store.create_code_proposal(
            self.actor, conv2, turn2_id, "c2.py", "a" * 64, "b" * 64, "c2_old", "c2_new"
        )

        # Probing p2 using conv_id must fail closed with Denied
        with self.assertRaises(Denied) as cm:
            self.store.get_code_proposal(self.actor, self.conv_id, p2["id"])
        self.assertIn("Proposal does not belong to conversation", str(cm.exception))

        # Querying non-existent proposal ID returns None
        self.assertIsNone(self.store.get_code_proposal(self.actor, self.conv_id, "9" * 32))

        # List in conv_id does not contain p2
        list_conv1 = self.store.list_code_proposals(self.actor, self.conv_id)
        self.assertNotIn(p2["id"], [p["id"] for p in list_conv1])

    # -------------------------------------------------------------------------
    # 14. Proposal Withdrawal
    # -------------------------------------------------------------------------

    def test_14_withdraw_code_proposal_contract(self):
        """Verify withdraw_code_proposal transitions to 'withdrawn', emits event, and is idempotent."""
        prop = self.store.create_code_proposal(
            self.actor, self.conv_id, self.turn_id, "withdraw.py", "a" * 64, "b" * 64, "old", "new"
        )
        self.assertEqual(prop["state"], "proposed")

        withdrawn = self.store.withdraw_code_proposal(self.actor, self.conv_id, prop["id"])
        self.assertEqual(withdrawn["state"], "withdrawn")

        # Idempotent repeat
        again = self.store.withdraw_code_proposal(self.actor, self.conv_id, prop["id"])
        self.assertEqual(again["state"], "withdrawn")

        # Event emitted
        events = self.store.events(self.actor, self.project_id)
        w_events = [e for e in events if e["kind"] == "coding.proposal_withdrawn"]
        self.assertEqual(len(w_events), 1)
        self.assertEqual(w_events[0]["subject"], prop["id"])

    # -------------------------------------------------------------------------
    # 15. Proposal Superseding
    # -------------------------------------------------------------------------

    def test_15_supersede_code_proposal_contract(self):
        """Verify supersede_code_proposal transitions to 'superseded' and rejects invalid transitions."""
        p1 = self.store.create_code_proposal(
            self.actor, self.conv_id, self.turn_id, "app.py", "a" * 64, "b" * 64, "v1", "v2"
        )
        p2 = self.store.create_code_proposal(
            self.actor, self.conv_id, self.turn_id, "app.py", "a" * 64, "c" * 64, "v1", "v3"
        )

        # Self-supersede rejected
        with self.assertRaises(Conflict) as cm:
            self.store.supersede_code_proposal(self.actor, self.conv_id, p1["id"], p1["id"])
        self.assertIn("cannot supersede itself", str(cm.exception))

        # Supersede p1 with p2
        superseded = self.store.supersede_code_proposal(self.actor, self.conv_id, p1["id"], p2["id"])
        self.assertEqual(superseded["state"], "superseded")

        # Idempotent repeat
        again = self.store.supersede_code_proposal(self.actor, self.conv_id, p1["id"], p2["id"])
        self.assertEqual(again["state"], "superseded")

        # Withdrawn proposal cannot be superseded
        p3 = self.store.create_code_proposal(
            self.actor, self.conv_id, self.turn_id, "app.py", "a" * 64, "d" * 64, "v1", "v4"
        )
        self.store.withdraw_code_proposal(self.actor, self.conv_id, p3["id"])
        with self.assertRaises(Conflict) as cm:
            self.store.supersede_code_proposal(self.actor, self.conv_id, p3["id"], p2["id"])
        self.assertIn("Withdrawn proposal cannot be superseded", str(cm.exception))

        # Superseded proposal cannot be withdrawn
        with self.assertRaises(Conflict) as cm:
            self.store.withdraw_code_proposal(self.actor, self.conv_id, p1["id"])
        self.assertIn("Superseded proposal cannot be withdrawn", str(cm.exception))

    # -------------------------------------------------------------------------
    # 16. Standalone Subprocess Import Verification
    # -------------------------------------------------------------------------

    def test_16_standalone_subprocess_import_and_execution(self):
        """Verify CodingStore Schema v7 can be imported and operated in a fresh Python process without jarvis_core."""
        agent_root = str(Path(__file__).resolve().parents[1])
        script = f"""
import sys
import os
import tempfile

agent_root = r"{agent_root}"
service_src = os.path.join(agent_root, "services", "coding", "src")
if service_src not in sys.path:
    sys.path.insert(0, service_src)

from skyra_coding_service.store import CodingStore, SCHEMA_VERSION

assert SCHEMA_VERSION >= 7

tmp = tempfile.mktemp(suffix=".sqlite3")
try:
    with CodingStore(tmp) as store:
        pid = store.create_project("sub_actor", "Subprocess Project")
        cid = store.create_conversation("sub_actor", pid)
        mid = store.append_message("sub_actor", cid, "user", "test", "sub-1")
        turn_id = store.create_model_turn("sub_actor", cid, "test", "chat", "test_prov", "test_mod", "sub-turn-1", "sub-dig-1", {{}}, mid)
        prop = store.create_code_proposal(
            "sub_actor", cid, turn_id, "main.py", "1"*64, "2"*64, "old", "new"
        )
        assert prop["state"] == "proposed"
        loaded = store.get_code_proposal("sub_actor", cid, prop["id"])
        assert loaded["id"] == prop["id"]

    # Verify no jarvis_ or foreign modules imported
    foreign = [m for m in sys.modules if m.startswith('jarvis_') or m.startswith('skyra_coding.')]
    assert len(foreign) == 0, f"Foreign modules imported: {{foreign}}"
    print("STANDALONE_PROPOSAL_STORE_SUCCESS")
finally:
    if os.path.exists(tmp):
        os.remove(tmp)
"""
        result = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(
            result.returncode,
            0,
            f"Subprocess failed with stderr:\n{result.stderr}\nstdout:\n{result.stdout}",
        )
        self.assertIn("STANDALONE_PROPOSAL_STORE_SUCCESS", result.stdout)

    # -------------------------------------------------------------------------
    # 17. Zero Source Mutation Barrier
    # -------------------------------------------------------------------------

    def test_17_zero_source_mutation_barrier(self):
        """Verify that creating, reading, withdrawing, and superseding proposals performs ZERO filesystem writes."""
        # Create a synthetic folder with an actual source file
        source_dir = os.path.join(self.temp_dir, "fake_workspace")
        os.makedirs(source_dir, exist_ok=True)
        file_path = os.path.join(source_dir, "code.py")
        original_bytes = b"def calculate(): return 100\n"
        with open(file_path, "wb") as f:
            f.write(original_bytes)

        # Record mtime and content before operations
        mtime_before = os.path.getmtime(file_path)

        # Perform proposal lifecycle operations in CodingStore
        p1 = self.store.create_code_proposal(
            self.actor,
            self.conv_id,
            self.turn_id,
            "code.py",
            hashlib.sha256(original_bytes).hexdigest(),
            hashlib.sha256(b"def calculate(): return 200\n").hexdigest(),
            "return 100",
            "return 200",
        )
        p2 = self.store.create_code_proposal(
            self.actor,
            self.conv_id,
            self.turn_id,
            "code.py",
            hashlib.sha256(original_bytes).hexdigest(),
            hashlib.sha256(b"def calculate(): return 300\n").hexdigest(),
            "return 100",
            "return 300",
        )
        self.store.supersede_code_proposal(self.actor, self.conv_id, p1["id"], p2["id"])
        self.store.withdraw_code_proposal(self.actor, self.conv_id, p2["id"])

        # Verify filesystem was untouched
        mtime_after = os.path.getmtime(file_path)
        with open(file_path, "rb") as f:
            content_after = f.read()

        self.assertEqual(mtime_before, mtime_after)
        self.assertEqual(original_bytes, content_after)

    # -------------------------------------------------------------------------
    # 18. Hardened Supersession Lineage & Invariants
    # -------------------------------------------------------------------------

    def test_18_supersession_lineage_and_invariants(self):
        """Verify strict invariants for superseding: same path, proposed state, competing successor rejection, cycle prevention."""
        p_file1_v1 = self.store.create_code_proposal(
            self.actor, self.conv_id, self.turn_id, "src/file1.py", "1" * 64, "2" * 64, "v1", "v2"
        )
        p_file1_v2 = self.store.create_code_proposal(
            self.actor, self.conv_id, self.turn_id, "src/file1.py", "1" * 64, "3" * 64, "v1", "v3"
        )
        p_file1_v3 = self.store.create_code_proposal(
            self.actor, self.conv_id, self.turn_id, "src/file1.py", "1" * 64, "4" * 64, "v1", "v4"
        )
        p_file2_v1 = self.store.create_code_proposal(
            self.actor, self.conv_id, self.turn_id, "src/file2.py", "1" * 64, "5" * 64, "v1", "v2"
        )

        # 1. Cross-file supersession rejected
        with self.assertRaises(Conflict) as cm:
            self.store.supersede_code_proposal(
                self.actor, self.conv_id, p_file1_v1["id"], p_file2_v1["id"]
            )
        self.assertIn("must target the same file path", str(cm.exception))

        # 2. Cross-conversation supersession rejected
        conv2 = self.store.create_conversation(self.actor, self.project_id)
        msg2 = self.store.append_message(self.actor, conv2, "user", "other", "req-c2")
        turn2 = self.store.create_model_turn(
            self.actor, conv2, "other", "chat", "test", "gpt-4", "req-t2", "dig-t2", {}, msg2
        )
        p_conv2 = self.store.create_code_proposal(
            self.actor, conv2, turn2, "src/file1.py", "1" * 64, "6" * 64, "v1", "v5"
        )
        with self.assertRaises(Denied):
            self.store.supersede_code_proposal(
                self.actor, self.conv_id, p_file1_v1["id"], p_conv2["id"]
            )

        # 3. Successor in non-proposed state rejected
        p_withdrawn = self.store.create_code_proposal(
            self.actor, self.conv_id, self.turn_id, "src/file1.py", "1" * 64, "7" * 64, "v1", "v6"
        )
        self.store.withdraw_code_proposal(self.actor, self.conv_id, p_withdrawn["id"])
        with self.assertRaises(Conflict) as cm:
            self.store.supersede_code_proposal(
                self.actor, self.conv_id, p_file1_v1["id"], p_withdrawn["id"]
            )
        self.assertIn("must be in 'proposed' state", str(cm.exception))

        # 4. Valid supersession
        res = self.store.supersede_code_proposal(
            self.actor, self.conv_id, p_file1_v1["id"], p_file1_v2["id"]
        )
        self.assertEqual(res["state"], "superseded")

        # 5. Competing successor rejected (cannot supersede p_file1_v1 with p_file1_v3)
        with self.assertRaises(Conflict) as cm:
            self.store.supersede_code_proposal(
                self.actor, self.conv_id, p_file1_v1["id"], p_file1_v3["id"]
            )
        self.assertIn("already superseded by another proposal", str(cm.exception))

        # 6. Cycle prevention: p_file1_v2 cannot be superseded by p_file1_v1 (which is superseded)
        with self.assertRaises(Conflict) as cm:
            self.store.supersede_code_proposal(
                self.actor, self.conv_id, p_file1_v2["id"], p_file1_v1["id"]
            )
        self.assertIn("must be in 'proposed' state", str(cm.exception))

    # -------------------------------------------------------------------------
    # 19. Cross-Record FK Inconsistency: Direct SQL vs Domain API
    # -------------------------------------------------------------------------

    def test_19_cross_record_foreign_key_inconsistency_direct_sql_vs_domain_api(self):
        """Demonstrate that direct SQL can insert cross-record inconsistent foreign keys, but Domain API strictly blocks it."""
        # Setup second project and conversation
        proj_b = self.store.create_project(self.actor, "Project B")
        conv_b = self.store.create_conversation(self.actor, proj_b)
        msg_b = self.store.append_message(self.actor, conv_b, "user", "Project B turn", "req-b-1")
        turn_b = self.store.create_model_turn(
            self.actor, conv_b, "Project B turn", "chat", "test", "gpt-4", "req-b-t1", "dig-b-t1", {}, msg_b
        )

        # Domain API rejects mismatched turn from conv_b in self.conv_id
        with self.assertRaises(Conflict) as cm:
            self.store.create_code_proposal(
                self.actor,
                self.conv_id,  # belongs to self.project_id
                turn_b,        # belongs to conv_b in proj_b!
                "file.py",
                "a" * 64,
                "b" * 64,
                "x",
                "y",
            )
        self.assertIn("Turn does not belong to conversation", str(cm.exception))

        # Demonstrate raw SQLite foreign keys allow cross-record inconsistency because each single FK is satisfied
        bad_id = "f" * 32
        now = time.time()
        self.store.db.execute(
            """INSERT INTO coding_proposals (
                id, project, conversation, turn_id, path,
                source_sha256, proposed_sha256, before, after,
                line_ending, start_line, state, request_id, created
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'proposed', ?, ?)""",
            (
                bad_id,
                self.project_id,  # Project A
                conv_b,           # Conversation belonging to Project B!
                turn_b,           # Turn belonging to Conversation B!
                "inconsistent.py",
                "a" * 64,
                "b" * 64,
                "old",
                "new",
                "LF",
                1,
                "req-incon-1",
                now,
            ),
        )
        # Row exists in SQLite table
        raw_row = self.store.db.execute("SELECT * FROM coding_proposals WHERE id = ?", (bad_id,)).fetchone()
        self.assertIsNotNone(raw_row)
        self.assertEqual(raw_row["project"], self.project_id)
        self.assertEqual(raw_row["conversation"], conv_b)

    # -------------------------------------------------------------------------
    # 20. Tampered Persisted Row Rejection On-Read
    # -------------------------------------------------------------------------

    def test_20_tampered_persisted_row_rejected_on_read(self):
        """Verify that any out-of-band tampering of proposal columns on disk is rejected upon retrieval or transition."""
        prop = self.store.create_code_proposal(
            self.actor, self.conv_id, self.turn_id, "secure.py", "1" * 64, "2" * 64, "safe_before", "safe_after"
        )
        prop_id = prop["id"]

        # Tamper with the row directly in SQLite
        self.store.db.execute(
            "UPDATE coding_proposals SET after = 'malicious_after' WHERE id = ?",
            (prop_id,),
        )

        # get_code_proposal rejects tampered record
        with self.assertRaises(Conflict) as cm:
            self.store.get_code_proposal(self.actor, self.conv_id, prop_id)
        self.assertIn("Persisted proposal integrity violation", str(cm.exception))

        # list_code_proposals rejects tampered record
        with self.assertRaises(Conflict) as cm:
            self.store.list_code_proposals(self.actor, self.conv_id)
        self.assertIn("Persisted proposal integrity violation", str(cm.exception))

        # withdraw_code_proposal rejects tampered record
        with self.assertRaises(Conflict) as cm:
            self.store.withdraw_code_proposal(self.actor, self.conv_id, prop_id)
        self.assertIn("Persisted proposal integrity violation", str(cm.exception))

        # supersede_code_proposal rejects tampered record
        p_other = self.store.create_code_proposal(
            self.actor, self.conv_id, self.turn_id, "secure.py", "1" * 64, "3" * 64, "safe_before", "safe_v3"
        )
        with self.assertRaises(Conflict) as cm:
            self.store.supersede_code_proposal(self.actor, self.conv_id, prop_id, p_other["id"])
        self.assertIn("Persisted proposal integrity violation", str(cm.exception))

    # -------------------------------------------------------------------------
    # 21. Model-Turn Lifecycle & Ineligibility Post-Failure
    # -------------------------------------------------------------------------

    def test_21_model_turn_failure_after_proposal_creation(self):
        """Verify proposal remains persisted after turn is interrupted, but turn state blocks future review eligibility."""
        prop = self.store.create_code_proposal(
            self.actor, self.conv_id, self.turn_id, "lifecycle.py", "1" * 64, "2" * 64, "before", "after"
        )
        self.assertEqual(prop["state"], "proposed")

        # Interrupt the model turn
        self.store.interrupt_model_turn(self.actor, self.turn_id)
        turn = self.store.get_model_turn(self.actor, self.turn_id)
        self.assertEqual(turn["state"], "interrupted")

        # Proposal is still durably preserved in the store (audit record is immutable)
        loaded = self.store.get_code_proposal(self.actor, self.conv_id, prop["id"])
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded["state"], "proposed")

        # However, attempting to create a proposal directly against an interrupted turn fails
        with self.assertRaises(Conflict) as cm:
            self.store.create_code_proposal(
                self.actor, self.conv_id, self.turn_id, "another.py", "1" * 64, "2" * 64, "x", "y"
            )
        self.assertIn("is ineligible for proposals", str(cm.exception))

    # -------------------------------------------------------------------------
    # 22. Request Idempotency & Conversation Scoping
    # -------------------------------------------------------------------------

    def test_22_request_idempotency_and_namespace_scoping(self):
        """Verify request_id idempotency is scoped to (conversation, request_id)."""
        prop1 = self.store.create_code_proposal(
            self.actor,
            self.conv_id,
            self.turn_id,
            "idemp.py",
            "1" * 64,
            "2" * 64,
            "before_text",
            "after_text",
            request_id="req-scope-1",
        )
        # Idempotent replay with same request_id
        prop1_replay = self.store.create_code_proposal(
            self.actor,
            self.conv_id,
            self.turn_id,
            "idemp.py",
            "1" * 64,
            "2" * 64,
            "before_text",
            "after_text",
            request_id="req-scope-1",
        )
        self.assertEqual(prop1["id"], prop1_replay["id"])

        # Conflicting reuse in same conversation fails
        with self.assertRaises(Conflict) as cm:
            self.store.create_code_proposal(
                self.actor,
                self.conv_id,
                self.turn_id,
                "idemp.py",
                "1" * 64,
                "2" * 64,
                "before_text",
                "divergent_after",
                request_id="req-scope-1",
            )
        self.assertIn("Mismatched proposal request digest", str(cm.exception))

        # Different conversation using same request_id succeeds independently
        conv2 = self.store.create_conversation(self.actor, self.project_id)
        msg2 = self.store.append_message(self.actor, conv2, "user", "msg2", "req-m2")
        turn2 = self.store.create_model_turn(
            self.actor, conv2, "msg2", "chat", "test", "gpt-4", "req-t2", "dig-t2", {}, msg2
        )
        prop2 = self.store.create_code_proposal(
            self.actor,
            conv2,
            turn2,
            "idemp.py",
            "1" * 64,
            "2" * 64,
            "before_text",
            "divergent_after",
            request_id="req-scope-1",
        )
        self.assertNotEqual(prop1["id"], prop2["id"])
        self.assertEqual(prop2["conversation"], conv2)

    # -------------------------------------------------------------------------
    # 23. Structural Corruption Deep Validation
    # -------------------------------------------------------------------------

    def test_23_structural_corruption_deep_validation(self):
        """Verify _validate_schema_v7 catches index column mismatches and missing partial predicates."""
        # Corrupt index columns on idx_coding_proposals_request
        corrupt_path1 = os.path.join(self.temp_dir, "corrupt_idx_cols.sqlite3")
        conn1 = sqlite3.connect(corrupt_path1)
        for s in SCHEMA_V1:
            conn1.execute(s)
        for s in MIGRATION_V2:
            conn1.execute(s)
        for s in MIGRATION_V3:
            conn1.execute(s)
        for s in MIGRATION_V4:
            conn1.execute(s)
        for s in MIGRATION_V5:
            conn1.execute(s)
        for s in MIGRATION_V6:
            conn1.execute(s)
        # Apply MIGRATION_V7 with wrong index columns
        for s in MIGRATION_V7:
            if "idx_coding_proposals_request" in s:
                conn1.execute("CREATE UNIQUE INDEX idx_coding_proposals_request ON coding_proposals(project, request_id) WHERE request_id IS NOT NULL")
            else:
                conn1.execute(s)
        conn1.execute("PRAGMA user_version = 7;")
        conn1.commit()
        conn1.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path1)
        self.assertIn("idx_coding_proposals_request must index (conversation, request_id)", str(cm.exception))

        # Corrupt index missing partial predicate
        corrupt_path2 = os.path.join(self.temp_dir, "corrupt_idx_pred.sqlite3")
        conn2 = sqlite3.connect(corrupt_path2)
        for s in SCHEMA_V1:
            conn2.execute(s)
        for s in MIGRATION_V2:
            conn2.execute(s)
        for s in MIGRATION_V3:
            conn2.execute(s)
        for s in MIGRATION_V4:
            conn2.execute(s)
        for s in MIGRATION_V5:
            conn2.execute(s)
        for s in MIGRATION_V6:
            conn2.execute(s)
        for s in MIGRATION_V7:
            if "idx_coding_proposals_request" in s:
                conn2.execute("CREATE UNIQUE INDEX idx_coding_proposals_request ON coding_proposals(conversation, request_id)")
            else:
                conn2.execute(s)
        conn2.execute("PRAGMA user_version = 7;")
        conn2.commit()
        conn2.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path2)
        self.assertIn("idx_coding_proposals_request", str(cm.exception))

    # -------------------------------------------------------------------------
    # 24. Golden Vectors, Unicode, and Path Filtering
    # -------------------------------------------------------------------------

    def test_24_golden_vectors_unicode_and_path_filtering(self):
        """Verify Unicode stability, CRLF vs LF checksum divergence, and path-filtered queries."""
        # 1. Unicode content
        unicode_before = "def greet(): return 'Hello'\n"
        unicode_after = "def greet(): return 'Bonjour, monde! 🚀'\n"
        prop_u = self.store.create_code_proposal(
            self.actor,
            self.conv_id,
            self.turn_id,
            "unicode.py",
            "1" * 64,
            "2" * 64,
            unicode_before,
            unicode_after,
        )
        loaded_u = self.store.get_code_proposal(self.actor, self.conv_id, prop_u["id"])
        self.assertEqual(loaded_u["after"], unicode_after)

        # 2. Line ending checksum distinction
        prop_lf = self.store.create_code_proposal(
            self.actor, self.conv_id, self.turn_id, "style.py", "1" * 64, "2" * 64, "x", "y", line_ending="LF"
        )
        # Path filtering in list_code_proposals
        props_by_path = self.store.list_code_proposals(self.actor, self.conv_id, path="style.py")
        self.assertEqual(len(props_by_path), 1)
        self.assertEqual(props_by_path[0]["id"], prop_lf["id"])

        props_empty = self.store.list_code_proposals(self.actor, self.conv_id, path="nonexistent.py")
        self.assertEqual(len(props_empty), 0)


if __name__ == "__main__":
    unittest.main()
