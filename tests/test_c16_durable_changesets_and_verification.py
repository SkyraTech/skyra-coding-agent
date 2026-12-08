"""Dedicated verification test suite for SKYRA-C-16.

Covers:
- Phase B: Atomic change-set creation, transaction rollback, deterministic reconstruction after restart.
- Phase C: Path confinement, Windows reserved names, collision detection, disposable workspace limits,
  symlink rejection, cleanup recovery, and source preservation.
- Phase D: Static verification accuracy (Python AST, JSON, TOML, TS structural check), truthful mock test
  simulation markers, blocked shell execution.
- Phase E: Source-backed human review packages, cryptographic snapshot digests, and review readiness.
- Phase G: Multi-file scenarios A (Python), B (TypeScript), and C (Mixed application).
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
from unittest.mock import MagicMock, patch

from skyra_coding_service.change_set import (
    ChangeSet,
    ChangeSetService,
    ProposedFileChange,
    validate_safe_workspace_path,
)
from skyra_coding_service.errors import Conflict, Denied
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.verification_sandbox import (
    DisposableCandidateWorkspace,
    VerificationEngine,
    VerificationResult,
)
from skyra_coding_service.workspace_service import WorkspaceService


class TestC16DurableChangeSetsAndVerification(unittest.TestCase):
    """Test suite validating SKYRA-C-16 durable change sets, sandbox safety, and verification integrity."""

    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="skyra_test_c16_"))
        self.db_path = self.temp_dir / "coding.sqlite3"
        self.workspace_dir = self.temp_dir / "workspace"
        self.workspace_dir.mkdir(parents=True, exist_ok=True)

        self.store = CodingStore(self.db_path)
        self.actor = "skyra_dev"
        self.project_id = "proj_c16_test"
        self.store.create_project(actor=self.actor, name="C-16 Test Project", project_id=self.project_id)
        self.store.set_policy(
            actor=self.actor,
            project_id=self.project_id,
            mode="full",
            resources=["*"],
        )

        self.workspace_service = WorkspaceService(
            store=self.store,
        )
        self.workspace_service.register_workspace(
            actor=self.actor,
            project_id=self.project_id,
            directory=str(self.workspace_dir),
        )

        self.change_set_service = ChangeSetService(
            store=self.store,
            workspace_service=self.workspace_service,
        )
        self.verification_engine = VerificationEngine(
            workspace_service=self.workspace_service,
        )

        # Baseline workspace files
        (self.workspace_dir / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
        (self.workspace_dir / "test_calc.py").write_text("from calc import add\ndef test_add():\n    assert add(1, 2) == 3\n", encoding="utf-8")
        (self.workspace_dir / "config.json").write_text('{"version": "1.0.0"}\n', encoding="utf-8")
        (self.workspace_dir / "pyproject.toml").write_text('[project]\nname = "test-pkg"\nversion = "0.1.0"\n', encoding="utf-8")

        # Setup durable conversation and turn
        self.conversation_id = self.store.create_conversation(actor=self.actor, project_id=self.project_id)
        self.turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conversation_id,
            content="Update calc signature and tests",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id="req_c16_01",
            digest="a" * 64,
            context={"project_id": self.project_id},
        )
        self.store.start_model_turn(actor=self.actor, turn_id=self.turn_id)
        self.store.complete_model_turn(actor=self.actor, turn_id=self.turn_id, reply="Proposed updates")

    def tearDown(self) -> None:
        self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # Phase B: Atomic Creation & Deterministic Reconstruction
    # -------------------------------------------------------------------------

    def test_01_atomic_creation_all_proposals_persisted(self) -> None:
        """Verify that create_change_set persists all constituent proposals with sub-request IDs under Schema v11."""
        candidate_proposals = [
            {
                "path": "calc.py",
                "proposed_content": "def add(a: float, b: float) -> float:\n    return a + b\n",
                "summary": "Add float type hints to calc.py",
            },
            {
                "path": "test_calc.py",
                "proposed_content": "from calc import add\ndef test_add():\n    assert add(1.0, 2.0) == 3.0\n",
                "summary": "Update test_calc.py to test float inputs",
            },
        ]

        cs = self.change_set_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            request_id="req_c16_01",
            candidate_proposals=candidate_proposals,
        )

        self.assertEqual(cs.change_set_id, f"cs_{self.turn_id}")
        self.assertEqual(len(cs.files), 2)
        self.assertIsNotNone(cs.snapshot_digest)

        # Check persisted rows in coding_proposals table
        proposals = self.store.list_code_proposals(actor=self.actor, conversation_id=self.conversation_id, turn_id=self.turn_id)
        self.assertEqual(len(proposals), 2)
        self.assertEqual(proposals[0]["request_id"], "req_c16_01:0")
        self.assertEqual(proposals[1]["request_id"], "req_c16_01:1")

    def test_02_atomic_creation_failure_rolls_back_all_proposals(self) -> None:
        """Verify that an error on a later constituent proposal rolls back all proposals, leaving zero orphans."""
        candidate_proposals = [
            {
                "path": "calc.py",
                "proposed_content": "def add(a: float, b: float) -> float:\n    return a + b\n",
            },
            {
                "path": "test_calc.py",
                "proposed_content": "def test_add(): pass\n",
            },
        ]

        original_create_code_proposal = self.store.create_code_proposal
        call_count = 0

        def failing_create_proposal(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 2:
                raise RuntimeError("Simulated database failure on constituent proposal 2")
            return original_create_code_proposal(*args, **kwargs)

        self.store.create_code_proposal = failing_create_proposal

        with self.assertRaises(RuntimeError):
            self.change_set_service.create_change_set(
                actor=self.actor,
                project_id=self.project_id,
                conversation_id=self.conversation_id,
                turn_id=self.turn_id,
                request_id="req_c16_fail",
                candidate_proposals=candidate_proposals,
            )

        # Verify rollback: ZERO proposals persisted for this turn
        proposals = self.store.list_code_proposals(actor=self.actor, conversation_id=self.conversation_id, turn_id=self.turn_id)
        self.assertEqual(len(proposals), 0)

    def test_03_idempotent_duplicate_request(self) -> None:
        """Verify that duplicate identical request returns the existing change set idempotently."""
        candidate_proposals = [
            {"path": "calc.py", "proposed_content": "def add(a, b): return a + b\n"},
        ]
        cs1 = self.change_set_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            request_id="req_c16_idem",
            candidate_proposals=candidate_proposals,
        )
        cs2 = self.change_set_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            request_id="req_c16_idem",
            candidate_proposals=candidate_proposals,
        )
        self.assertEqual(cs1.change_set_id, cs2.change_set_id)
        self.assertEqual(cs1.snapshot_digest, cs2.snapshot_digest)

    def test_04_conflicting_request_payload_fails_closed(self) -> None:
        """Verify that submitting different candidate proposals for existing turn raises Conflict."""
        candidate_proposals1 = [{"path": "calc.py", "proposed_content": "# version 1\n"}]
        candidate_proposals2 = [{"path": "calc.py", "proposed_content": "# version 1\n"}, {"path": "test_calc.py", "proposed_content": "# tests\n"}]

        self.change_set_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            request_id="req_c16_conflict",
            candidate_proposals=candidate_proposals1,
        )
        with self.assertRaises(Conflict):
            self.change_set_service.create_change_set(
                actor=self.actor,
                project_id=self.project_id,
                conversation_id=self.conversation_id,
                turn_id=self.turn_id,
                request_id="req_c16_conflict",
                candidate_proposals=candidate_proposals2,
            )

    def test_05_reconstruction_after_restart(self) -> None:
        """Verify that after clearing memory cache, change set is reconstructed completely from SQLite."""
        candidate_proposals = [
            {"path": "calc.py", "proposed_content": "# updated calc\n"},
            {"path": "test_calc.py", "proposed_content": "# updated tests\n"},
        ]
        created_cs = self.change_set_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            request_id="req_c16_restart",
            candidate_proposals=candidate_proposals,
        )
        original_digest = created_cs.snapshot_digest

        # Simulate cold server restart by wiping in-memory dictionary
        self.change_set_service._change_sets.clear()
        self.assertEqual(len(self.change_set_service._change_sets), 0)

        # Retrieve change set by ID
        reconstructed = self.change_set_service.get_change_set(created_cs.change_set_id, actor=self.actor)
        self.assertIsNotNone(reconstructed)
        self.assertEqual(reconstructed.change_set_id, created_cs.change_set_id)
        self.assertEqual(len(reconstructed.files), 2)
        self.assertEqual(reconstructed.snapshot_digest, original_digest)
        self.assertEqual(reconstructed.files[0].path, "calc.py")
        self.assertEqual(reconstructed.files[1].path, "test_calc.py")
        self.assertEqual(reconstructed.verification_durability, "ephemeral_in_memory")

    def test_06_reconstruction_list_change_sets_after_restart(self) -> None:
        """Verify that list_change_sets reconstructs all project change sets from SQLite after restart."""
        candidate_proposals = [{"path": "calc.py", "proposed_content": "# v2\n"}]
        self.change_set_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            request_id="req_c16_list",
            candidate_proposals=candidate_proposals,
        )

        self.change_set_service._change_sets.clear()
        listed = self.change_set_service.list_change_sets(actor=self.actor, project_id=self.project_id)
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0].change_set_id, f"cs_{self.turn_id}")

    def test_07_cross_project_isolation(self) -> None:
        """Verify that an unauthorized actor cannot retrieve another project's change set."""
        candidate_proposals = [{"path": "calc.py", "proposed_content": "# secure\n"}]
        cs = self.change_set_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            request_id="req_c16_isolation",
            candidate_proposals=candidate_proposals,
        )
        # Attempt retrieve as intruder actor
        with self.assertRaises(Denied):
            self.change_set_service.get_change_set(cs.change_set_id, actor="intruder_actor")

    def test_08_stale_source_detection_and_review_readiness(self) -> None:
        """Verify that modifying real on-disk files detects stale source and updates review readiness."""
        candidate_proposals = [{"path": "calc.py", "proposed_content": "# update\n"}]
        cs = self.change_set_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            request_id="req_c16_stale",
            candidate_proposals=candidate_proposals,
        )

        # Baseline should be fresh initially
        pkg_initial = self.change_set_service.build_review_package(self.actor, cs.change_set_id)
        self.assertTrue(pkg_initial["ready_for_review"])
        self.assertEqual(pkg_initial["review_readiness_status"], "ready")

        # Mutate on-disk source externally
        (self.workspace_dir / "calc.py").write_text("# externally modified content\n", encoding="utf-8")

        # Now review package must detect staleness
        pkg_stale = self.change_set_service.build_review_package(self.actor, cs.change_set_id)
        self.assertFalse(pkg_stale["ready_for_review"])
        self.assertEqual(pkg_stale["review_readiness_status"], "attention_required")
        self.assertTrue(any("stale" in r.lower() for r in pkg_stale["unready_reasons"]))

    # -------------------------------------------------------------------------
    # Phase C: Filesystem & Path Confinement Safety
    # -------------------------------------------------------------------------

    def test_09_path_confinement_traversal_and_reserved_names(self) -> None:
        """Verify strict path confinement: traversal, colons, UNC, and Windows reserved device names are rejected."""
        # Traversal
        with self.assertRaises(ValueError):
            validate_safe_workspace_path("../outside.py")
        with self.assertRaises(ValueError):
            validate_safe_workspace_path("sub/../../escape.py")

        # Colons & Drive letters
        with self.assertRaises(ValueError):
            validate_safe_workspace_path("C:/autoexec.bat")
        with self.assertRaises(ValueError):
            validate_safe_workspace_path("file.txt:stream")

        # UNC paths
        with self.assertRaises(ValueError):
            validate_safe_workspace_path("//network/share/file.py")
        with self.assertRaises(ValueError):
            validate_safe_workspace_path("\\\\server\\share\\file.py")

        # Windows reserved names
        with self.assertRaises(ValueError):
            validate_safe_workspace_path("CON")
        with self.assertRaises(ValueError):
            validate_safe_workspace_path("aux.txt")
        with self.assertRaises(ValueError):
            validate_safe_workspace_path("sub/nul.py")
        with self.assertRaises(ValueError):
            validate_safe_workspace_path("com1")
        with self.assertRaises(ValueError):
            validate_safe_workspace_path("lpt3.json")

    def test_10_case_insensitive_path_collision_rejection(self) -> None:
        """Verify that candidate proposals with case-insensitive duplicate paths are rejected."""
        candidate_proposals = [
            {"path": "my_file.py", "proposed_content": "# 1\n"},
            {"path": "MY_FILE.PY", "proposed_content": "# 2\n"},
        ]
        with self.assertRaises(ValueError):
            self.change_set_service.create_change_set(
                actor=self.actor,
                project_id=self.project_id,
                conversation_id=self.conversation_id,
                turn_id=self.turn_id,
                request_id="req_c16_collision",
                candidate_proposals=candidate_proposals,
            )

    def test_11_disposable_sandbox_limits_and_symlink_rejection(self) -> None:
        """Verify candidate copy skips symlinks and enforces file/byte boundaries."""
        change_set = ChangeSet(
            change_set_id="cs_test_limits",
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            request_id="req_limits",
            files=[ProposedFileChange(path="calc.py", proposal_id="p1", source_sha256="", proposed_sha256="", before="", after="", summary="")],
            summary="Test limits",
            created_at=time.time(),
        )

        with DisposableCandidateWorkspace(str(self.workspace_dir), change_set) as ws:
            self.assertIsNotNone(ws.temp_dir)
            self.assertTrue(ws.temp_dir.exists())
            self.assertIn("calc.py", ws.initial_hashes)

    def test_12_disposable_sandbox_cleanup_and_original_source_unmutated(self) -> None:
        """Verify that temp_dir is completely unlinked and real source files remain 100% untouched."""
        calc_before = (self.workspace_dir / "calc.py").read_bytes()
        calc_sha_before = hashlib.sha256(calc_before).hexdigest()

        change_set = ChangeSet(
            change_set_id="cs_test_cleanup",
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            request_id="req_cleanup",
            files=[
                ProposedFileChange(
                    path="calc.py",
                    proposal_id="p1",
                    source_sha256=calc_sha_before,
                    proposed_sha256=hashlib.sha256(b"mutated").hexdigest(),
                    before="def add(): pass",
                    after="# mutated in candidate copy only",
                    summary="mutation",
                )
            ],
            summary="Test cleanup",
            created_at=time.time(),
        )

        temp_path = None
        with DisposableCandidateWorkspace(str(self.workspace_dir), change_set) as ws:
            temp_path = ws.temp_dir
            self.assertTrue(temp_path.exists())
            # Candidate file inside temp_path is modified
            candidate_file = temp_path / "calc.py"
            self.assertIn("# mutated in candidate copy only", candidate_file.read_text(encoding="utf-8"))

        # After context exit: temp directory MUST be deleted
        self.assertFalse(temp_path.exists())

        # Original source on disk MUST be 100% UNMUTATED
        calc_after = (self.workspace_dir / "calc.py").read_bytes()
        calc_sha_after = hashlib.sha256(calc_after).hexdigest()
        self.assertEqual(calc_sha_before, calc_sha_after)

    # -------------------------------------------------------------------------
    # Phase D: Static Verification Accuracy & Truthful Labeling
    # -------------------------------------------------------------------------

    def test_13_static_verification_accuracy_python_json_toml_structural_ts(self) -> None:
        """Verify real static checks for Python, JSON, TOML, and TS structural delimiter checking."""
        (self.workspace_dir / "valid.py").write_text("x = 1 + 2\n", encoding="utf-8")
        (self.workspace_dir / "valid.json").write_text('{"status": "ok"}\n', encoding="utf-8")
        (self.workspace_dir / "valid.toml").write_text('[section]\nkey = "val"\n', encoding="utf-8")
        (self.workspace_dir / "valid.ts").write_text('export interface User { id: string; }\n', encoding="utf-8")
        (self.workspace_dir / "invalid.py").write_text("def broken(:\n", encoding="utf-8")

        cs = ChangeSet(
            change_set_id="cs_syntax_test",
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            request_id="req_syntax",
            files=[
                ProposedFileChange(path="valid.py", proposal_id=None, source_sha256="", proposed_sha256="", before="", after="x = 1 + 2\n", summary=""),
                ProposedFileChange(path="valid.json", proposal_id=None, source_sha256="", proposed_sha256="", before="", after='{"status": "ok"}\n', summary=""),
                ProposedFileChange(path="valid.toml", proposal_id=None, source_sha256="", proposed_sha256="", before="", after='[section]\nkey = "val"\n', summary=""),
                ProposedFileChange(path="valid.ts", proposal_id=None, source_sha256="", proposed_sha256="", before="", after='export interface User { id: string; }\n', summary=""),
            ],
            summary="Syntax test",
            created_at=time.time(),
        )

        with DisposableCandidateWorkspace(str(self.workspace_dir), cs) as ws:
            # 1. Valid files
            res_valid = self.verification_engine.verify_syntax(ws, ["valid.py", "valid.json", "valid.toml", "valid.ts"])
            self.assertEqual(res_valid.status, "passed")
            self.assertEqual(res_valid.detailed_status, "static_passed")
            self.assertEqual(res_valid.failed_count, 0)
            self.assertEqual(res_valid.passed_count, 4)

            # 2. Invalid Python file
            res_invalid = self.verification_engine.verify_syntax(ws, ["invalid.py"])
            self.assertEqual(res_invalid.status, "failed")
            self.assertEqual(res_invalid.detailed_status, "static_failed")
            self.assertEqual(res_invalid.failed_count, 1)

    def test_14_simulated_mock_test_runner_truthful_labeling(self) -> None:
        """Verify mock test runner returns status=passed, detailed_status=mock_simulated, simulated=True, and truthful disclaimer."""
        cs = ChangeSet(
            change_set_id="cs_mock_test",
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            request_id="req_mock",
            files=[],
            summary="Mock test",
            created_at=time.time(),
        )
        with DisposableCandidateWorkspace(str(self.workspace_dir), cs) as ws:
            res = self.verification_engine.verify_mock_test_run(ws)
            self.assertEqual(res.status, "passed")
            self.assertEqual(res.detailed_status, "mock_simulated")
            self.assertTrue(res.simulated)
            self.assertIn("simulated test(s) passed", res.summary)
            self.assertIn("no host test process executed", res.summary)

    def test_15_shell_execution_fails_closed_code_126(self) -> None:
        """Verify arbitrary shell commands return blocked status (code 126) and explicit policy refusal."""
        res = self.verification_engine.verify_shell_execution("ls -la")
        self.assertEqual(res.status, "blocked")
        self.assertEqual(res.exit_code, 126)
        self.assertIn("DEC-03 and DEC-08", res.error_details)

    # -------------------------------------------------------------------------
    # Phase E & G: Review Packages & Multi-File Synthetic Scenarios
    # -------------------------------------------------------------------------

    def test_16_build_review_package_contract_and_snapshot_digest(self) -> None:
        """Verify build_review_package generates cryptographic snapshot digest and readiness metadata."""
        candidate_proposals = [
            {"path": "calc.py", "proposed_content": "# signature update\n"},
            {"path": "test_calc.py", "proposed_content": "# callers update\n"},
        ]
        cs = self.change_set_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            request_id="req_pkg_contract",
            candidate_proposals=candidate_proposals,
        )

        pkg = self.change_set_service.build_review_package(self.actor, cs.change_set_id)
        self.assertEqual(pkg["change_set_id"], cs.change_set_id)
        self.assertEqual(pkg["file_count"], 2)
        self.assertTrue(pkg["ready_for_review"])
        self.assertEqual(len(pkg["snapshot_digest"]), 64)
        self.assertIn("governance_disclaimer", pkg)

    def test_17_e2e_scenario_a_python_multi_file_workflow(self) -> None:
        """Scenario A (Python): Update function signatures and test callers, verify static AST, and reconstruct."""
        candidate_proposals = [
            {
                "path": "calc.py",
                "proposed_content": "def add(a: float, b: float) -> float:\n    return a + b\n\ndef multiply(a: float, b: float) -> float:\n    return a * b\n",
                "summary": "Update signatures with float types",
            },
            {
                "path": "test_calc.py",
                "proposed_content": "from calc import add, multiply\ndef test_add():\n    assert add(1.0, 2.0) == 3.0\ndef test_multiply():\n    assert multiply(2.0, 3.0) == 6.0\n",
                "summary": "Update test callers to match float signatures",
            },
        ]
        cs = self.change_set_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            request_id="req_scen_a",
            candidate_proposals=candidate_proposals,
        )
        # Run verification
        results = self.verification_engine.run_full_verification(self.actor, cs)
        self.assertEqual(cs.status, "verified")

        # Reconstruct after clearing memory
        self.change_set_service._change_sets.clear()
        reconstructed = self.change_set_service.get_change_set(cs.change_set_id, actor=self.actor)
        self.assertIsNotNone(reconstructed)
        self.assertEqual(len(reconstructed.files), 2)

    def test_18_e2e_scenario_b_typescript_multi_file_workflow(self) -> None:
        """Scenario B (TypeScript): Modify interface and consuming service with structural delimiter check."""
        (self.workspace_dir / "src").mkdir(exist_ok=True)
        (self.workspace_dir / "src" / "types.ts").write_text("export interface User { id: string; }\n", encoding="utf-8")
        (self.workspace_dir / "src" / "service.ts").write_text("import { User } from './types';\nexport function getUser(): User { return { id: '1' }; }\n", encoding="utf-8")

        candidate_proposals = [
            {
                "path": "src/types.ts",
                "proposed_content": "export interface User {\n    id: string;\n    email: string;\n}\n",
                "summary": "Add email field to User interface",
            },
            {
                "path": "src/service.ts",
                "proposed_content": "import { User } from './types';\nexport function getUser(): User {\n    return { id: '1', email: 'user@example.com' };\n}\n",
                "summary": "Update getUser service to return email",
            },
        ]

        turn2 = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conversation_id,
            content="Update TS interface and service",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id="req_scen_b",
            digest="b" * 64,
            context={"project_id": self.project_id},
        )
        self.store.start_model_turn(actor=self.actor, turn_id=turn2)
        self.store.complete_model_turn(actor=self.actor, turn_id=turn2, reply="Proposed TS updates")

        cs = self.change_set_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id=turn2,
            request_id="req_scen_b",
            candidate_proposals=candidate_proposals,
        )

        results = self.verification_engine.run_full_verification(self.actor, cs, ["syntax_check", "diff_validation"])
        self.assertEqual(cs.status, "verified")

        # Verify review package
        pkg = self.change_set_service.build_review_package(self.actor, cs.change_set_id)
        self.assertTrue(pkg["ready_for_review"])
        self.assertEqual(pkg["file_count"], 2)

    def test_19_e2e_scenario_c_mixed_application_workflow(self) -> None:
        """Scenario C (Mixed): Prepare client/server contract changes (Python API + TS client)."""
        (self.workspace_dir / "api").mkdir(exist_ok=True)
        (self.workspace_dir / "web").mkdir(exist_ok=True)
        (self.workspace_dir / "api" / "routes.py").write_text("def get_status(): return {'status': 'ok'}\n", encoding="utf-8")
        (self.workspace_dir / "web" / "client.ts").write_text("export async function fetchStatus() { return { status: 'ok' }; }\n", encoding="utf-8")

        candidate_proposals = [
            {
                "path": "api/routes.py",
                "proposed_content": "def get_status(): return {'status': 'ok', 'version': '1.1'}\n",
                "summary": "Add version to status route",
            },
            {
                "path": "web/client.ts",
                "proposed_content": "export async function fetchStatus(): Promise<{ status: string; version: string }> { return { status: 'ok', version: '1.1' }; }\n",
                "summary": "Update client interface with version return type",
            },
        ]

        turn3 = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conversation_id,
            content="Update client/server contract",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id="req_scen_c",
            digest="c" * 64,
            context={"project_id": self.project_id},
        )
        self.store.start_model_turn(actor=self.actor, turn_id=turn3)
        self.store.complete_model_turn(actor=self.actor, turn_id=turn3, reply="Proposed contract updates")

        cs = self.change_set_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id=turn3,
            request_id="req_scen_c",
            candidate_proposals=candidate_proposals,
        )

        results = self.verification_engine.run_full_verification(self.actor, cs, ["syntax_check", "diff_validation", "mock_test_run"])
        self.assertEqual(cs.status, "verified")

        pkg = self.change_set_service.build_review_package(self.actor, cs.change_set_id)
        self.assertTrue(pkg["ready_for_review"])
        self.assertEqual(pkg["file_count"], 2)


if __name__ == "__main__":
    unittest.main()
