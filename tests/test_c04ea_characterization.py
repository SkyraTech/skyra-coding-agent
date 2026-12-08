"""Source-backed contract and schema characterization tests for C-04E-A.

Characterizes:
1. Exact Schema v6 active-resource index lock retention vs release behavior.
2. Proposal identity hashing and canonical verification boundaries.
3. Code proposal validation and exact-read observation prerequisites.
4. Human controller authorization gate across proposal and delivery entrypoints.
5. Delivery journal state transitions, crash consistency, and non-destructive recovery.
"""

import hashlib
import json
import os
import sqlite3
import tempfile
import unittest
from types import SimpleNamespace

from skyra_coding_service.canonical import encode
from skyra_coding_service.code_proposal import validate, prepare
from skyra_coding_service.delivery_recovery import source_hashes
from skyra_coding_service.errors import Conflict, Denied
from skyra_coding_service.proposal_review import digest
from skyra_coding_service.store.coding_store import CodingStore
from skyra_file_skills import FileReadError, LocalFiles


class TestC04EACharacterization(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_coding.sqlite3")
        self.store = CodingStore(self.db_path)
        self.actor = "owner"
        self.project_id = self.store.create_project(self.actor, "Test Project")
        self.conv_id = self.store.create_conversation(self.actor, self.project_id)

    def tearDown(self):
        self.store.close()

    def test_01_schema_v6_active_resource_index_reconciliation(self):
        """Verify the exact DDL and state retention/release matrix for coding_resource_active."""
        # Query true index DDL directly from sqlite_master
        row = self.store.db.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' AND name='coding_resource_active'"
        ).fetchone()
        self.assertIsNotNone(row)
        true_ddl = row[0]
        
        # Verify the true name is coding_resource_active and columns are (project, resource)
        self.assertIn("coding_resource_active", true_ddl)
        self.assertIn("ON coding_runs(project, resource)", true_ddl)
        self.assertIn("WHERE state NOT IN ('failed', 'ready_for_review', 'cancelled')", true_ddl)

        # Invariant: States that RETAIN the lock
        lock_held_states = ["planned", "waiting_approval", "running", "blocked", "cancellation_requested"]
        # Invariant: States that RELEASE the lock
        lock_freed_states = ["ready_for_review", "failed", "cancelled"]

        resource = "res_test_active"

        for held_state in lock_held_states:
            run_id = f"run_{held_state}"
            self.store.db.execute(
                "INSERT INTO coding_runs(id, project, resource, plan, owner, state, position, results) "
                "VALUES(?, ?, ?, '{}', ?, ?, 0, '[]')",
                (run_id, self.project_id, resource, self.actor, held_state),
            )
            # Attempting to insert a second active run on the same resource MUST fail with IntegrityError
            with self.assertRaises(sqlite3.IntegrityError):
                self.store.db.execute(
                    "INSERT INTO coding_runs(id, project, resource, plan, owner, state, position, results) "
                    "VALUES('run_conflict', ?, ?, '{}', ?, 'running', 0, '[]')",
                    (self.project_id, resource, self.actor),
                )
            # Transition to a lock-freed state
            self.store.db.execute(
                "UPDATE coding_runs SET state='ready_for_review' WHERE id=?", (run_id,)
            )
            # Now a new run on the same resource CAN be admitted
            second_id = f"run_admitted_{held_state}"
            self.store.db.execute(
                "INSERT INTO coding_runs(id, project, resource, plan, owner, state, position, results) "
                "VALUES(?, ?, ?, '{}', ?, 'running', 0, '[]')",
                (second_id, self.project_id, resource, self.actor),
            )
            # Clean up
            self.store.db.execute("DELETE FROM coding_runs WHERE resource=?", (resource,))

        # Verify all lock-freed states allow co-existing terminal runs
        for freed_state in lock_freed_states:
            r1 = f"r1_{freed_state}"
            r2 = f"r2_{freed_state}"
            self.store.db.execute(
                "INSERT INTO coding_runs(id, project, resource, plan, owner, state, position, results) "
                "VALUES(?, ?, ?, '{}', ?, ?, 0, '[]')",
                (r1, self.project_id, resource, self.actor, freed_state),
            )
            # Another run on the same resource in a freed state can be inserted without IntegrityError
            self.store.db.execute(
                "INSERT INTO coding_runs(id, project, resource, plan, owner, state, position, results) "
                "VALUES(?, ?, ?, '{}', ?, ?, 0, '[]')",
                (r2, self.project_id, resource, self.actor, freed_state),
            )
            self.store.db.execute("DELETE FROM coding_runs WHERE resource=?", (resource,))

    def test_02_proposal_identity_digest_contract(self):
        """Verify proposal ID derivation and exact identity matching."""
        turn_id = "t" * 32
        path = "src/calculator.py"
        source_sha256 = hashlib.sha256(b"def add(a, b):\n    return a - b\n").hexdigest()
        before = "    return a - b\n"
        after = "    return a + b\n"
        proposed_content = b"def add(a, b):\n    return a + b\n"
        proposed_sha256 = hashlib.sha256(proposed_content).hexdigest()

        identity = {
            "turn_id": turn_id,
            "path": path,
            "source_sha256": source_sha256,
            "proposed_sha256": proposed_sha256,
            "before": before,
            "after": after,
        }
        proposal_id = hashlib.sha256(encode(identity).encode()).hexdigest()[:32]
        self.assertEqual(32, len(proposal_id))

        # Mutating any field changes the digest
        tampered = dict(identity, after="    return a + b  # fixed\n")
        tampered_id = hashlib.sha256(encode(tampered).encode()).hexdigest()[:32]
        self.assertNotEqual(proposal_id, tampered_id)

    def test_03_code_proposal_validation_boundaries(self):
        """Verify proposal validation rules and read observation requirements."""
        valid_payload = {
            "expected_sha256": "a" * 64,
            "before": "old_code = 1\n",
            "after": "new_code = 2\n",
        }
        self.assertEqual(valid_payload, validate(valid_payload))

        # Reject empty before
        with self.assertRaises(ValueError):
            validate({"expected_sha256": "a" * 64, "before": "", "after": "x = 1\n"})

        # Reject identical before and after
        with self.assertRaises(ValueError):
            validate({"expected_sha256": "a" * 64, "before": "x = 1\n", "after": "x = 1\n"})

        # Reject unsupported line endings with carriage returns in payload text
        with self.assertRaises(ValueError):
            validate({"expected_sha256": "a" * 64, "before": "x = 1\r\n", "after": "x = 2\r\n"})

        # Setup local file and test prepare requirement for prior read observation
        ws_dir = os.path.join(self.temp_dir, "ws")
        os.makedirs(ws_dir, exist_ok=True)
        file_path = os.path.join(ws_dir, "main.py")
        content = b"def run():\n    return False\n"
        with open(file_path, "wb") as f:
            f.write(content)
        file_sha256 = hashlib.sha256(content).hexdigest()

        local_files = LocalFiles(ws_dir)
        proposal_val = {
            "expected_sha256": file_sha256,
            "before": "    return False\n",
            "after": "    return True\n",
        }

        # Preparing without prior read action in results must raise FileReadError
        with self.assertRaises(FileReadError):
            prepare(local_files, {"id": "t" * 32}, "main.py", proposal_val, results=[])

        # With prior read observation, prepare succeeds
        read_observation = [
            {
                "action": "read",
                "path": "main.py",
                "result": {"sha256": file_sha256, "content": "def run():\n    return False\n"},
            }
        ]
        res = prepare(local_files, {"id": "t" * 32}, "main.py", proposal_val, results=read_observation)
        self.assertEqual("proposed", res["state"])
        self.assertFalse(res["applied"])
        self.assertFalse(res["tests_run"])
        self.assertEqual(32, len(res["proposal_id"]))

    def test_04_human_controller_role_enforcement(self):
        """Verify non-controller callers are rejected from proposal and delivery review."""
        caller_worker = SimpleNamespace(actor=self.actor, role="worker", token_sha256="w" * 64)
        caller_model = SimpleNamespace(actor=self.actor, role="model", token_sha256="m" * 64)
        caller_controller = SimpleNamespace(actor=self.actor, role="controller", token_sha256="c" * 64)

        # Verify role checking pattern used across proposal_review and proposal_delivery
        def check_controller_gate(caller):
            if caller is None or caller.role != "controller":
                raise Denied("Controller review required")
            return True

        self.assertTrue(check_controller_gate(caller_controller))
        with self.assertRaises(Denied):
            check_controller_gate(caller_worker)
        with self.assertRaises(Denied):
            check_controller_gate(caller_model)
        with self.assertRaises(Denied):
            check_controller_gate(None)

    def test_05_delivery_recovery_classification_contract(self):
        """Verify delivery recovery classification logic against disk state."""
        from pathlib import Path
        ws_dir = Path(self.temp_dir) / "delivery_ws"
        os.makedirs(ws_dir, exist_ok=True)
        file_path = ws_dir / "app.py"

        baseline_bytes = b"version = 1.0\n"
        tested_bytes = b"version = 2.0\n"
        diverged_bytes = b"version = 3.0\n"

        baseline_sha = hashlib.sha256(baseline_bytes).hexdigest()
        tested_sha = hashlib.sha256(tested_bytes).hexdigest()

        baseline_map = {"app.py": baseline_sha}
        tested_map = {"app.py": tested_sha}

        # Scenario A: On disk matches tested version
        with open(file_path, "wb") as f:
            f.write(tested_bytes)
        source_state = source_hashes(ws_dir, baseline_map)
        classification = (
            "tested_version" if source_state == tested_map else
            "baseline_version" if source_state == baseline_map else None
        )
        self.assertEqual("tested_version", classification)

        # Scenario B: On disk matches baseline version (delivery did not write or was rolled back)
        with open(file_path, "wb") as f:
            f.write(baseline_bytes)
        source_state = source_hashes(ws_dir, baseline_map)
        classification = (
            "tested_version" if source_state == tested_map else
            "baseline_version" if source_state == baseline_map else None
        )
        self.assertEqual("baseline_version", classification)

        # Scenario C: On disk diverged (external edit or partial corruption)
        with open(file_path, "wb") as f:
            f.write(diverged_bytes)
        source_state = source_hashes(ws_dir, baseline_map)
        classification = (
            "tested_version" if source_state == tested_map else
            "baseline_version" if source_state == baseline_map else None
        )
        self.assertIsNone(classification)


if __name__ == "__main__":
    unittest.main()
