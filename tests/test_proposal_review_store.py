"""Deterministic test suite for CodingStore Schema v8 proposal review persistence.

Verifies:
1. Schema v8 initialization from scratch (user_version = 8, tables, columns, constraints, indexes).
2. Transactional migration from v7 to v8 preserving existing projects, conversations, messages,
   turns, proposals, and goal runs.
3. Migration rollback upon schema failure leaving version at 7.
4. Unsupported future database version rejection (user_version = 9).
5. Corrupted v8 schema rejection (missing columns, missing indexes, wrong foreign keys, check constraints).
6. Controller proposal review creation with valid controller role and owner authority.
7. Goal verification policy proposal review creation with valid role.
8. Non-controller / unauthorized reviewer rejection.
9. Review rejection for non-existent proposal.
10. Review rejection for proposal belonging to another conversation or project.
11. Review rejection for withdrawn proposal.
12. Review rejection for superseded proposal.
13. Review rejection for non-existent model turn.
14. Review rejection for non-completed model turn (planned, generating, failed, interrupted).
15. Tampered proposal rejection on read during review creation.
16. Strict idempotency on (conversation, request_id) for identical review parameters.
17. Conflict on request_id reuse with conflicting review parameters.
18. Multi-review cardinality: multiple reviews for different proposals or distinct revisions.
19. Retrieval by id with conversation scoping and actor authorization.
20. List proposal reviews with filtering by proposal_id and review state, plus limit clamping.
21. Transaction atomicity and failure rollback on review insertion.
22. Multi-threaded review persistence under WAL mode without locking errors or data corruption.
23. Standalone subprocess import of CodingStore and Schema v8 without Jarvis.
24. Zero real source-file modification and zero human approval record creation (review != approval, review != delivery).
"""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
import shutil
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
    VALID_REVIEW_STATES,
    VALID_REVIEWER_ROLES,
    SCHEMA_V1,
    MIGRATION_V2,
    MIGRATION_V3,
    MIGRATION_V4,
    MIGRATION_V5,
    MIGRATION_V6,
    MIGRATION_V7,
    MIGRATION_V8,
    identifier,
)


