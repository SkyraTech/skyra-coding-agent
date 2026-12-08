"""Crash Recovery, Classification, and Non-Destructive Reconciliation Test Suite.

Verifies Workstream E requirements:
- Crash simulation during multi-file delivery (partial write leaves file 1 written, file 2 untouched)
- Journal and store record state 'blocked_or_partial' without auto-rollback or replay
- Recovery inspection classifications:
  * 'tested_version': all files match proposed targets
  * 'baseline_version': all files match pre-delivery baselines
  * 'partially_delivered': subset matches target, remainder matches baseline
  * 'source_diverged': any file has diverged to an unknown hash
  * 'evidence_unavailable': missing or corrupt journal
- Non-destructive delivery reconciliation: records resolution without silent disk mutation
- Consumed approvals remain consumed and cannot be revived or reused
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest

from skyra_coding_service.canonical import canonical_checksum, canonical_encode
from skyra_coding_service.delivery_coordinator import (
    DeliveryCoordinator,
    compute_file_digest,
)
from skyra_coding_service.errors import Conflict
from skyra_coding_service.store.coding_store import CodingStore


class TestCodingDeliveryRecovery(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.base_dir = Path(self.temp_dir.name)
        self.db_path = self.base_dir / "test_recovery.sqlite3"
        self.evidence_root = self.base_dir / "evidence"
        self.evidence_root.mkdir()
        self.workspace_root = self.base_dir / "synthetic_ws"
        self.workspace_root.mkdir()

        self.clock_val = 1000.0
        self.store = CodingStore(self.db_path, clock=lambda: self.clock_val)
        self.coordinator = DeliveryCoordinator(self.store, self.evidence_root)

        self.actor = "user_recovery_lead"
        self.project_id = self.store.create_project(self.actor, "Recovery Project")
        self.store.set_policy(
            self.actor,
            self.project_id,
            "ask",
            ["src/pkg/a.py", "src/pkg/b.py", "src/pkg/c.py"],
        )
        self.conversation_id = self.store.create_conversation(self.actor, self.project_id)

    def tearDown(self) -> None:
        if hasattr(self, "store") and self.store:
            try:
                self.store.close()
            except Exception:
                pass
        self.temp_dir.cleanup()

    def _setup_multi_file_proposal_and_task(
        self,
        files_data: list[tuple[str, str, str]],  # (path, before_content, after_content)
        req_suffix: str = "rec1",
    ) -> tuple[str, str, str, list[dict[str, Any]], str]:
        """Setup initial files on disk, proposals, review, task, and approved approval."""
        changes: list[dict[str, Any]] = []

        # Write initial files to workspace
        for rel_path, before_str, after_str in files_data:
            target = self.workspace_root / rel_path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(before_str.encode("utf-8"))
            before_sha = hashlib.sha256(before_str.encode("utf-8")).hexdigest()
            after_sha = hashlib.sha256(after_str.encode("utf-8")).hexdigest()
            changes.append({
                "path": rel_path,
                "before_sha256": before_sha,
                "proposed_sha256": after_sha,
                "content": after_str,
            })

        msg_id = self.store.append_message(
            self.actor, self.conversation_id, "user", "Multi-file update", f"req_msg_{req_suffix}"
        )
        turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conversation_id,
            content="Multi-file update",
            mode="chat",
            provider="test",
            model="gpt-test",
            request_id=f"turn_req_{req_suffix}",
            digest="d" * 64,
            context={"project_context": {}},
            user_message=msg_id,
        )
        self.store.start_model_turn(self.actor, turn_id)
        self.store.complete_model_turn(self.actor, turn_id, "Multi-file completed", {"tokens": 30})

        # Proposals (use first file as primary proposal link for task)
        primary_prop_id = None
        for idx, (rel_path, before_str, after_str) in enumerate(files_data):
            p = self.store.create_code_proposal(
                actor=self.actor,
                conversation_id=self.conversation_id,
                turn_id=turn_id,
                path=rel_path,
                source_sha256=changes[idx]["before_sha256"],
                proposed_sha256=changes[idx]["proposed_sha256"],
                before=before_str,
                after=after_str,
            )
            if primary_prop_id is None:
                primary_prop_id = p["id"]

        # Proposal Review
        plan = {"checks": ["unit_tests", "lint"]}
        review_sha256 = canonical_checksum(canonical_encode([self.actor, "controller", plan]))
        rev = self.store.create_proposal_review(
            actor=self.actor,
            conversation_id=self.conversation_id,
            proposal_id=primary_prop_id,
            reviewer=self.actor,
            role="controller",
            request_id=f"rev_req_{req_suffix}",
            review_sha256=review_sha256,
            plan=plan,
            state="approved",
        )

        # Task and approval
        task_id = self.store.create_coding_task(
            actor=self.actor,
            project_id=self.project_id,
            action="write",
            resource=files_data[0][0],
            payload={"proposal_id": primary_prop_id, "operation": "deliver"},
            conversation_id=self.conversation_id,
        )
        res = self.store.start_coding_task(self.actor, task_id)
        approval_id = res["approval_id"]
        self.store.decide_coding_approval(self.actor, approval_id, approve=True, decided_by="human:safety_officer")

        # Start task to get lease
        start_res = self.store.start_coding_task(self.actor, task_id, lease_seconds=120)
        lease_token = start_res["lease_token"]

        return task_id, approval_id, primary_prop_id, changes, lease_token

    def test_01_crash_during_multi_file_write_leaves_partial_state(self) -> None:
        """Simulate crash during file 2 of a 2-file delivery; verify non-destructive partial state."""
        files_data = [
            ("src/pkg/a.py", "def a(): return 1\n", "def a(): return 11\n"),
            ("src/pkg/b.py", "def b(): return 2\n", "def b(): return 22\n"),
        ]
        task_id, approval_id, prop_id, changes, lease_token = self._setup_multi_file_proposal_and_task(
            files_data, "crash_sim"
        )

        deliv = self.coordinator.prepare_delivery(
            actor=self.actor,
            project_id=self.project_id,
            task_id=task_id,
            approval_id=approval_id,
            request_id="0" * 32,
            workspace_root=self.workspace_root,
            changes=changes,
            workspace_id="ws_rec",
            conversation_id=self.conversation_id,
        )
        delivery_id = deliv["id"]

        # Apply delivery with simulated crash at file index 1 (during b.py)
        result = self.coordinator.apply_delivery(
            actor=self.actor,
            delivery_id=delivery_id,
            lease_token=lease_token,
            workspace_root=self.workspace_root,
            changes=changes,
            fail_at_file_index=1,
        )

        self.assertFalse(result["passed"])
        self.assertEqual(result["state"], "blocked_or_partial")
        self.assertEqual(result["written"], ["src/pkg/a.py"])

        # Invariant: File A was written and updated, File B was NOT touched
        a_content = (self.workspace_root / "src/pkg/a.py").read_bytes().decode("utf-8")
        b_content = (self.workspace_root / "src/pkg/b.py").read_bytes().decode("utf-8")
        self.assertEqual(a_content, "def a(): return 11\n")
        self.assertEqual(b_content, "def b(): return 2\n")

        # Invariant: Journal records partial progress without auto-rollback
        journal_file = self.evidence_root / f"delivery-{delivery_id}" / "journal.json"
        j_data = json.loads(journal_file.read_text(encoding="utf-8"))
        self.assertEqual(j_data["state"], "blocked_or_partial")
        self.assertEqual(j_data["written"], ["src/pkg/a.py"])
        self.assertIn("Simulated crash", j_data["failure"]["message"])

        # Invariant: Store record matches
        db_deliv = self.store.get_delivery(self.actor, delivery_id)
        self.assertEqual(db_deliv["state"], "blocked_or_partial")
        self.assertEqual(db_deliv["written"], ["src/pkg/a.py"])

    def test_02_recovery_inspection_classifications(self) -> None:
        """Verify inspect_recovery accurately classifies all 5 recovery states."""
        files_data = [
            ("src/pkg/a.py", "val_a = 1\n", "val_a = 10\n"),
            ("src/pkg/b.py", "val_b = 2\n", "val_b = 20\n"),
        ]
        task_id, approval_id, prop_id, changes, lease_token = self._setup_multi_file_proposal_and_task(
            files_data, "inspect_class"
        )

        deliv = self.coordinator.prepare_delivery(
            actor=self.actor,
            project_id=self.project_id,
            task_id=task_id,
            approval_id=approval_id,
            request_id="1" * 32,
            workspace_root=self.workspace_root,
            changes=changes,
            workspace_id="ws_rec",
        )
        delivery_id = deliv["id"]

        # Case A: baseline_version (no files modified yet)
        insp_baseline = self.coordinator.inspect_recovery(self.actor, delivery_id, self.workspace_root)
        self.assertEqual(insp_baseline["classification"], "baseline_version")
        self.assertEqual(insp_baseline["matches_baseline"], 2)
        self.assertEqual(insp_baseline["matches_target"], 0)

        # Case B: partially_delivered (file a updated, file b untouched)
        (self.workspace_root / "src/pkg/a.py").write_bytes(b"val_a = 10\n")
        insp_partial = self.coordinator.inspect_recovery(self.actor, delivery_id, self.workspace_root)
        self.assertEqual(insp_partial["classification"], "partially_delivered")
        self.assertEqual(insp_partial["matches_baseline"], 1)
        self.assertEqual(insp_partial["matches_target"], 1)

        # Case C: tested_version (both files updated to proposed hashes)
        (self.workspace_root / "src/pkg/b.py").write_bytes(b"val_b = 20\n")
        insp_tested = self.coordinator.inspect_recovery(self.actor, delivery_id, self.workspace_root)
        self.assertEqual(insp_tested["classification"], "tested_version")
        self.assertEqual(insp_tested["matches_target"], 2)

        # Case D: source_diverged (file modified to random untracked content)
        (self.workspace_root / "src/pkg/a.py").write_bytes(b"val_a = 9999\n")
        insp_diverged = self.coordinator.inspect_recovery(self.actor, delivery_id, self.workspace_root)
        self.assertEqual(insp_diverged["classification"], "source_diverged")
        self.assertEqual(insp_diverged["diverged"], 1)

        # Case E: evidence_unavailable (journal deleted)
        journal_file = self.evidence_root / f"delivery-{delivery_id}" / "journal.json"
        journal_file.unlink()
        insp_no_evidence = self.coordinator.inspect_recovery(self.actor, delivery_id, self.workspace_root)
        self.assertEqual(insp_no_evidence["classification"], "evidence_unavailable")

    def test_03_non_destructive_reconciliation(self) -> None:
        """Verify delivery reconciliation records outcome without mutating workspace files."""
        files_data = [
            ("src/pkg/c.py", "c = 100\n", "c = 200\n"),
        ]
        task_id, approval_id, prop_id, changes, lease_token = self._setup_multi_file_proposal_and_task(
            files_data, "reconcile_test"
        )

        deliv = self.coordinator.prepare_delivery(
            actor=self.actor,
            project_id=self.project_id,
            task_id=task_id,
            approval_id=approval_id,
            request_id="2" * 32,
            workspace_root=self.workspace_root,
            changes=changes,
            workspace_id="ws_rec",
        )
        delivery_id = deliv["id"]

        # Call non-destructive reconciliation
        rec_res = self.coordinator.reconcile_delivery(
            actor=self.actor,
            delivery_id=delivery_id,
            outcome="cancelled",
            classification="baseline_version",
            evidence=["audit_report_42"],
        )
        self.assertEqual(rec_res["state"], "cancelled")
        self.assertEqual(rec_res["recovery_record"], "baseline_version")

        # Workspace file remained untouched at baseline
        c_bytes = (self.workspace_root / "src/pkg/c.py").read_bytes()
        self.assertEqual(c_bytes, b"c = 100\n")

    def test_04_consumed_approval_never_revived_after_interruption(self) -> None:
        """Verify that an interrupted delivery does not restore or un-consume the human approval."""
        files_data = [
            ("src/pkg/a.py", "x = 1\n", "x = 2\n"),
        ]
        task_id, approval_id, prop_id, changes, lease_token = self._setup_multi_file_proposal_and_task(
            files_data, "appr_revive"
        )

        # Check approval state: was consumed upon task start
        appr = self.store.get_coding_approval(self.actor, approval_id)
        self.assertEqual(appr["state"], "consumed")

        deliv = self.coordinator.prepare_delivery(
            actor=self.actor,
            project_id=self.project_id,
            task_id=task_id,
            approval_id=approval_id,
            request_id="3" * 32,
            workspace_root=self.workspace_root,
            changes=changes,
            workspace_id="ws_rec",
        )
        delivery_id = deliv["id"]

        # Simulate failure
        self.coordinator.apply_delivery(
            actor=self.actor,
            delivery_id=delivery_id,
            lease_token=lease_token,
            workspace_root=self.workspace_root,
            changes=changes,
            fail_at_file_index=0,
        )

        # Confirm approval is STILL consumed and cannot be decided again
        appr_after = self.store.get_coding_approval(self.actor, approval_id)
        self.assertEqual(appr_after["state"], "consumed")

        # Attempting to re-decide consumed approval must fail closed
        with self.assertRaises(Conflict):
            self.store.decide_coding_approval(self.actor, approval_id, approve=True, decided_by="human:auditor")


if __name__ == "__main__":
    unittest.main()
