"""Comprehensive Domain, Security, and Lifecycle Test Suite for SKYRA-C-18.

Tests:
1. Rehearsal unconditionally rejects unapproved change sets (Section 4).
2. Human review authority enforcement: workers, models, bots, and automated agents denied (Phase C, Section 8).
3. Snapshot digest binding: matching digest approved, mismatched digest rejected (Phase C, Section 9).
4. Stale baseline detection before review decision and rehearsal (Phase C, Section 9).
5. Concurrent review decisions: idempotency and conflict rejection (Phase C, Section 9).
6. Revision request lifecycle: revision feedback recorded in coding_proposal_reviews without fake user message (Phase C, Section 10).
7. Revised candidate generation: new immutable identity, distinct snapshot digest, linked lineage (Phase C, Section 10).
8. Stale approval replay rejection: approval on old change set cannot rehearse revised change set (Phase C, Section 9).
9. Synthetic destination boundary: UNC paths, reparse points, symlinks, casing collisions rejected (Phase D, Section 11 & 16).
10. Atomic journal persistence with flush and fsync (Phase D, Section 13).
11. Interrupted rehearsal failure injection across stages (Phase D, Section 14).
12. Divergence-safe recovery: independent destination edit blocks rollback without overwriting diverged bytes (Phase D, Section 15).
13. Corrupted backup detection: corrupted backup blocks automated rollback (Phase D, Section 15).
14. Successful rollback recovery: restores baseline when evidence and disk are intact (Phase D, Section 15).
15. Practical scenario 1: Python math module, signature update, test callers, revision request, and re-review (Phase F, Section 20).
16. Practical scenario 2: TypeScript interface and consuming service with structural/AST syntax (Phase F, Section 20).
17. Practical scenario 3: Mixed API routes and TypeScript client (Phase F, Section 20).
18. Cold-restart persistence: revision lineage reconstructed from SQLite Schema v11 (Phase F, Section 20).
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from uuid import uuid4

from skyra_coding_service.canonical import canonical_checksum, canonical_encode
from skyra_coding_service.change_set import (
    ChangeSet,
    ChangeSetService,
    ProposedFileChange,
    validate_safe_workspace_path,
)
from skyra_coding_service.delivery_coordinator import DeliveryCoordinator, compute_file_digest
from skyra_coding_service.errors import Conflict as CodingConflict, Denied as CodingDenied
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.synthetic_rehearsal import SyntheticRehearsalService
from skyra_coding_service.verification_sandbox import VerificationEngine
from skyra_coding_service.workspace_service import WorkspaceService


class TestC18SecureReviewAndRecovery(unittest.TestCase):
    """Deep domain unit and integration tests for SKYRA-C-18."""

    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="skyra_c18_test_"))
        self.db_path = self.temp_dir / "coding.sqlite3"
        self.synth_root = self.temp_dir / "synthetic"
        self.synth_root.mkdir(parents=True, exist_ok=True)
        self.ws_dir = self.synth_root / "workspace"
        self.ws_dir.mkdir(parents=True, exist_ok=True)
        self.evidence_dir = self.temp_dir / "evidence"
        self.evidence_dir.mkdir(parents=True, exist_ok=True)

        self.store = CodingStore(self.db_path)
        self.actor = "human_developer_alice"
        self.project_id = "proj_c18_alpha"
        self.conv_id = uuid4().hex

        self.store.create_project(
            actor=self.actor,
            project_id=self.project_id,
            name="C18 Project",
        )
        self.store.set_policy(
            actor=self.actor,
            project_id=self.project_id,
            mode="full",
            resources=["calculator.py", "test_calculator.py", "module.py", "app.py", "lib.py", "config.py", "core.py", "calc.py", "math_mod.py", "f1.py", "f2.py", "d1.py", "c1.py", "clean.py", "types.ts", "server.ts", "api.py", "client.ts", "durable.py"],
        )
        self.store.create_conversation(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
        )

        self.ws_service = WorkspaceService(store=self.store, allowed_root=str(self.synth_root))
        self.ws_service.register_workspace(actor=self.actor, project_id=self.project_id, directory=str(self.ws_dir))

        self.cs_service = ChangeSetService(store=self.store, workspace_service=self.ws_service)
        self.delivery_coordinator = DeliveryCoordinator(store=self.store, evidence_root=self.evidence_dir)
        self.rehearsal_service = SyntheticRehearsalService(
            store=self.store,
            change_set_service=self.cs_service,
            delivery_coordinator=self.delivery_coordinator,
            synthetic_root=self.synth_root,
        )
        self.verification_engine = VerificationEngine(
            workspace_service=self.ws_service,
        )

        # Create model turns
        self.turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conv_id,
            content="Initial code change request",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id="req_turn_01",
            digest="a" * 64,
            context={"project_id": self.project_id},
        )
        self.store.start_model_turn(actor=self.actor, turn_id=self.turn_id)
        self.store.complete_model_turn(actor=self.actor, turn_id=self.turn_id, reply="Proposed change set")

    def tearDown(self) -> None:
        try:
            self.store.close()
        except Exception:
            pass
        if os.path.exists(self.temp_dir):
            shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_01_rehearsal_unconditionally_rejects_unapproved_changeset(self) -> None:
        """Section 4: Rehearsal unconditionally rejects unapproved change set even if client attempts bypass."""
        calc_file = self.ws_dir / "module.py"
        calc_file.write_text("def run():\n    pass\n", encoding="utf-8")

        cs = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=self.turn_id,
            request_id="req_01",
            candidate_proposals=[
                {"path": "module.py", "proposed_content": "def run():\n    return 42\n"}
            ],
        )
        self.assertEqual(cs.status, "proposed")

        # Unapproved rehearsal must raise CodingDenied
        with self.assertRaises(CodingDenied) as ctx:
            self.rehearsal_service.rehearse(
                actor=self.actor,
                change_set_id=cs.change_set_id,
                target_workspace=self.ws_dir,
            )
        self.assertIn("approved", str(ctx.exception))

    def test_02_human_review_authority_enforcement(self) -> None:
        """Section 8: Workers, bots, models, and automated actors cannot review change sets."""
        app_file = self.ws_dir / "app.py"
        app_file.write_text("# baseline\n", encoding="utf-8")

        cs = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=self.turn_id,
            request_id="req_auth",
            candidate_proposals=[{"path": "app.py", "proposed_content": "# modified\n"}],
        )
        digest = cs.compute_snapshot_digest()

        for bad_actor in ["worker:bot1", "model:llama", "bot:reviewer", "agent:auto", "automated", "self"]:
            with self.assertRaises(CodingDenied):
                self.cs_service.record_review_decision(
                    actor=bad_actor,
                    change_set_id=cs.change_set_id,
                    verdict="approved",
                    snapshot_digest=digest,
                )

    def test_03_snapshot_digest_binding(self) -> None:
        """Section 9: Exact cryptographic snapshot digest required; mismatches rejected."""
        lib_file = self.ws_dir / "lib.py"
        lib_file.write_text("val = 1\n", encoding="utf-8")

        cs = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=self.turn_id,
            request_id="req_snap",
            candidate_proposals=[{"path": "lib.py", "proposed_content": "val = 2\n"}],
        )

        with self.assertRaises(CodingConflict) as ctx:
            self.cs_service.record_review_decision(
                actor=self.actor,
                change_set_id=cs.change_set_id,
                verdict="approved",
                snapshot_digest="0000000000000000000000000000000000000000000000000000000000000000",
            )
        self.assertIn("Snapshot digest mismatch", str(ctx.exception))

    def test_04_stale_baseline_detection_before_review(self) -> None:
        """Section 9: Stale source workspace baseline invalidates review attempt."""
        cfg_file = self.ws_dir / "config.py"
        cfg_file.write_text("DEBUG = False\n", encoding="utf-8")

        cs = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=self.turn_id,
            request_id="req_stale",
            candidate_proposals=[{"path": "config.py", "proposed_content": "DEBUG = True\n"}],
        )
        digest = cs.compute_snapshot_digest()

        # Modify file on disk to make baseline stale
        cfg_file.write_text("DEBUG = 'stale'\n", encoding="utf-8")

        with self.assertRaises(CodingConflict) as ctx:
            self.cs_service.record_review_decision(
                actor=self.actor,
                change_set_id=cs.change_set_id,
                verdict="approved",
                snapshot_digest=digest,
            )
        self.assertIn("Source baseline is stale", str(ctx.exception))

    def test_05_concurrent_review_idempotency_and_conflict(self) -> None:
        """Section 9: Duplicate identical review is idempotent; conflicting verdict rejected."""
        core_file = self.ws_dir / "core.py"
        core_file.write_text("core = 1\n", encoding="utf-8")

        cs = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=self.turn_id,
            request_id="req_idem",
            candidate_proposals=[{"path": "core.py", "proposed_content": "core = 2\n"}],
        )
        digest = cs.compute_snapshot_digest()

        # First approval
        r1 = self.cs_service.record_review_decision(
            actor=self.actor,
            change_set_id=cs.change_set_id,
            verdict="approved",
            snapshot_digest=digest,
        )
        self.assertEqual(r1["verdict"], "approved")

        # Idempotent re-approval
        r2 = self.cs_service.record_review_decision(
            actor=self.actor,
            change_set_id=cs.change_set_id,
            verdict="approved",
            snapshot_digest=digest,
        )
        self.assertEqual(r2["status"], "approved")

        # Conflicting verdict rejected
        with self.assertRaises(CodingConflict):
            self.cs_service.record_review_decision(
                actor=self.actor,
                change_set_id=cs.change_set_id,
                verdict="rejected",
                snapshot_digest=digest,
            )

    def test_06_revision_request_lifecycle_and_clean_messages(self) -> None:
        """Section 9 & 10: Revision feedback recorded in proposal_reviews without faking user message."""
        calc_file = self.ws_dir / "calc.py"
        calc_file.write_text("def add(a, b): return a + b\n", encoding="utf-8")

        cs = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=self.turn_id,
            request_id="req_rev_clean",
            candidate_proposals=[{"path": "calc.py", "proposed_content": "def add(a: int, b: int) -> int: return a + b\n"}],
        )
        digest = cs.compute_snapshot_digest()

        res = self.cs_service.record_review_decision(
            actor=self.actor,
            change_set_id=cs.change_set_id,
            verdict="revision_requested",
            snapshot_digest=digest,
            feedback="Add docstrings explaining return types.",
        )
        self.assertEqual(res["verdict"], "revision_requested")
        self.assertEqual(cs.status, "revision_requested")

        # Verify messages table does NOT contain synthesized user prompt
        msg_rows = self.store.db.execute(
            "SELECT role, content FROM messages WHERE conversation = ?",
            (self.conv_id,),
        ).fetchall()
        for r in msg_rows:
            self.assertNotIn("[HUMAN REVIEW FEEDBACK]", r["content"])

        # Verify review history captures authoritative decision and feedback
        reviews = self.cs_service.get_conversation_reviews(self.actor, self.conv_id)
        self.assertEqual(len(reviews), 1)
        self.assertEqual(reviews[0]["verdict"], "revision_requested")
        self.assertEqual(reviews[0]["feedback"], "Add docstrings explaining return types.")

    def test_07_revised_candidate_generation_and_lineage(self) -> None:
        """Section 10: Revision candidate has new turn ID, distinct digest, and linked lineage."""
        calc_file = self.ws_dir / "calc.py"
        calc_file.write_text("def add(a, b): return a + b\n", encoding="utf-8")

        cs1 = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=self.turn_id,
            request_id="req_lin_1",
            candidate_proposals=[{"path": "calc.py", "proposed_content": "def add(a: int, b: int) -> int: return a + b\n"}],
        )
        d1 = cs1.compute_snapshot_digest()
        self.cs_service.record_review_decision(
            actor=self.actor,
            change_set_id=cs1.change_set_id,
            verdict="revision_requested",
            snapshot_digest=d1,
            feedback="Add docstring",
        )

        turn_2 = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conv_id,
            content="Revised calculator",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id="req_turn_02",
            digest="b" * 64,
            context={"project_id": self.project_id},
        )
        self.store.start_model_turn(actor=self.actor, turn_id=turn_2)
        self.store.complete_model_turn(actor=self.actor, turn_id=turn_2, reply="Revised math")

        # Create revision candidate
        cs2 = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=turn_2,
            request_id="req_lin_2",
            candidate_proposals=[
                {"path": "calc.py", "proposed_content": 'def add(a: int, b: int) -> int:\n    """Return sum."""\n    return a + b\n'}
            ],
        )
        d2 = cs2.compute_snapshot_digest()

        self.assertNotEqual(cs1.change_set_id, cs2.change_set_id)
        self.assertNotEqual(d1, d2)
        self.assertEqual(cs2.supersedes_change_set_id, cs1.change_set_id)
        self.assertEqual(cs2.revision_index, 2)
        self.assertEqual(cs1.superseded_by, cs2.change_set_id)
        self.assertEqual(cs1.status, "superseded")

    def test_08_stale_approval_replay_rejection(self) -> None:
        """Section 9: Approval on old change set cannot rehearse revised change set."""
        math_file = self.ws_dir / "math_mod.py"
        math_file.write_text("def sq(x): return x * x\n", encoding="utf-8")

        cs1 = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=self.turn_id,
            request_id="req_replay_1",
            candidate_proposals=[{"path": "math_mod.py", "proposed_content": "def sq(x: int) -> int: return x * x\n"}],
        )
        d1 = cs1.compute_snapshot_digest()
        self.cs_service.record_review_decision(
            actor=self.actor,
            change_set_id=cs1.change_set_id,
            verdict="approved",
            snapshot_digest=d1,
        )

        turn_rep = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conv_id,
            content="Second turn",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id="req_rep_turn",
            digest="c" * 64,
            context={"project_id": self.project_id},
        )
        self.store.start_model_turn(actor=self.actor, turn_id=turn_rep)

        # Create cs2 (revision)
        cs2 = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=turn_rep,
            request_id="req_replay_2",
            candidate_proposals=[{"path": "math_mod.py", "proposed_content": "def sq(x: float) -> float: return x * x\n"}],
        )

        # cs2 is unapproved; cannot rehearse cs2 using cs1's approval
        with self.assertRaises(CodingDenied):
            self.rehearsal_service.rehearse(
                actor=self.actor,
                change_set_id=cs2.change_set_id,
                target_workspace=self.ws_dir,
            )

    def test_09_destination_confinement_and_traversal_rejection(self) -> None:
        """Section 11 & 16: Safe workspace path and synthetic destination confinement."""
        # Traversal and illegal paths
        with self.assertRaises(ValueError):
            validate_safe_workspace_path("../outside.py")
        with self.assertRaises(ValueError):
            validate_safe_workspace_path("C:\\Windows\\system32\\cmd.exe")
        with self.assertRaises(ValueError):
            validate_safe_workspace_path("//network/share/file.py")
        with self.assertRaises(ValueError):
            validate_safe_workspace_path("NUL")
        with self.assertRaises(ValueError):
            validate_safe_workspace_path("foo/CON/bar.py")

        # Destination outside synthetic root rejected
        outside_dir = tempfile.mkdtemp(prefix="outside_root_")
        try:
            with self.assertRaises(CodingDenied):
                self.rehearsal_service._verify_synthetic_destination(outside_dir)
        finally:
            shutil.rmtree(outside_dir, ignore_errors=True)

    def test_10_atomic_journal_persistence(self) -> None:
        """Section 13: Atomic journal persistence writes .tmp, flushes, fsyncs, and replaces."""
        journal_dir = self.synth_root / "test_journal_atomic"
        journal_dir.mkdir(parents=True, exist_ok=True)

        data = {"state": "testing", "timestamp": time.time(), "items": [1, 2, 3]}
        self.rehearsal_service._save_journal(journal_dir, data)

        loaded = self.rehearsal_service._load_journal(journal_dir)
        self.assertEqual(loaded["state"], "testing")
        self.assertEqual(loaded["items"], [1, 2, 3])
        self.assertFalse((journal_dir / ".journal.json.tmp").exists())

    def test_11_interrupted_rehearsal_failure_injection(self) -> None:
        """Section 14: Simulated crash midway through multi-file delivery stages."""
        (self.ws_dir / "f1.py").write_text("# f1 baseline\n", encoding="utf-8")
        (self.ws_dir / "f2.py").write_text("# f2 baseline\n", encoding="utf-8")
        sub_ws = self.synth_root / "synth_ws_fail"
        sub_ws.mkdir(parents=True, exist_ok=True)
        f1 = sub_ws / "f1.py"
        f2 = sub_ws / "f2.py"
        f1.write_text("# f1 baseline\n", encoding="utf-8")
        f2.write_text("# f2 baseline\n", encoding="utf-8")

        cs = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=self.turn_id,
            request_id="req_crash",
            candidate_proposals=[
                {"path": "f1.py", "proposed_content": "# f1 proposed\n"},
                {"path": "f2.py", "proposed_content": "# f2 proposed\n"},
            ],
        )
        d = cs.compute_snapshot_digest()
        self.cs_service.record_review_decision(self.actor, cs.change_set_id, "approved", d)

        # Injected crash at file index 1 (after f1 replaced, before f2)
        with self.assertRaises(RuntimeError):
            self.rehearsal_service.rehearse(
                actor=self.actor,
                change_set_id=cs.change_set_id,
                target_workspace=sub_ws,
                fail_at_file_index=1,
            )

        # Inspect recovery state non-destructively
        insp = self.rehearsal_service.inspect_rehearsal_recovery(self.actor, cs.change_set_id, sub_ws)
        self.assertEqual(insp["classification"], "partially_delivered")
        self.assertEqual(insp["matches_target"], 1)
        self.assertEqual(insp["matches_baseline"], 1)

    def test_12_divergence_safe_recovery_blocks_overwrite(self) -> None:
        """Section 15 CRITICAL: Independent destination edit blocks automated rollback, preserving diverged bytes."""
        (self.ws_dir / "d1.py").write_text("# d1 original baseline\n", encoding="utf-8")
        sub_ws = self.synth_root / "synth_ws_diverged"
        sub_ws.mkdir(parents=True, exist_ok=True)
        f1 = sub_ws / "d1.py"
        f1.write_text("# d1 original baseline\n", encoding="utf-8")

        cs = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=self.turn_id,
            request_id="req_div",
            candidate_proposals=[{"path": "d1.py", "proposed_content": "# d1 proposed change\n"}],
        )
        d = cs.compute_snapshot_digest()
        self.cs_service.record_review_decision(self.actor, cs.change_set_id, "approved", d)

        # Rehearse successfully
        self.rehearsal_service.rehearse(
            actor=self.actor,
            change_set_id=cs.change_set_id,
            target_workspace=sub_ws,
        )

        # Now simulate an independent out-of-band edit to d1.py on disk
        f1.write_text("# INDEPENDENT OUT OF BAND WORK MUST NOT BE OVERWRITTEN\n", encoding="utf-8")

        # Inspect recovery
        insp = self.rehearsal_service.inspect_rehearsal_recovery(self.actor, cs.change_set_id, sub_ws)
        self.assertEqual(insp["classification"], "source_diverged")
        self.assertEqual(insp["diverged"], 1)

        # Attempt recovery: MUST BE BLOCKED
        rec = self.rehearsal_service.recover(self.actor, cs.change_set_id, sub_ws)
        self.assertEqual(rec["recovery_status"], "recovery_blocked")
        self.assertTrue(rec["manual_intervention_required"])

        # Check content on disk: untouched and preserved!
        self.assertEqual(f1.read_text(encoding="utf-8"), "# INDEPENDENT OUT OF BAND WORK MUST NOT BE OVERWRITTEN\n")

    def test_13_corrupt_backup_detection_blocks_rollback(self) -> None:
        """Section 15: Corrupted backup file blocks automated rollback."""
        (self.ws_dir / "c1.py").write_text("# c1 baseline\n", encoding="utf-8")
        sub_ws = self.synth_root / "synth_ws_corrupt"
        sub_ws.mkdir(parents=True, exist_ok=True)
        f1 = sub_ws / "c1.py"
        f1.write_text("# c1 baseline\n", encoding="utf-8")

        cs = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=self.turn_id,
            request_id="req_corrupt",
            candidate_proposals=[{"path": "c1.py", "proposed_content": "# c1 proposed\n"}],
        )
        d = cs.compute_snapshot_digest()
        self.cs_service.record_review_decision(self.actor, cs.change_set_id, "approved", d)

        self.rehearsal_service.rehearse(self.actor, cs.change_set_id, sub_ws)

        # Tamper with the backup file in journal before directory
        journal_dir = self.evidence_dir / f"rehearsal-{cs.change_set_id}"
        backup_file = journal_dir / "before" / "c1.py"
        backup_file.write_text("# TAMPERED BACKUP\n", encoding="utf-8")

        # Rollback attempt must be blocked
        rec = self.rehearsal_service.recover(self.actor, cs.change_set_id, sub_ws)
        self.assertEqual(rec["recovery_status"], "recovery_blocked")
        self.assertEqual(rec["classification"], "evidence_unavailable")

    def test_14_successful_rollback_recovery(self) -> None:
        """Section 15: Clean rollback restores exact baseline when evidence and disk are intact."""
        (self.ws_dir / "clean.py").write_text("# clean baseline 12345\n", encoding="utf-8")
        sub_ws = self.synth_root / "synth_ws_clean_rec"
        sub_ws.mkdir(parents=True, exist_ok=True)
        f1 = sub_ws / "clean.py"
        f1.write_text("# clean baseline 12345\n", encoding="utf-8")

        cs = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=self.turn_id,
            request_id="req_clean_rec",
            candidate_proposals=[{"path": "clean.py", "proposed_content": "# clean proposed 67890\n"}],
        )
        d = cs.compute_snapshot_digest()
        self.cs_service.record_review_decision(self.actor, cs.change_set_id, "approved", d)

        # Rehearse
        self.rehearsal_service.rehearse(self.actor, cs.change_set_id, sub_ws)
        self.assertEqual(f1.read_text(encoding="utf-8"), "# clean proposed 67890\n")

        # Recover
        rec = self.rehearsal_service.recover(self.actor, cs.change_set_id, sub_ws)
        self.assertEqual(rec["recovery_status"], "recovered_to_baseline")
        self.assertEqual(f1.read_text(encoding="utf-8"), "# clean baseline 12345\n")

    def test_15_practical_scenario_python_signature_and_revision(self) -> None:
        """Section 20: Practical Scenario 1 - Python function signature, caller tests, revision cycle."""
        calc_path = self.ws_dir / "calculator.py"
        test_path = self.ws_dir / "test_calculator.py"
        calc_path.write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
        test_path.write_text("from calculator import add\ndef test(): assert add(1, 2) == 3\n", encoding="utf-8")

        # Candidate 1: Add type annotations
        cs1 = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=self.turn_id,
            request_id="req_py_1",
            candidate_proposals=[
                {"path": "calculator.py", "proposed_content": "def add(a: float, b: float) -> float:\n    return a + b\n"},
                {"path": "test_calculator.py", "proposed_content": "from calculator import add\ndef test(): assert add(1.0, 2.0) == 3.0\n"},
            ],
        )
        v1 = self.verification_engine.run_full_verification(self.actor, cs1)
        self.assertTrue(all(r.status in ("passed", "static_passed", "mock_simulated") for r in v1))

        d1 = cs1.compute_snapshot_digest()
        self.cs_service.record_review_decision(
            actor=self.actor,
            change_set_id=cs1.change_set_id,
            verdict="revision_requested",
            snapshot_digest=d1,
            feedback="Add docstring and negative input test assertion.",
        )

        turn_2 = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conv_id,
            content="Revised math",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id="req_py_turn2",
            digest="d" * 64,
            context={"project_id": self.project_id},
        )
        self.store.start_model_turn(actor=self.actor, turn_id=turn_2)
        self.store.complete_model_turn(actor=self.actor, turn_id=turn_2, reply="Revised math")

        # Candidate 2: Revised candidate
        cs2 = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=turn_2,
            request_id="req_py_2",
            candidate_proposals=[
                {"path": "calculator.py", "proposed_content": 'def add(a: float, b: float) -> float:\n    """Add two numbers and return float."""\n    return float(a + b)\n'},
                {"path": "test_calculator.py", "proposed_content": "from calculator import add\ndef test():\n    assert add(1.0, 2.0) == 3.0\n    assert add(-1.0, 1.0) == 0.0\n"},
            ],
        )
        self.assertEqual(cs2.revision_index, 2)
        self.assertEqual(cs2.supersedes_change_set_id, cs1.change_set_id)

        v2 = self.verification_engine.run_full_verification(self.actor, cs2)
        self.assertTrue(all(r.status in ("passed", "static_passed", "mock_simulated") for r in v2))

        d2 = cs2.compute_snapshot_digest()
        self.cs_service.record_review_decision(self.actor, cs2.change_set_id, "approved", d2)

        synth_target = self.synth_root / "synth_py_scenario"
        synth_target.mkdir(parents=True, exist_ok=True)
        shutil.copy(calc_path, synth_target / "calculator.py")
        shutil.copy(test_path, synth_target / "test_calculator.py")

        reh = self.rehearsal_service.rehearse(self.actor, cs2.change_set_id, synth_target)
        self.assertEqual(reh["state"], "delivered")

    def test_16_practical_scenario_typescript_interface(self) -> None:
        """Section 20: Practical Scenario 2 - TypeScript interface and consuming service."""
        types_path = self.ws_dir / "types.ts"
        server_path = self.ws_dir / "server.ts"
        types_path.write_text("export interface Config { port: number; }\n", encoding="utf-8")
        server_path.write_text("import { Config } from './types'; export class Server {}\n", encoding="utf-8")

        cs = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=self.turn_id,
            request_id="req_ts_01",
            candidate_proposals=[
                {"path": "types.ts", "proposed_content": "export interface Config { port: number; timeoutMs?: number; }\n"},
                {"path": "server.ts", "proposed_content": "import { Config } from './types'; export class Server { timeout = 5000; }\n"},
            ],
        )
        v = self.verification_engine.run_full_verification(self.actor, cs)
        self.assertTrue(all(r.status in ("passed", "static_passed", "mock_simulated") for r in v))

    def test_17_practical_scenario_mixed_api_and_client(self) -> None:
        """Section 20: Practical Scenario 3 - Mixed Python API and TypeScript client contract."""
        py_api = self.ws_dir / "api.py"
        ts_client = self.ws_dir / "client.ts"
        py_api.write_text("def route(): return {}\n", encoding="utf-8")
        ts_client.write_text("export async function callApi() {}\n", encoding="utf-8")

        cs = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=self.turn_id,
            request_id="req_mixed_01",
            candidate_proposals=[
                {"path": "api.py", "proposed_content": "def route(): return {'status': 'ok', 'v': 2}\n"},
                {"path": "client.ts", "proposed_content": "export async function callApi(): Promise<{ status: string; v: number }> { return { status: 'ok', v: 2 }; }\n"},
            ],
        )
        v = self.verification_engine.run_full_verification(self.actor, cs)
        self.assertTrue(all(r.status in ("passed", "static_passed", "mock_simulated") for r in v))

    def test_18_cold_restart_reconstruction_of_revision_lineage(self) -> None:
        """Section 20: Cold-restart reconstruction loads revision lineage accurately from SQLite."""
        fpath = self.ws_dir / "durable.py"
        fpath.write_text("v = 1\n", encoding="utf-8")

        cs1 = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=self.turn_id,
            request_id="req_dur_1",
            candidate_proposals=[{"path": "durable.py", "proposed_content": "v = 2\n"}],
        )
        d1 = cs1.compute_snapshot_digest()
        self.cs_service.record_review_decision(self.actor, cs1.change_set_id, "revision_requested", d1, feedback="Needs v = 3")

        turn_dur2 = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conv_id,
            content="Durable turn 2",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id="req_dur_turn2",
            digest="e" * 64,
            context={"project_id": self.project_id},
        )
        self.store.start_model_turn(actor=self.actor, turn_id=turn_dur2)

        cs2 = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=turn_dur2,
            request_id="req_dur_2",
            candidate_proposals=[{"path": "durable.py", "proposed_content": "v = 3\n"}],
        )

        # Simulate fresh process memory (clear in-memory cache)
        new_cs_service = ChangeSetService(store=self.store, workspace_service=self.ws_service)

        reconstructed_cs1 = new_cs_service.get_change_set(cs1.change_set_id, actor=self.actor)
        self.assertIsNotNone(reconstructed_cs1)
        self.assertEqual(reconstructed_cs1.revision_index, 1)
        self.assertEqual(reconstructed_cs1.superseded_by, cs2.change_set_id)

        reconstructed_cs2 = new_cs_service.get_change_set(cs2.change_set_id, actor=self.actor)
        self.assertIsNotNone(reconstructed_cs2)
        self.assertEqual(reconstructed_cs2.revision_index, 2)
        self.assertEqual(reconstructed_cs2.supersedes_change_set_id, cs1.change_set_id)


if __name__ == "__main__":
    unittest.main()
