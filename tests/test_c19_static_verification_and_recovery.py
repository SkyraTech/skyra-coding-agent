"""Static Verification and Synthetic Recovery Hardening Test Suite (SKYRA-C-19 Phase G & H).

Architecture Gates & Invariants:
- DEC-03 strictly OPEN: Zero production persistence cutover.
- DEC-08 strictly OPEN: Zero touches to skyra-jarvis or skyra-log-hub.
- Real static checks: Python syntax compilation without execution, JSON, TOML, TS structure.
- Honest verification reporting: simulated=True, detailed_status="mock_simulated".
- Arbitrary shell execution strictly BLOCKED.
- Crash-consistent journal atomicity and divergence protection.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from skyra_coding_service.change_set import ChangeSetService
from skyra_coding_service.delivery_coordinator import DeliveryCoordinator
from skyra_coding_service.errors import Conflict as CodingConflict, Denied as CodingDenied
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.synthetic_rehearsal import SyntheticRehearsalService
from skyra_coding_service.verification_sandbox import (
    DisposableCandidateWorkspace,
    VerificationEngine,
)
from skyra_coding_service.workspace_service import WorkspaceService


class TestC19StaticVerificationAndRecovery(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="skyra_c19_verify_"))
        self.db_path = self.temp_dir / "coding.sqlite3"
        self.synth_root = self.temp_dir / "synthetic"
        self.synth_root.mkdir(parents=True, exist_ok=True)
        self.ws_dir = self.synth_root / "workspace"
        self.ws_dir.mkdir(parents=True, exist_ok=True)
        self.evidence_dir = self.temp_dir / "evidence"
        self.evidence_dir.mkdir(parents=True, exist_ok=True)

        self.store = CodingStore(self.db_path)
        self.actor = "developer_alice"
        self.project_id = "proj_c19_verify"
        self.conv_id = uuid4().hex

        self.store.create_project(
            actor=self.actor,
            project_id=self.project_id,
            name="C19 Verify Project",
        )
        self.store.set_policy(
            actor=self.actor,
            project_id=self.project_id,
            mode="full",
            resources=["calc.py", "data.json", "conf.toml", "index.ts", "bad.py", "bad.json", "bad.ts"],
        )
        self.store.create_conversation(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
        )

        (self.ws_dir / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
        (self.ws_dir / "data.json").write_text('{"status": "ok"}\n', encoding="utf-8")
        (self.ws_dir / "conf.toml").write_text('title = "App"\n[server]\nport = 8080\n', encoding="utf-8")
        (self.ws_dir / "index.ts").write_text("export const x: number = 42;\n", encoding="utf-8")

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
        self.verification_engine = VerificationEngine(workspace_service=self.ws_service)

    def tearDown(self) -> None:
        try:
            self.store.close()
        except Exception:
            pass
        if os.path.exists(self.temp_dir):
            shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_01_static_syntax_check_python_json_toml_typescript(self) -> None:
        """Static syntax checking validates valid and invalid files across Python, JSON, TOML, and TS."""
        turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conv_id,
            content="Check syntax",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id="req_turn_syntax",
            digest="s" * 64,
            context={"project_id": self.project_id},
        )
        self.store.start_model_turn(actor=self.actor, turn_id=turn_id)
        self.store.complete_model_turn(actor=self.actor, turn_id=turn_id, reply="Done")

        # 1. Valid files
        cs_valid = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=turn_id,
            request_id="req_cs_valid",
            candidate_proposals=[
                {"path": "calc.py", "proposed_content": "def add(a: int, b: int) -> int:\n    return a + b\n"},
                {"path": "data.json", "proposed_content": '{"status": "ok", "version": 2}\n'},
                {"path": "conf.toml", "proposed_content": 'title = "App V2"\n'},
                {"path": "index.ts", "proposed_content": "export const x: number = 43;\n"},
            ],
        )
        with DisposableCandidateWorkspace(str(self.ws_dir), cs_valid) as ws:
            valid_res = self.verification_engine.verify_syntax(
                workspace=ws,
                files=["calc.py", "data.json", "conf.toml", "index.ts"],
            )
            self.assertEqual(valid_res.status, "passed")
            self.assertEqual(valid_res.detailed_status, "static_passed")
            self.assertEqual(valid_res.failed_count, 0)
            self.assertFalse(valid_res.simulated)

        # 2. Corrupt files
        (self.ws_dir / "bad.py").write_text("def ok(): pass\n", encoding="utf-8")
        (self.ws_dir / "bad.json").write_text('{"ok": true}\n', encoding="utf-8")
        (self.ws_dir / "bad.ts").write_text("const a = 1;\n", encoding="utf-8")

        turn_bad_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conv_id,
            content="Check bad syntax",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id="req_turn_bad",
            digest="x" * 64,
            context={"project_id": self.project_id},
        )
        self.store.start_model_turn(actor=self.actor, turn_id=turn_bad_id)
        self.store.complete_model_turn(actor=self.actor, turn_id=turn_bad_id, reply="Done")

        cs_bad = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=turn_bad_id,
            request_id="req_cs_bad",
            candidate_proposals=[
                {"path": "bad.py", "proposed_content": "def broken(:\n"},
                {"path": "bad.json", "proposed_content": '{"unclosed": "val'},
                {"path": "bad.ts", "proposed_content": "function test() { return (1 + 2; }\n"},
            ],
        )
        with DisposableCandidateWorkspace(str(self.ws_dir), cs_bad) as ws:
            bad_res = self.verification_engine.verify_syntax(
                workspace=ws,
                files=["bad.py", "bad.json", "bad.ts"],
            )
            self.assertEqual(bad_res.status, "failed")
            self.assertEqual(bad_res.detailed_status, "static_failed")
            self.assertEqual(bad_res.failed_count, 3)

    def test_02_mock_tests_honestly_report_simulation_status(self) -> None:
        """Mock test verification truthfully discloses simulated=True and detailed_status='mock_simulated'."""
        turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conv_id,
            content="Run mock test suite",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id="req_turn_mock",
            digest="c" * 64,
            context={"project_id": self.project_id},
        )
        self.store.start_model_turn(actor=self.actor, turn_id=turn_id)
        self.store.complete_model_turn(actor=self.actor, turn_id=turn_id, reply="Done")

        cs = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=turn_id,
            request_id="req_cs_mock",
            candidate_proposals=[
                {"path": "calc.py", "proposed_content": "def add(a: int, b: int) -> int:\n    return a + b\n"}
            ],
        )

        with DisposableCandidateWorkspace(str(self.ws_dir), cs) as candidate_ws:
            result = self.verification_engine.verify_mock_test_run(candidate_ws)
            self.assertTrue(result.simulated)
            self.assertEqual(result.detailed_status, "mock_simulated")
            self.assertIn("simulated", result.summary.lower())
            self.assertIn("no test process executed", result.output.lower())

    def test_03_arbitrary_shell_execution_strictly_blocked(self) -> None:
        """Arbitrary shell execution is blocked with exit code 126 and blocked status."""
        result = self.verification_engine.verify_shell_execution("pytest tests/")
        self.assertEqual(result.status, "blocked")
        self.assertEqual(result.detailed_status, "blocked")
        self.assertEqual(result.exit_code, 126)
        self.assertIn("blocked", (result.error_details or "").lower())

    def test_04_recovery_blocks_when_diverged_from_baseline_and_target(self) -> None:
        """Recovery classification blocks restoration when workspace files diverged unexpectedly."""
        turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conv_id,
            content="Rehearsal with failure injection",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id="req_turn_crash",
            digest="d" * 64,
            context={"project_id": self.project_id},
        )
        self.store.start_model_turn(actor=self.actor, turn_id=turn_id)
        self.store.complete_model_turn(actor=self.actor, turn_id=turn_id, reply="Done")

        cs = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=turn_id,
            request_id="req_cs_crash",
            candidate_proposals=[
                {"path": "calc.py", "proposed_content": "def add(a: int, b: int) -> int:\n    return a + b\n"}
            ],
        )

        # Approve change set
        self.cs_service.record_review_decision(
            actor=self.actor,
            change_set_id=cs.change_set_id,
            verdict="approved",
            snapshot_digest=cs.snapshot_digest,
            reviewer_role="controller",
        )

        # Run rehearsal with simulated failure at index 0
        with self.assertRaises(RuntimeError):
            self.rehearsal_service.rehearse(
                actor=self.actor,
                change_set_id=cs.change_set_id,
                target_workspace=self.ws_dir,
                fail_at_file_index=0,
            )

        # Now simulate divergence: modify calc.py to unknown third content
        (self.ws_dir / "calc.py").write_text("# DIVERGENT CONTENT THIRD PARTY #\n", encoding="utf-8")

        # Inspect and recover
        inspection = self.rehearsal_service.inspect_rehearsal_recovery(
            actor=self.actor,
            change_set_id=cs.change_set_id,
            target_workspace=self.ws_dir,
        )
        self.assertEqual(inspection["classification"], "source_diverged")

        recovery = self.rehearsal_service.recover(
            actor=self.actor,
            change_set_id=cs.change_set_id,
            target_workspace=self.ws_dir,
        )
        self.assertEqual(recovery["recovery_status"], "recovery_blocked")
        self.assertEqual(recovery["classification"], "source_diverged")


if __name__ == "__main__":
    unittest.main()