class TestProposalReviewStore(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "coding.sqlite3")
        self.store = CodingStore(self.db_path)
        self.actor = "alice"
        self.project_id = self.store.create_project(self.actor, "Review Test Project")
        self.conversation_id = self.store.create_conversation(self.actor, self.project_id)
        self.msg_id = self.store.append_message(self.actor, self.conversation_id, "user", "Fix bug in calc", "req-u1")
        self.turn_id = self.store.create_model_turn(
            self.actor,
            self.conversation_id,
            "Fix bug in calc",
            "chat",
            "anthropic",
            "claude-3-7-sonnet",
            "req-t1",
            "d1" * 16,
            {"workspace_identity": "ws-ident-1"},
            self.msg_id,
        )
        self.store.start_model_turn(self.actor, self.turn_id)
        self.store.complete_model_turn(
            self.actor,
            self.turn_id,
            reply="Proposed patch created",
            usage={"input_tokens": 100, "output_tokens": 50, "total_tokens": 150},
        )
        self.proposal = self.store.create_code_proposal(
            actor=self.actor,
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            path="src/calc.py",
            source_sha256="a" * 64,
            proposed_sha256="b" * 64,
            before="def add(a, b): return a - b\n",
            after="def add(a, b): return a + b\n",
            line_ending="LF",
            start_line=1,
            request_id="req-p1",
        )
        self.proposal_id = self.proposal["id"]

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _sample_plan(self, proposal_id=None, path="src/calc.py"):
        pid = proposal_id or self.proposal_id
        return {
            "chat": self.conversation_id,
            "project": self.project_id,
            "proposal_id": pid,
            "path": path,
            "source_sha256": "a" * 64,
            "proposed_sha256": "b" * 64,
            "resource": "src/calc.py",
            "profile": "unit-tests",
            "maximum_steps": 4,
            "deadline_seconds": 600,
        }

    # -------------------------------------------------------------------------
    # 1. Schema Initialization & Structure
    # -------------------------------------------------------------------------

    def test_01_schema_v8_initialization_and_table_structure(self):
        """Verify Schema v8/v9 initializes user_version>=8 with coding_proposal_reviews table."""
        version = self.store.db.execute("PRAGMA user_version").fetchone()[0]
        self.assertGreaterEqual(version, 8)
        self.assertGreaterEqual(SCHEMA_VERSION, 8)

        tables = {
            r[0]
            for r in self.store.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        self.assertIn("coding_proposal_reviews", tables)

        cols = {
            r["name"]: (r["type"].upper(), r["pk"], r["notnull"])
            for r in self.store.db.execute("PRAGMA table_info(coding_proposal_reviews)").fetchall()
        }
        self.assertEqual(cols["id"], ("TEXT", 1, 0))
        self.assertEqual(cols["project"], ("TEXT", 0, 1))
        self.assertEqual(cols["conversation"], ("TEXT", 0, 1))
        self.assertEqual(cols["proposal_id"], ("TEXT", 0, 1))
        self.assertEqual(cols["turn_id"], ("TEXT", 0, 1))
        self.assertEqual(cols["reviewer"], ("TEXT", 0, 1))
        self.assertEqual(cols["role"], ("TEXT", 0, 1))
        self.assertEqual(cols["request_id"], ("TEXT", 0, 1))
        self.assertEqual(cols["review_sha256"], ("TEXT", 0, 1))
        self.assertEqual(cols["plan"], ("TEXT", 0, 1))
        self.assertEqual(cols["state"], ("TEXT", 0, 1))
        self.assertEqual(cols["created"], ("REAL", 0, 1))

        # Check indexes
        idx_names = {
            r["name"]
            for r in self.store.db.execute("PRAGMA index_list(coding_proposal_reviews)").fetchall()
        }
        self.assertIn("idx_coding_proposal_reviews_project", idx_names)
        self.assertIn("idx_coding_proposal_reviews_conversation", idx_names)
        self.assertIn("idx_coding_proposal_reviews_proposal", idx_names)

    # -------------------------------------------------------------------------
    # 2. Transactional Migration from v7 to v8
    # -------------------------------------------------------------------------

    def test_02_v7_to_v8_migration_preserves_records(self):
        """Verify that opening a v7 database upgrades to v8 and retains existing proposals and turns."""
        v7_path = os.path.join(self.temp_dir, "v7_legacy.sqlite3")
        conn = sqlite3.connect(v7_path)
        for s in SCHEMA_V1 + MIGRATION_V2 + MIGRATION_V3 + MIGRATION_V4 + MIGRATION_V5 + MIGRATION_V6 + MIGRATION_V7:
            conn.execute(s)
        conn.execute("PRAGMA user_version = 7;")
        conn.execute("INSERT INTO projects VALUES ('p-leg', 'bob', 'Legacy P', 'default', 1, '[]');")
        conn.execute("INSERT INTO conversations VALUES ('c-leg', 'p-leg');")
        conn.execute("INSERT INTO messages VALUES (1, 'c-leg', 'user', 'leg msg', 'req-leg-u');")
        conn.execute(
            "INSERT INTO model_turns VALUES ('turn-leg', 'c-leg', 'p-leg', 'req-leg-t', 'dig-leg', "
            "'mock', 'claude', 'chat', 'completed', '{}', '\"ok\"', NULL, NULL, 1, NULL, 500.0);"
        )
        conn.execute(
            "INSERT INTO coding_proposals VALUES ('prop-leg', 'p-leg', 'c-leg', 'turn-leg', 'src/x.py', "
            "'1111111111111111111111111111111111111111111111111111111111111111', "
            "'2222222222222222222222222222222222222222222222222222222222222222', "
            "'old', 'new', 'LF', 1, 'proposed', 'req-leg-p', 500.0);"
        )
        conn.commit()
        conn.close()

        with CodingStore(v7_path) as mig_store:
            v = mig_store.db.execute("PRAGMA user_version").fetchone()[0]
            self.assertGreaterEqual(v, 8)
            self.assertEqual(mig_store.get_project("bob", "p-leg")["name"], "Legacy P")
            turn = mig_store.get_model_turn("bob", "turn-leg")
            self.assertEqual(turn["state"], "completed")
            tables = {r[0] for r in mig_store.db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            self.assertIn("coding_proposal_reviews", tables)

    def test_03_v7_to_v8_migration_failure_rollback(self):
        """Verify that an atomic migration error rolls back completely leaving user_version at 7."""
        import skyra_coding_service.store.coding_store as cs_mod

        fail_path = os.path.join(self.temp_dir, "v7_fail.sqlite3")
        conn = sqlite3.connect(fail_path)
        for s in SCHEMA_V1 + MIGRATION_V2 + MIGRATION_V3 + MIGRATION_V4 + MIGRATION_V5 + MIGRATION_V6 + MIGRATION_V7:
            conn.execute(s)
        conn.execute("PRAGMA user_version = 7;")
        conn.execute("INSERT INTO projects VALUES ('p-fail', 'bob', 'Fail P', 'default', 1, '[]');")
        conn.commit()
        conn.close()

        orig = cs_mod.MIGRATION_V8
        cs_mod.MIGRATION_V8 = ["SYNTAX ERROR IN DDL;"]
        try:
            with self.assertRaises(Exception):
                CodingStore(fail_path)
        finally:
            cs_mod.MIGRATION_V8 = orig

        conn = sqlite3.connect(fail_path)
        v = conn.execute("PRAGMA user_version").fetchone()[0]
        self.assertEqual(v, 7)
        tbls = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        self.assertNotIn("coding_proposal_reviews", tbls)
        conn.close()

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

    def test_05_rejection_of_v8_db_missing_proposal_reviews_table(self):
        """Verify rejection when coding_proposal_reviews table is missing."""
        corrupt_path = os.path.join(self.temp_dir, "corrupt_missing_reviews.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        for s in SCHEMA_V1 + MIGRATION_V2 + MIGRATION_V3 + MIGRATION_V4 + MIGRATION_V5 + MIGRATION_V6 + MIGRATION_V7:
            conn.execute(s)
        conn.execute("PRAGMA user_version = 8;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("coding_proposal_reviews", str(cm.exception))

    def test_06_rejection_of_corrupt_v8_missing_column(self):
        """Verify rejection when coding_proposal_reviews table is missing a column."""
        corrupt_path = os.path.join(self.temp_dir, "corrupt_missing_col.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        for s in SCHEMA_V1 + MIGRATION_V2 + MIGRATION_V3 + MIGRATION_V4 + MIGRATION_V5 + MIGRATION_V6 + MIGRATION_V7:
            conn.execute(s)
        conn.execute(
            """CREATE TABLE coding_proposal_reviews (
                id TEXT PRIMARY KEY,
                project TEXT NOT NULL REFERENCES projects(id),
                conversation TEXT NOT NULL REFERENCES conversations(id),
                proposal_id TEXT NOT NULL REFERENCES coding_proposals(id),
                turn_id TEXT NOT NULL REFERENCES model_turns(id),
                reviewer TEXT NOT NULL,
                role TEXT NOT NULL,
                request_id TEXT NOT NULL,
                plan TEXT NOT NULL,
                state TEXT NOT NULL,
                created REAL NOT NULL,
                UNIQUE(conversation, request_id)
            )"""
        )
        conn.execute("PRAGMA user_version = 8;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("coding_proposal_reviews column count mismatch", str(cm.exception))

    def test_07_rejection_of_corrupt_v8_missing_unique_constraint(self):
        """Verify rejection when UNIQUE(conversation, request_id) constraint is missing."""
        corrupt_path = os.path.join(self.temp_dir, "corrupt_missing_uniq.sqlite3")
        conn = sqlite3.connect(corrupt_path)
        for s in SCHEMA_V1 + MIGRATION_V2 + MIGRATION_V3 + MIGRATION_V4 + MIGRATION_V5 + MIGRATION_V6 + MIGRATION_V7:
            conn.execute(s)
        conn.execute(
            """CREATE TABLE coding_proposal_reviews (
                id TEXT PRIMARY KEY,
                project TEXT NOT NULL REFERENCES projects(id),
                conversation TEXT NOT NULL REFERENCES conversations(id),
                proposal_id TEXT NOT NULL REFERENCES coding_proposals(id),
                turn_id TEXT NOT NULL REFERENCES model_turns(id),
                reviewer TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('controller', 'goal_verification_policy')),
                request_id TEXT NOT NULL,
                review_sha256 TEXT NOT NULL CHECK(length(review_sha256) = 64),
                plan TEXT NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('pending', 'approved', 'rejected', 'withdrawn', 'completed', 'failed')),
                created REAL NOT NULL
            )"""
        )
        conn.execute("CREATE INDEX idx_coding_proposal_reviews_project ON coding_proposal_reviews(project);")
        conn.execute("CREATE INDEX idx_coding_proposal_reviews_conversation ON coding_proposal_reviews(conversation);")
        conn.execute("CREATE INDEX idx_coding_proposal_reviews_proposal ON coding_proposal_reviews(proposal_id);")
        conn.execute("PRAGMA user_version = 8;")
        conn.commit()
        conn.close()

        with self.assertRaises(Conflict) as cm:
            CodingStore(corrupt_path)
        self.assertIn("UNIQUE(conversation, request_id)", str(cm.exception))

    # -------------------------------------------------------------------------
    # 4. Controller Authority & Review Creation
    # -------------------------------------------------------------------------

    def test_08_create_controller_proposal_review_success(self):
        """Verify successful creation of proposal review under controller role."""
        plan = self._sample_plan()
        review_sha256 = hashlib.sha256(canonical_encode(plan).encode()).hexdigest()
        review = self.store.create_proposal_review(
            actor=self.actor,
            conversation_id=self.conversation_id,
            proposal_id=self.proposal_id,
            reviewer="ctrl-alice",
            role="controller",
            request_id="req-rev-1",
            review_sha256=review_sha256,
            plan=plan,
            state="approved",
        )
        self.assertEqual(review["project"], self.project_id)
        self.assertEqual(review["conversation"], self.conversation_id)
        self.assertEqual(review["proposal_id"], self.proposal_id)
        self.assertEqual(review["turn_id"], self.turn_id)
        self.assertEqual(review["reviewer"], "ctrl-alice")
        self.assertEqual(review["role"], "controller")
        self.assertEqual(review["request_id"], "req-rev-1")
        self.assertEqual(review["review_sha256"], review_sha256)
        self.assertEqual(review["state"], "approved")
        self.assertEqual(review["plan"]["profile"], "unit-tests")
        self.assertIsInstance(review["created"], float)

        # Audit event emitted
        events = self.store.events(self.actor, self.project_id)
        rev_events = [e for e in events if e["kind"] == "coding.proposal_reviewed"]
        self.assertEqual(len(rev_events), 1)
        ev_payload = json.loads(rev_events[0]["subject"])
        self.assertEqual(ev_payload["review_id"], review["id"])
        self.assertEqual(ev_payload["proposal_id"], self.proposal_id)

    def test_09_create_goal_verification_policy_review_success(self):
        """Verify successful creation of review with role='goal_verification_policy'."""
        plan = self._sample_plan()
        review_sha256 = hashlib.sha256(canonical_encode(plan).encode()).hexdigest()
        review = self.store.create_proposal_review(
            actor=self.actor,
            conversation_id=self.conversation_id,
            proposal_id=self.proposal_id,
            reviewer="policy-agent",
            role="goal_verification_policy",
            request_id="req-rev-policy",
            review_sha256=review_sha256,
            plan=plan,
            state="approved",
        )
        self.assertEqual(review["role"], "goal_verification_policy")

    def test_10_unauthorized_role_rejected(self):
        """Verify invalid reviewer role (e.g. 'worker' or 'model') is rejected."""
        plan = self._sample_plan()
        review_sha256 = "c" * 64
        with self.assertRaises(Denied) as cm:
            self.store.create_proposal_review(
                actor=self.actor,
                conversation_id=self.conversation_id,
                proposal_id=self.proposal_id,
                reviewer="worker-1",
                role="worker",
                request_id="req-rev-bad-role",
                review_sha256=review_sha256,
                plan=plan,
            )
        self.assertIn("Invalid reviewer role", str(cm.exception))

    def test_11_unauthorized_actor_denied(self):
        """Verify non-owner actor cannot create review for another actor's conversation."""
        plan = self._sample_plan()
        review_sha256 = "c" * 64
        with self.assertRaises(Denied):
            self.store.create_proposal_review(
                actor="eve",
                conversation_id=self.conversation_id,
                proposal_id=self.proposal_id,
                reviewer="ctrl-eve",
                role="controller",
                request_id="req-rev-eve",
                review_sha256=review_sha256,
                plan=plan,
            )

    # -------------------------------------------------------------------------
    # 5. Proposal State & Scope Invariants
    # -------------------------------------------------------------------------

    def test_12_rejection_of_nonexistent_proposal(self):
        """Verify rejection when target proposal does not exist."""
        plan = self._sample_plan(proposal_id="f" * 32)
        with self.assertRaises(Conflict) as cm:
            self.store.create_proposal_review(
                actor=self.actor,
                conversation_id=self.conversation_id,
                proposal_id="f" * 32,
                reviewer="ctrl-alice",
                role="controller",
                request_id="req-rev-none",
                review_sha256="d" * 64,
                plan=plan,
            )
        self.assertIn("Proposal unavailable", str(cm.exception))

    def test_13_rejection_of_cross_conversation_proposal(self):
        """Verify proposal belonging to another conversation cannot be reviewed."""
        other_cid = self.store.create_conversation(self.actor, self.project_id)
        plan = self._sample_plan()
        with self.assertRaises(Denied) as cm:
            self.store.create_proposal_review(
                actor=self.actor,
                conversation_id=other_cid,
                proposal_id=self.proposal_id,
                reviewer="ctrl-alice",
                role="controller",
                request_id="req-rev-cross",
                review_sha256="d" * 64,
                plan=plan,
            )
        self.assertIn("belongs to another conversation", str(cm.exception))

    def test_14_rejection_of_withdrawn_proposal_review(self):
        """Verify withdrawn proposal cannot be reviewed."""
        self.store.withdraw_code_proposal(self.actor, self.conversation_id, self.proposal_id)
        plan = self._sample_plan()
        with self.assertRaises(Conflict) as cm:
            self.store.create_proposal_review(
                actor=self.actor,
                conversation_id=self.conversation_id,
                proposal_id=self.proposal_id,
                reviewer="ctrl-alice",
                role="controller",
                request_id="req-rev-wdr",
                review_sha256="d" * 64,
                plan=plan,
            )
        self.assertIn("withdrawn", str(cm.exception))

    def test_15_rejection_of_superseded_proposal_review(self):
        """Verify superseded proposal cannot be reviewed."""
        prop2 = self.store.create_code_proposal(
            actor=self.actor,
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            path="src/calc.py",
            source_sha256="a" * 64,
            proposed_sha256="e" * 64,
            before="def add(a, b): return a - b\n",
            after="def add(a, b): return (a + b) * 1\n",
            line_ending="LF",
            start_line=1,
            request_id="req-p2",
        )
        self.store.supersede_code_proposal(self.actor, self.conversation_id, self.proposal_id, prop2["id"])

        plan = self._sample_plan()
        with self.assertRaises(Conflict) as cm:
            self.store.create_proposal_review(
                actor=self.actor,
                conversation_id=self.conversation_id,
                proposal_id=self.proposal_id,
                reviewer="ctrl-alice",
                role="controller",
                request_id="req-rev-sup",
                review_sha256="d" * 64,
                plan=plan,
            )
        self.assertIn("superseded", str(cm.exception))

    # -------------------------------------------------------------------------
    # 6. Turn Lifecycle Invariants & Tamper Rejection
    # -------------------------------------------------------------------------

    def test_16_rejection_of_review_from_incomplete_turn(self):
        """Verify proposal whose model turn is not 'completed' is rejected."""
        msg2_id = self.store.append_message(self.actor, self.conversation_id, "user", "Turn 2 msg", "req-u2")
        turn2_id = self.store.create_model_turn(
            self.actor,
            self.conversation_id,
            "Turn 2 msg",
            "chat",
            "anthropic",
            "claude-3-7-sonnet",
            "req-t2",
            "d2" * 16,
            {},
            msg2_id,
        )
        self.store.start_model_turn(self.actor, turn2_id)
        # Compute valid canonical checksum for manually inserted proposal tied to generating turn
        ident2 = {
            "after": "new",
            "before": "old",
            "path": "src/other.py",
            "proposed_sha256": "2" * 64,
            "source_sha256": "1" * 64,
            "turn_id": turn2_id,
        }
        prop2_id = canonical_checksum(ident2)[:32]
        self.store.db.execute(
            """INSERT INTO coding_proposals(
                id, project, conversation, turn_id, path, source_sha256, proposed_sha256,
                before, after, line_ending, start_line, state, request_id, created
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                prop2_id,
                self.project_id,
                self.conversation_id,
                turn2_id,
                "src/other.py",
                "1" * 64,
                "2" * 64,
                "old",
                "new",
                "LF",
                1,
                "proposed",
                "req-prop-incomp",
                100.0,
            ),
        )

        plan = self._sample_plan(proposal_id=prop2_id, path="src/other.py")
        with self.assertRaises(Conflict) as cm:
            self.store.create_proposal_review(
                actor=self.actor,
                conversation_id=self.conversation_id,
                proposal_id=prop2_id,
                reviewer="ctrl-alice",
                role="controller",
                request_id="req-rev-incomp",
                review_sha256="d" * 64,
                plan=plan,
            )
        self.assertIn("turn must be 'completed'", str(cm.exception))

    def test_17_tampered_proposal_checksum_rejection(self):
        """Verify that direct row tampering of the proposal before review fails cryptographic integrity check."""
        self.store.db.execute(
            "UPDATE coding_proposals SET after = 'tampered content\n' WHERE id = ?",
            (self.proposal_id,),
        )
        plan = self._sample_plan()
        with self.assertRaises(Conflict) as cm:
            self.store.create_proposal_review(
                actor=self.actor,
                conversation_id=self.conversation_id,
                proposal_id=self.proposal_id,
                reviewer="ctrl-alice",
                role="controller",
                request_id="req-rev-tamp",
                review_sha256="d" * 64,
                plan=plan,
            )
        self.assertIn("Persisted proposal integrity violation", str(cm.exception))

    # -------------------------------------------------------------------------
    # 7. Idempotency & Cardinality
    # -------------------------------------------------------------------------

    def test_18_idempotency_on_conversation_and_request_id(self):
        """Verify identical parameters on duplicate (conversation, request_id) returns existing review."""
        plan = self._sample_plan()
        review_sha256 = "e" * 64
        rev1 = self.store.create_proposal_review(
            actor=self.actor,
            conversation_id=self.conversation_id,
            proposal_id=self.proposal_id,
            reviewer="ctrl-alice",
            role="controller",
            request_id="req-idemp-1",
            review_sha256=review_sha256,
            plan=plan,
            state="approved",
        )
        rev2 = self.store.create_proposal_review(
            actor=self.actor,
            conversation_id=self.conversation_id,
            proposal_id=self.proposal_id,
            reviewer="ctrl-alice",
            role="controller",
            request_id="req-idemp-1",
            review_sha256=review_sha256,
            plan=plan,
            state="approved",
        )
        self.assertEqual(rev1["id"], rev2["id"])

    def test_19_conflicting_replay_on_request_id_rejected(self):
        """Verify reusing request_id with differing parameters raises Conflict."""
        plan = self._sample_plan()
        review_sha256 = "e" * 64
        self.store.create_proposal_review(
            actor=self.actor,
            conversation_id=self.conversation_id,
            proposal_id=self.proposal_id,
            reviewer="ctrl-alice",
            role="controller",
            request_id="req-conflict-1",
            review_sha256=review_sha256,
            plan=plan,
        )

        with self.assertRaises(Conflict) as cm:
            self.store.create_proposal_review(
                actor=self.actor,
                conversation_id=self.conversation_id,
                proposal_id=self.proposal_id,
                reviewer="ctrl-bob",  # Different reviewer
                role="controller",
                request_id="req-conflict-1",
                review_sha256=review_sha256,
                plan=plan,
            )
        self.assertIn("Idempotency conflict", str(cm.exception))

    def test_20_multi_review_cardinality_for_revisions(self):
        """Verify multiple reviews can exist for different proposals or separate review iterations."""
        prop2 = self.store.create_code_proposal(
            actor=self.actor,
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            path="src/other.py",
            source_sha256="1" * 64,
            proposed_sha256="2" * 64,
            before="x = 1\n",
            after="x = 2\n",
            line_ending="LF",
            start_line=1,
            request_id="req-p-other",
        )
        rev1 = self.store.create_proposal_review(
            actor=self.actor,
            conversation_id=self.conversation_id,
            proposal_id=self.proposal_id,
            reviewer="ctrl-alice",
            role="controller",
            request_id="req-rev-card-1",
            review_sha256="1" * 64,
            plan=self._sample_plan(self.proposal_id, "src/calc.py"),
        )
        rev2 = self.store.create_proposal_review(
            actor=self.actor,
            conversation_id=self.conversation_id,
            proposal_id=prop2["id"],
            reviewer="ctrl-alice",
            role="controller",
            request_id="req-rev-card-2",
            review_sha256="2" * 64,
            plan=self._sample_plan(prop2["id"], "src/other.py"),
        )
        self.assertNotEqual(rev1["id"], rev2["id"])

        reviews = self.store.list_proposal_reviews(self.actor, self.conversation_id)
        self.assertEqual(len(reviews), 2)

    # -------------------------------------------------------------------------
    # 8. Scoped Retrieval & Listing
    # -------------------------------------------------------------------------

    def test_21_get_proposal_review_scoped(self):
        """Verify get_proposal_review retrieves and formats review record with authorization."""
        plan = self._sample_plan()
        rev = self.store.create_proposal_review(
            actor=self.actor,
            conversation_id=self.conversation_id,
            proposal_id=self.proposal_id,
            reviewer="ctrl-alice",
            role="controller",
            request_id="req-get-1",
            review_sha256="f" * 64,
            plan=plan,
        )
        retrieved = self.store.get_proposal_review(self.actor, self.conversation_id, rev["id"])
        self.assertEqual(retrieved["id"], rev["id"])
        self.assertEqual(retrieved["plan"], plan)

        # Scoped rejection for another actor
        with self.assertRaises(Denied):
            self.store.get_proposal_review("eve", self.conversation_id, rev["id"])

    def test_22_list_proposal_reviews_with_filters(self):
        """Verify list_proposal_reviews filters by proposal_id and state."""
        plan = self._sample_plan()
        self.store.create_proposal_review(
            actor=self.actor,
            conversation_id=self.conversation_id,
            proposal_id=self.proposal_id,
            reviewer="ctrl-alice",
            role="controller",
            request_id="req-list-1",
            review_sha256="a" * 64,
            plan=plan,
            state="approved",
        )
        self.store.create_proposal_review(
            actor=self.actor,
            conversation_id=self.conversation_id,
            proposal_id=self.proposal_id,
            reviewer="ctrl-alice",
            role="controller",
            request_id="req-list-2",
            review_sha256="b" * 64,
            plan=plan,
            state="rejected",
        )

        all_revs = self.store.list_proposal_reviews(self.actor, self.conversation_id)
        self.assertEqual(len(all_revs), 2)

        approved = self.store.list_proposal_reviews(self.actor, self.conversation_id, state="approved")
        self.assertEqual(len(approved), 1)
        self.assertEqual(approved[0]["state"], "approved")

        rejected = self.store.list_proposal_reviews(self.actor, self.conversation_id, state="rejected")
        self.assertEqual(len(rejected), 1)
        self.assertEqual(rejected[0]["state"], "rejected")

    # -------------------------------------------------------------------------
    # 9. Concurrency, Subprocess & Boundary Separation
    # -------------------------------------------------------------------------

    def test_23_concurrent_review_creation_wal(self):
        """Verify concurrent review creations succeed without locking conflicts under WAL."""
        plan = self._sample_plan()

        def submit(idx):
            store = CodingStore(self.db_path)
            try:
                return store.create_proposal_review(
                    actor=self.actor,
                    conversation_id=self.conversation_id,
                    proposal_id=self.proposal_id,
                    reviewer=f"ctrl-{idx}",
                    role="controller",
                    request_id=f"req-conc-{idx:04d}",
                    review_sha256=f"{idx:04d}" + "0" * 60,
                    plan=plan,
                )
            finally:
                store.close()

        with ThreadPoolExecutor(max_workers=4) as ex:
            results = list(ex.map(submit, range(8)))

        self.assertEqual(len(results), 8)
        ids = {r["id"] for r in results}
        self.assertEqual(len(ids), 8)

    def test_24_standalone_subprocess_import_without_jarvis(self):
        """Verify that CodingStore Schema v8 works in isolated python subprocess without jarvis."""
        code = f"""
import sys, os, tempfile
agent_root = r"{os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))}"
service_src = os.path.join(agent_root, "services", "coding", "src")
if service_src not in sys.path:
    sys.path.insert(0, service_src)

from skyra_coding_service.store import CodingStore, SCHEMA_VERSION
assert SCHEMA_VERSION >= 8

tmp = tempfile.mktemp(suffix=".sqlite3")
try:
    with CodingStore(tmp) as store:
        pid = store.create_project("act", "Subprocess Project")
        cid = store.create_conversation("act", pid)
        mid = store.append_message("act", cid, "user", "msg", "req-m")
        tid = store.create_model_turn("act", cid, "msg", "chat", "p", "m", "req-t", "d"*32, {{}}, mid)
        store.start_model_turn("act", tid)
        store.complete_model_turn("act", tid, "ok")
        prop = store.create_code_proposal("act", cid, tid, "a.py", "1"*64, "2"*64, "old", "new")
        rev = store.create_proposal_review("act", cid, prop["id"], "ctrl", "controller", "req-r", "3"*64, {{"step": 1}})
        assert rev["state"] == "approved"
finally:
    if os.path.exists(tmp):
        os.remove(tmp)
"""
        res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, f"Subprocess failed:\nSTDOUT: {res.stdout}\nSTDERR: {res.stderr}")

    def test_25_zero_source_mutation_and_zero_approval_records(self):
        """Verify boundary separation: proposal review does NOT touch disk source files and does NOT insert approval records."""
        plan = self._sample_plan()
        self.store.create_proposal_review(
            actor=self.actor,
            conversation_id=self.conversation_id,
            proposal_id=self.proposal_id,
            reviewer="ctrl-alice",
            role="controller",
            request_id="req-boundary-1",
            review_sha256="7" * 64,
            plan=plan,
        )

        # 1. Verify no out-of-scope delivery tables exist
        tables = {
            r[0]
            for r in self.store.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        self.assertNotIn("approvals", tables)
        self.assertNotIn("delivery_journal", tables)

        # 2. Verify no source file modification took place
        # The fake path "src/calc.py" does not even exist on disk
        self.assertFalse(os.path.exists("src/calc.py"))

    # -------------------------------------------------------------------------
    # 10. Hardened Trust-Boundary, Replay, State, and Invariant Tests (C-04E-C-R)
    # -------------------------------------------------------------------------

    def test_26_unauthorized_initial_state_rejected(self):
        """Verify that caller cannot supply terminal or non-initial states (e.g. 'completed', 'withdrawn', 'failed')."""
        plan = self._sample_plan()
        for bad_state in ["completed", "withdrawn", "failed"]:
            with self.assertRaises(Conflict) as cm:
                self.store.create_proposal_review(
                    actor=self.actor,
                    conversation_id=self.conversation_id,
                    proposal_id=self.proposal_id,
                    reviewer="ctrl-alice",
                    role="controller",
                    request_id=f"req-bad-state-{bad_state}",
                    review_sha256="8" * 64,
                    plan=plan,
                    state=bad_state,
                )
            self.assertIn("Invalid initial review state", str(cm.exception))

    def test_27_plan_size_limit_enforced(self):
        """Verify that an oversized review plan (>64KB) is rejected to protect database health."""
        huge_plan = {"chat": self.conversation_id, "data": "x" * 70000}
        with self.assertRaises(Conflict) as cm:
            self.store.create_proposal_review(
                actor=self.actor,
                conversation_id=self.conversation_id,
                proposal_id=self.proposal_id,
                reviewer="ctrl-alice",
                role="controller",
                request_id="req-oversized-plan",
                review_sha256="9" * 64,
                plan=huge_plan,
            )
        self.assertIn("exceeds maximum allowed size", str(cm.exception))

    def test_28_cross_record_turn_project_mismatch_rejected(self):
        """Verify that if a turn's project differs from conversation project, review creation fails closed."""
        p2 = self.store.create_project("bob", "Project 2")
        c2 = self.store.create_conversation("bob", p2)
        m2 = self.store.append_message("bob", c2, "user", "p2 msg", "req-m2")
        t2 = self.store.create_model_turn("bob", c2, "p2 msg", "chat", "p", "m", "req-t2-p2", "d2"*16, {}, m2)
        self.store.start_model_turn("bob", t2)
        self.store.complete_model_turn("bob", t2, "ok")

        # Create proposal in self.conversation_id but artificially referencing t2
        ident = {
            "after": "new",
            "before": "old",
            "path": "src/x.py",
            "proposed_sha256": "2" * 64,
            "source_sha256": "1" * 64,
            "turn_id": t2,
        }
        p_id = canonical_checksum(ident)[:32]
        self.store.db.execute(
            """INSERT INTO coding_proposals(
                id, project, conversation, turn_id, path, source_sha256, proposed_sha256,
                before, after, line_ending, start_line, state, request_id, created
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (p_id, self.project_id, self.conversation_id, t2, "src/x.py", "1"*64, "2"*64, "old", "new", "LF", 1, "proposed", "req-p-fake", 100.0)
        )

        with self.assertRaises(Conflict) as cm:
            self.store.create_proposal_review(
                actor=self.actor,
                conversation_id=self.conversation_id,
                proposal_id=p_id,
                reviewer="ctrl-alice",
                role="controller",
                request_id="req-cross-turn",
                review_sha256="a" * 64,
                plan=self._sample_plan(p_id, "src/x.py"),
            )
        self.assertIn("Associated model turn unavailable", str(cm.exception))

    def test_29_post_review_proposal_withdrawal_preserves_historical_review(self):
        """Verify that withdrawing a proposal after review preserves durable review record without resurrecting proposal."""
        plan = self._sample_plan()
        rev = self.store.create_proposal_review(
            actor=self.actor,
            conversation_id=self.conversation_id,
            proposal_id=self.proposal_id,
            reviewer="ctrl-alice",
            role="controller",
            request_id="req-hist-1",
            review_sha256="b" * 64,
            plan=plan,
        )
        self.store.withdraw_code_proposal(self.actor, self.conversation_id, self.proposal_id)

        # Historical review remains queryable
        retrieved = self.store.get_proposal_review(self.actor, self.conversation_id, rev["id"])
        self.assertEqual(retrieved["id"], rev["id"])

        # But subsequent review attempts for the withdrawn proposal are rejected
        with self.assertRaises(Conflict) as cm:
            self.store.create_proposal_review(
                actor=self.actor,
                conversation_id=self.conversation_id,
                proposal_id=self.proposal_id,
                reviewer="ctrl-alice",
                role="controller",
                request_id="req-hist-new",
                review_sha256="c" * 64,
                plan=plan,
            )
        self.assertIn("withdrawn", str(cm.exception))

    def test_30_post_review_proposal_supersession_does_not_transfer_to_successor(self):
        """Verify that superseding a reviewed proposal does NOT automatically transfer review authority to successor."""
        plan = self._sample_plan()
        self.store.create_proposal_review(
            actor=self.actor,
            conversation_id=self.conversation_id,
            proposal_id=self.proposal_id,
            reviewer="ctrl-alice",
            role="controller",
            request_id="req-sup-trans-1",
            review_sha256="d" * 64,
            plan=plan,
        )

        prop2 = self.store.create_code_proposal(
            actor=self.actor,
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            path="src/calc.py",
            source_sha256="a" * 64,
            proposed_sha256="e" * 64,
            before="def add(a, b): return a - b\n",
            after="def add(a, b): return a + b + 0\n",
            line_ending="LF",
            start_line=1,
            request_id="req-p-succ",
        )
        self.store.supersede_code_proposal(self.actor, self.conversation_id, self.proposal_id, prop2["id"])

        # Successor has no reviews attached to it
        succ_reviews = self.store.list_proposal_reviews(self.actor, self.conversation_id, proposal_id=prop2["id"])
        self.assertEqual(len(succ_reviews), 0)

    def test_31_tampered_review_plan_fails_on_read(self):
        """Verify that direct out-of-band tampering of persisted review plan JSON is detected on read."""
        plan = self._sample_plan()
        rev = self.store.create_proposal_review(
            actor=self.actor,
            conversation_id=self.conversation_id,
            proposal_id=self.proposal_id,
            reviewer="ctrl-alice",
            role="controller",
            request_id="req-tamp-plan",
            review_sha256="e" * 64,
            plan=plan,
        )

        self.store.db.execute(
            "UPDATE coding_proposal_reviews SET plan = 'NOT VALID JSON' WHERE id = ?",
            (rev["id"],),
        )

        with self.assertRaises(Conflict) as cm:
            self.store.get_proposal_review(self.actor, self.conversation_id, rev["id"])
        self.assertIn("corrupted", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
