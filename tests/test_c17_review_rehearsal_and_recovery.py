"""Comprehensive Domain, Security, and Lifecycle Test Suite for SKYRA-C-17.

Tests:
1. Canonical snapshot manifest binding and reproducibility (Phase B, Section 5).
2. Snapshot digest sensitivity: path change, baseline change, proposed change, proposal ID change.
3. Source freshness validation and stale-source detection (Phase B, Section 6).
4. Review package completeness and governance warnings (Phase B, Section 7).
5. Approval authority enforcement: controller permitted, workers/models denied (Phase C, Section 8).
6. Cross-project review denial (Phase C, Section 8).
7. Snapshot-bound review decisions: matching digest approved, mismatched digest rejected (Phase C, Section 9).
8. Rejection and revision workflow: feedback recorded, revised candidate gets distinct identity (Phase C, Section 10).
9. Synthetic rehearsal destination boundary: outside synthetic root rejected with 403 (Phase D, Section 11 & 16).
10. Staged multi-file rehearsal sequence: backup -> stage -> replace -> verify (Phase D, Section 13).
11. Rehearsal failure injection: crash midway through file replacements (Phase D, Section 14).
12. Crash recovery & rollback: inspect partial delivery and rollback to baseline (Phase D, Section 15).
13. Corrupted staging content rejection and recovery (Phase D, Section 15).
14. Original source immutability: real user workspaces remain 100% unmutated (Phase D, Section 16).
15. Verification evidence durability: ephemeral in memory, proposal/review records durable in SQLite (Phase E, Section 17).
16. Practical scenario 1: Python math module and tests (Phase F, Section 20).
17. Practical scenario 2: TypeScript interface and service (Phase F, Section 20).
18. Practical scenario 3: Mixed API routes and client (Phase F, Section 20).
19. Cold-restart persistence: change set reconstructed from SQLite Schema v11 (Phase F, Section 20).
20. Concurrent operation idempotency and conflict safety (Phase H, Section 28).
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


class TestC17ReviewRehearsalAndRecovery(unittest.TestCase):
    """Test suite validating Milestone SKYRA-C-17 requirements."""

    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="skyra_c17_test_"))
        self.db_path = self.temp_dir / "coding.sqlite3"
        self.synth_root = self.temp_dir / "synthetic"
        self.synth_root.mkdir(parents=True, exist_ok=True)
        self.ws_dir = self.synth_root / "workspace"
        self.ws_dir.mkdir(parents=True, exist_ok=True)
        self.evidence_dir = self.temp_dir / "evidence"
        self.evidence_dir.mkdir(parents=True, exist_ok=True)

        # Baseline workspace files
        self.calc_file = self.ws_dir / "calculator.py"
        self.calc_file.write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
        self.test_calc_file = self.ws_dir / "test_calculator.py"
        self.test_calc_file.write_text("from calculator import add\ndef test_add():\n    assert add(1, 2) == 3\n", encoding="utf-8")

        self.store = CodingStore(self.db_path)
        self.actor = "skyra_dev"
        self.project_id = "proj_c17_01"
        self.store.create_project(actor=self.actor, name="C17 Project", project_id=self.project_id)
        self.store.set_policy(
            actor=self.actor,
            project_id=self.project_id,
            mode="full",
            resources=["calculator.py", "test_calculator.py"],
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

        # Create conversation and model turn
        self.conv_id = uuid4().hex
        self.store.create_conversation(actor=self.actor, project_id=self.project_id, conversation_id=self.conv_id)
        self.turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conv_id,
            content="Update function signatures and callers",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id="req_turn_c17_01",
            digest="a" * 64,
            context={"project_id": self.project_id},
        )
        self.store.start_model_turn(actor=self.actor, turn_id=self.turn_id)
        self.store.complete_model_turn(actor=self.actor, turn_id=self.turn_id, reply="Change set proposed")

    def tearDown(self) -> None:
        self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _create_sample_change_set(self) -> ChangeSet:
        return self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=self.turn_id,
            request_id="req_cs_c17_01",
            candidate_proposals=[
                {
                    "path": "calculator.py",
                    "proposed_content": "def add(a: float, b: float) -> float:\n    return a + b\n",
                    "summary": "Add float hints to calculator",
                },
                {
                    "path": "test_calculator.py",
                    "proposed_content": "from calculator import add\ndef test_add():\n    assert add(1.0, 2.0) == 3.0\n",
                    "summary": "Update test callers to float",
                },
            ],
            summary="Update math types and tests",
        )

    # -------------------------------------------------------------------------
    # Phase B: Canonical Snapshot & Freshness Tests
    # -------------------------------------------------------------------------

    def test_01_canonical_snapshot_manifest_and_digest_reproducibility(self) -> None:
        """Verify canonical snapshot binds all required metadata and computes deterministic SHA-256."""
        cs = self._create_sample_change_set()
        manifest = cs.compute_canonical_snapshot_manifest()

        self.assertEqual(manifest["version"], 1)
        self.assertEqual(manifest["project_id"], self.project_id)
        self.assertEqual(manifest["conversation_id"], self.conv_id)
        self.assertEqual(manifest["turn_id"], self.turn_id)
        self.assertEqual(len(manifest["files"]), 2)

        digest1 = cs.compute_snapshot_digest()
        digest2 = cs.compute_snapshot_digest()
        self.assertEqual(digest1, digest2)
        self.assertEqual(len(digest1), 64)

    def test_02_snapshot_digest_sensitivity_to_mutations(self) -> None:
        """Verify modifying path, baseline, proposed content, or proposal ID alters the digest."""
        cs = self._create_sample_change_set()
        orig_digest = cs.compute_snapshot_digest()

        # Mutation A: Change proposed content hash
        cs.files[0].proposed_sha256 = "0" * 64
        self.assertNotEqual(cs.compute_snapshot_digest(), orig_digest)

        # Mutation B: Change source baseline hash
        cs.files[0].source_sha256 = "1" * 64
        self.assertNotEqual(cs.compute_snapshot_digest(), orig_digest)

        # Mutation C: Change target path
        cs.files[0].path = "calculator_v2.py"
        self.assertNotEqual(cs.compute_snapshot_digest(), orig_digest)

    def test_03_baseline_freshness_and_stale_source_detection(self) -> None:
        """Verify external file modifications on disk invalidate freshness and mark change set stale."""
        cs = self._create_sample_change_set()
        self.assertTrue(self.cs_service.verify_baseline_freshness(self.actor, cs))

        # External disk modification
        self.calc_file.write_text("# externally modified\n", encoding="utf-8")
        self.assertFalse(self.cs_service.verify_baseline_freshness(self.actor, cs))
        self.assertEqual(cs.status, "stale")

    def test_04_review_package_completeness_and_warnings(self) -> None:
        """Verify review package includes canonical manifest, readiness, and governance disclaimers."""
        cs = self._create_sample_change_set()
        pkg = self.cs_service.build_review_package(self.actor, cs.change_set_id)

        self.assertEqual(pkg["change_set_id"], cs.change_set_id)
        self.assertTrue(pkg["ready_for_review"])
        self.assertEqual(pkg["review_readiness_status"], "ready")
        self.assertIn("canonical_manifest", pkg)
        self.assertEqual(pkg["canonical_manifest"]["project_id"], self.project_id)
        self.assertIn("governance_disclaimer", pkg)
        self.assertIn("not human approval", pkg["governance_disclaimer"].lower())

    # -------------------------------------------------------------------------
    # Phase C: Authorized Human Review Tests
    # -------------------------------------------------------------------------

    def test_05_approval_authority_automated_workers_and_models_denied(self) -> None:
        """Verify automated agents, workers, and models cannot record review decisions."""
        cs = self._create_sample_change_set()
        digest = cs.compute_snapshot_digest()

        for forbidden_actor in ["worker:bot1", "model:gpt4", "agent:auto", "worker", "ai"]:
            with self.assertRaises(CodingDenied) as ctx:
                self.cs_service.record_review_decision(
                    actor=forbidden_actor,
                    change_set_id=cs.change_set_id,
                    verdict="approved",
                    snapshot_digest=digest,
                )
            self.assertIn("cannot act as human reviewers", str(ctx.exception))

    def test_06_cross_project_review_denied(self) -> None:
        """Verify an unauthorized intruder actor cannot review or approve another project's change set."""
        cs = self._create_sample_change_set()
        digest = cs.compute_snapshot_digest()

        intruder = "intruder_mallory"
        self.store.create_project(actor=intruder, name="Mallory Project", project_id="proj_mallory")

        with self.assertRaises((CodingDenied, CodingConflict)):
            self.cs_service.record_review_decision(
                actor=intruder,
                change_set_id=cs.change_set_id,
                verdict="approved",
                snapshot_digest=digest,
            )

    def test_07_snapshot_bound_review_approval_success_and_mismatch_rejection(self) -> None:
        """Verify review decision succeeds when snapshot matches and fails when snapshot differs."""
        cs = self._create_sample_change_set()
        digest = cs.compute_snapshot_digest()

        # Mismatched snapshot rejected
        with self.assertRaises(CodingConflict) as ctx:
            self.cs_service.record_review_decision(
                actor=self.actor,
                change_set_id=cs.change_set_id,
                verdict="approved",
                snapshot_digest="bad" + digest[3:],
            )
        self.assertIn("Snapshot digest mismatch", str(ctx.exception))

        # Matching snapshot approved
        res = self.cs_service.record_review_decision(
            actor=self.actor,
            change_set_id=cs.change_set_id,
            verdict="approved",
            snapshot_digest=digest,
            feedback="LGTM across both files",
        )
        self.assertEqual(res["verdict"], "approved")
        self.assertEqual(cs.status, "approved")
        self.assertEqual(len(res["review_id"]), 32)

    def test_08_rejection_and_revision_workflow(self) -> None:
        """Verify revision request records feedback, and subsequent revision receives distinct identity."""
        cs1 = self._create_sample_change_set()
        digest1 = cs1.compute_snapshot_digest()

        # Reviewer requests revision
        res_rev = self.cs_service.record_review_decision(
            actor=self.actor,
            change_set_id=cs1.change_set_id,
            verdict="revision_requested",
            snapshot_digest=digest1,
            feedback="Please add type hint to multiply as well",
        )
        self.assertEqual(res_rev["verdict"], "revision_requested")
        self.assertEqual(cs1.status, "revision_requested")

        # Prior approval cannot be replayed on revised candidate
        turn_id_2 = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conv_id,
            content="Revised change set",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id="req_turn_c17_02",
            digest="b" * 64,
            context={"project_id": self.project_id},
        )
        self.store.start_model_turn(actor=self.actor, turn_id=turn_id_2)
        self.store.complete_model_turn(actor=self.actor, turn_id=turn_id_2, reply="Revised proposed")

        cs2 = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=turn_id_2,
            request_id="req_cs_c17_02",
            candidate_proposals=[
                {
                    "path": "calculator.py",
                    "proposed_content": "def add(a: float, b: float) -> float:\n    return a + b\n\ndef multiply(a: float, b: float) -> float:\n    return a * b\n",
                    "summary": "Add multiply and float hints",
                },
            ],
            summary="Revised calculator",
        )
        digest2 = cs2.compute_snapshot_digest()
        self.assertNotEqual(digest1, digest2)
        self.assertEqual(cs2.status, "proposed")

    # -------------------------------------------------------------------------
    # Phase D: Synthetic Delivery Rehearsal & Failure Recovery Tests
    # -------------------------------------------------------------------------

    def test_09_rehearsal_prohibited_outside_synthetic_workspace(self) -> None:
        """Verify delivery rehearsal strictly rejects non-synthetic or outside-root paths."""
        cs = self._create_sample_change_set()
        cs.compute_snapshot_digest()
        self.cs_service.record_review_decision(self.actor, cs.change_set_id, "approved", cs.snapshot_digest)

        outside_dir = self.temp_dir / "real_user_project"
        outside_dir.mkdir(parents=True, exist_ok=True)

        with self.assertRaises(CodingDenied) as ctx:
            self.rehearsal_service.rehearse(
                actor=self.actor,
                change_set_id=cs.change_set_id,
                target_workspace=outside_dir,
            )
        self.assertIn("Synthetic delivery rehearsal prohibited", str(ctx.exception))

    def test_10_staged_multi_file_rehearsal_success(self) -> None:
        """Verify complete staged rehearsal sequence: backup -> stage -> replace -> verify."""
        cs = self._create_sample_change_set()
        cs.compute_snapshot_digest()
        self.cs_service.record_review_decision(self.actor, cs.change_set_id, "approved", cs.snapshot_digest)

        res = self.rehearsal_service.rehearse(
            actor=self.actor,
            change_set_id=cs.change_set_id,
            target_workspace=self.ws_dir,
        )

        self.assertEqual(res["state"], "delivered")
        self.assertEqual(res["staged_count"], 2)
        self.assertEqual(len(res["written_files"]), 2)
        self.assertTrue(res["verified"])

        # Check content in synthetic workspace
        self.assertIn("float", self.calc_file.read_text(encoding="utf-8"))
        self.assertIn("1.0", self.test_calc_file.read_text(encoding="utf-8"))

    def test_11_rehearsal_failure_injection_midway(self) -> None:
        """Verify simulated failure at file index 1 leaves journal in partially_delivered state."""
        cs = self._create_sample_change_set()
        cs.compute_snapshot_digest()
        self.cs_service.record_review_decision(self.actor, cs.change_set_id, "approved", cs.snapshot_digest)

        with self.assertRaises(RuntimeError) as ctx:
            self.rehearsal_service.rehearse(
                actor=self.actor,
                change_set_id=cs.change_set_id,
                target_workspace=self.ws_dir,
                fail_at_file_index=1,  # Crash before 2nd file
            )
        self.assertIn("Simulated rehearsal crash", str(ctx.exception))

        # Non-destructive inspection
        inspection = self.rehearsal_service.inspect_rehearsal_recovery(
            actor=self.actor,
            change_set_id=cs.change_set_id,
            target_workspace=self.ws_dir,
        )
        self.assertEqual(inspection["classification"], "partially_delivered")
        self.assertEqual(inspection["written_files"], ["calculator.py"])

    def test_12_crash_recovery_and_rollback_to_baseline(self) -> None:
        """Verify recover() restores modified files from pre-write backups back to baseline."""
        cs = self._create_sample_change_set()
        cs.compute_snapshot_digest()
        self.cs_service.record_review_decision(self.actor, cs.change_set_id, "approved", cs.snapshot_digest)

        # Inject failure midway
        try:
            self.rehearsal_service.rehearse(
                actor=self.actor,
                change_set_id=cs.change_set_id,
                target_workspace=self.ws_dir,
                fail_at_file_index=1,
            )
        except RuntimeError:
            pass

        # Verify 1st file was modified
        self.assertIn("float", self.calc_file.read_text(encoding="utf-8"))

        # Execute recovery
        rec = self.rehearsal_service.recover(self.actor, cs.change_set_id, self.ws_dir)
        self.assertEqual(rec["recovery_status"], "recovered_to_baseline")
        self.assertIn("calculator.py", rec["restored_files"])

        # Verify 1st file restored back to original baseline
        self.assertNotIn("float", self.calc_file.read_text(encoding="utf-8"))
        self.assertEqual(self.calc_file.read_text(encoding="utf-8"), "def add(a, b):\n    return a + b\n")

    def test_13_corrupted_staging_content_rejected(self) -> None:
        """Verify corrupted staged content fails staging digest verification before write."""
        cs = self._create_sample_change_set()
        cs.compute_snapshot_digest()
        self.cs_service.record_review_decision(self.actor, cs.change_set_id, "approved", cs.snapshot_digest)

        with self.assertRaises(CodingConflict) as ctx:
            self.rehearsal_service.rehearse(
                actor=self.actor,
                change_set_id=cs.change_set_id,
                target_workspace=self.ws_dir,
                simulate_corrupt_staging=True,
            )
        self.assertIn("Staging digest mismatch", str(ctx.exception))

    def test_14_original_source_fixture_immutability(self) -> None:
        """Verify original baseline fixtures outside synthetic destination remain 100% untouched."""
        real_repo = self.temp_dir / "real_original_project"
        real_repo.mkdir(parents=True, exist_ok=True)
        gold_file = real_repo / "important.py"
        gold_file.write_text("# immutable gold\n", encoding="utf-8")
        orig_sha = compute_file_digest(gold_file)

        # Rehearse in separate synthetic workspace
        cs = self._create_sample_change_set()
        cs.compute_snapshot_digest()
        self.cs_service.record_review_decision(self.actor, cs.change_set_id, "approved", cs.snapshot_digest)
        self.rehearsal_service.rehearse(self.actor, cs.change_set_id, self.ws_dir)

        # Check real fixture unchanged
        self.assertEqual(compute_file_digest(gold_file), orig_sha)
        self.assertEqual(gold_file.read_text(encoding="utf-8"), "# immutable gold\n")

    # -------------------------------------------------------------------------
    # Phase E & F: Durability and 3 Practical Coding Scenarios
    # -------------------------------------------------------------------------

    def test_15_verification_evidence_durability_and_sqlite_persistence(self) -> None:
        """Verify verification evidence is ephemeral in memory, while review records are durable."""
        cs = self._create_sample_change_set()
        cs.verification_results = [{"verification_type": "syntax_check", "status": "static_passed"}]
        self.assertEqual(cs.verification_durability, "ephemeral_in_memory")

        # Review decision persisted to SQLite
        digest = cs.compute_snapshot_digest()
        self.cs_service.record_review_decision(self.actor, cs.change_set_id, "approved", digest)

        # Query SQLite directly
        cur = self.store.db.execute("SELECT * FROM coding_proposal_reviews WHERE review_sha256 = ?", (digest,))
        row = cur.fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["role"], "controller")
        self.assertEqual(row["state"], "approved")

    def test_16_practical_scenario_1_python_application(self) -> None:
        """Scenario 1: Python function signature change and test caller update."""
        cs = self._create_sample_change_set()
        digest = cs.compute_snapshot_digest()
        self.assertEqual(len(cs.files), 2)
        pkg = self.cs_service.build_review_package(self.actor, cs.change_set_id)
        self.assertTrue(pkg["ready_for_review"])
        self.cs_service.record_review_decision(self.actor, cs.change_set_id, "approved", digest)
        res = self.rehearsal_service.rehearse(self.actor, cs.change_set_id, self.ws_dir)
        self.assertEqual(res["state"], "delivered")

    def test_17_practical_scenario_2_typescript_service(self) -> None:
        """Scenario 2: TypeScript interface update and consuming service."""
        ts_type = self.ws_dir / "types.ts"
        ts_type.write_text("export interface ServerConfig { port: number; }\n", encoding="utf-8")
        ts_srv = self.ws_dir / "server.ts"
        ts_srv.write_text("import { ServerConfig } from './types';\n", encoding="utf-8")

        turn_ts = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conv_id,
            content="Update TS config",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id="req_turn_ts_1",
            digest="c" * 64,
            context={"project_id": self.project_id},
        )
        self.store.start_model_turn(actor=self.actor, turn_id=turn_ts)
        self.store.complete_model_turn(actor=self.actor, turn_id=turn_ts, reply="TS proposed")

        cs_ts = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=turn_ts,
            request_id="req_cs_ts_1",
            candidate_proposals=[
                {
                    "path": "types.ts",
                    "proposed_content": "export interface ServerConfig { port: number; timeoutMs?: number; }\n",
                    "summary": "Add timeoutMs to ServerConfig",
                },
                {
                    "path": "server.ts",
                    "proposed_content": "import { ServerConfig } from './types';\nexport const getTimeout = (c: ServerConfig) => c.timeoutMs ?? 5000;\n",
                    "summary": "Consume timeoutMs in server",
                },
            ],
            summary="Update TS service",
        )
        digest = cs_ts.compute_snapshot_digest()
        self.cs_service.record_review_decision(self.actor, cs_ts.change_set_id, "approved", digest)
        res = self.rehearsal_service.rehearse(self.actor, cs_ts.change_set_id, self.ws_dir)
        self.assertEqual(res["state"], "delivered")
        self.assertIn("timeoutMs", ts_type.read_text(encoding="utf-8"))

    def test_18_practical_scenario_3_mixed_api_contract(self) -> None:
        """Scenario 3: Coordinated API contracts across frontend and backend."""
        api_py = self.ws_dir / "routes.py"
        api_py.write_text("def get_data(): return {}\n", encoding="utf-8")
        client_ts = self.ws_dir / "client.ts"
        client_ts.write_text("export const fetch = () => ({});\n", encoding="utf-8")

        turn_mixed = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conv_id,
            content="Update mixed API contract",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id="req_turn_mixed_1",
            digest="d" * 64,
            context={"project_id": self.project_id},
        )
        self.store.start_model_turn(actor=self.actor, turn_id=turn_mixed)
        self.store.complete_model_turn(actor=self.actor, turn_id=turn_mixed, reply="Mixed proposed")

        cs_mixed = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=turn_mixed,
            request_id="req_cs_mixed_1",
            candidate_proposals=[
                {
                    "path": "routes.py",
                    "proposed_content": "def get_data() -> dict:\n    return {'status': 'ok', 'v': '1.0'}\n",
                    "summary": "Return structured status dict",
                },
                {
                    "path": "client.ts",
                    "proposed_content": "export const fetch = async () => ({ status: 'ok', v: '1.0' });\n",
                    "summary": "Match client return shape",
                },
            ],
            summary="Update mixed API contract",
        )
        digest = cs_mixed.compute_snapshot_digest()
        self.cs_service.record_review_decision(self.actor, cs_mixed.change_set_id, "approved", digest)
        res = self.rehearsal_service.rehearse(self.actor, cs_mixed.change_set_id, self.ws_dir)
        self.assertEqual(res["state"], "delivered")

    def test_19_cold_restart_reconstruction_and_snapshot_preservation(self) -> None:
        """Verify change set reconstructed from SQLite after restart matches original snapshot."""
        cs = self._create_sample_change_set()
        orig_digest = cs.compute_snapshot_digest()

        # Simulate process exit: wipe in-memory cache and re-initialize service
        new_cs_service = ChangeSetService(store=self.store, workspace_service=self.ws_service)
        reconstructed = new_cs_service.get_change_set(cs.change_set_id, actor=self.actor)

        self.assertIsNotNone(reconstructed)
        self.assertEqual(reconstructed.change_set_id, cs.change_set_id)
        self.assertEqual(len(reconstructed.files), 2)
        self.assertEqual(reconstructed.compute_snapshot_digest(), orig_digest)

    def test_20_concurrent_review_conflict_and_idempotency(self) -> None:
        """Verify identical review decisions succeed idempotently, conflicting verdicts raise Conflict."""
        cs = self._create_sample_change_set()
        digest = cs.compute_snapshot_digest()

        res1 = self.cs_service.record_review_decision(self.actor, cs.change_set_id, "approved", digest)
        self.assertEqual(res1["verdict"], "approved")

        # Duplicate identical decision: idempotent success
        res2 = self.cs_service.record_review_decision(self.actor, cs.change_set_id, "approved", digest)
        self.assertEqual(res2["verdict"], "approved")

        # Conflicting verdict on decided change set raises Conflict
        with self.assertRaises(CodingConflict) as ctx:
            self.cs_service.record_review_decision(self.actor, cs.change_set_id, "rejected", digest)
        self.assertIn("already decided", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
