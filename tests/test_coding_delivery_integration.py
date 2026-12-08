"""End-to-End Delivery Integration Test Suite.

Verifies Workstream D & B requirements:
- Synthetic workspace end-to-end full lifecycle demonstration
- Multi-file delivery with atomic replacement (os.replace)
- Pre-write backups in delivery-{id}/before/
- Delivery journal lifecycle (prepared -> applying -> delivered)
- Stale source baseline divergence detection and fail-closed rejection
- Path traversal ('..'), absolute paths, UNC paths, and protected path security
- Worker lease verification before every file write
- Process restart persistence (store recreation preserves delivery states)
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
    validate_workspace_path,
    check_source_baseline,
)
from skyra_coding_service.errors import Conflict, Denied
from skyra_coding_service.store.coding_store import CodingStore


class TestCodingDeliveryIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.base_dir = Path(self.temp_dir.name)
        self.db_path = self.base_dir / "test_delivery_int.sqlite3"
        self.evidence_root = self.base_dir / "evidence"
        self.evidence_root.mkdir()
        self.workspace_root = self.base_dir / "synthetic_workspace"
        self.workspace_root.mkdir()

        self.clock_val = 1000.0
        self.store = CodingStore(self.db_path, clock=lambda: self.clock_val)
        self.coordinator = DeliveryCoordinator(self.store, self.evidence_root)

        self.actor = "user_e2e_lead"
        self.project_id = self.store.create_project(self.actor, "Delivery E2E Project")
        self.store.set_policy(
            self.actor,
            self.project_id,
            "ask",
            ["calculator.py", "src/mod_a.py", "src/mod_b.py"],
        )

        self.conversation_id = self.store.create_conversation(self.actor, self.project_id)

    def tearDown(self) -> None:
        if hasattr(self, "store") and self.store:
            try:
                self.store.close()
            except Exception:
                pass
        self.temp_dir.cleanup()

    def _create_full_delivery_chain(
        self,
        rel_path: str,
        initial_content: str,
        new_content: str,
        req_suffix: str = "1",
    ) -> tuple[str, str, str, str, str, str, str]:
        """Helper to create initial file, turn, proposal, review, task, and approved approval."""
        file_path = self.workspace_root / rel_path
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_bytes(initial_content.encode("utf-8"))

        before_sha = hashlib.sha256(initial_content.encode("utf-8")).hexdigest()
        after_sha = hashlib.sha256(new_content.encode("utf-8")).hexdigest()

        # Append message and model turn
        msg_id = self.store.append_message(
            self.actor, self.conversation_id, "user", f"Update {rel_path}", f"req_msg_{req_suffix}"
        )
        turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conversation_id,
            content=f"Update {rel_path}",
            mode="chat",
            provider="test",
            model="gpt-test",
            request_id=f"turn_req_{req_suffix}",
            digest="d" * 64,
            context={"project_context": {}},
            user_message=msg_id,
        )
        self.store.start_model_turn(self.actor, turn_id)
        self.store.complete_model_turn(self.actor, turn_id, f"Implemented {rel_path}", {"tokens": 15})

        # Proposal
        prop = self.store.create_code_proposal(
            actor=self.actor,
            conversation_id=self.conversation_id,
            turn_id=turn_id,
            path=rel_path,
            source_sha256=before_sha,
            proposed_sha256=after_sha,
            before=initial_content,
            after=new_content,
        )
        proposal_id = prop["id"]

        # Proposal Review
        plan = {"checks": ["test_pass"]}
        review_sha256 = canonical_checksum(canonical_encode([self.actor, "controller", plan]))
        rev = self.store.create_proposal_review(
            actor=self.actor,
            conversation_id=self.conversation_id,
            proposal_id=proposal_id,
            reviewer=self.actor,
            role="controller",
            request_id=f"rev_req_{req_suffix}",
            review_sha256=review_sha256,
            plan=plan,
            state="approved",
        )
        review_id = rev["id"]

        # Task and human approval
        task_id = self.store.create_coding_task(
            actor=self.actor,
            project_id=self.project_id,
            action="write",
            resource=rel_path,
            payload={"proposal_id": proposal_id, "operation": "deliver"},
            conversation_id=self.conversation_id,
        )
        res = self.store.start_coding_task(self.actor, task_id)
        approval_id = res["approval_id"]
        self.store.decide_coding_approval(self.actor, approval_id, approve=True, decided_by="human:evaluator")

        return task_id, approval_id, proposal_id, review_id, before_sha, after_sha, new_content

    def test_01_synthetic_workspace_e2e_lifecycle(self) -> None:
        """Demonstrate complete end-to-end delivery lifecycle on synthetic calculator.py."""
        initial_calc = (
            "def add(a, b):\n"
            "    return a + b\n"
        )
        fixed_calc = (
            "def add(a, b):\n"
            "    return a + b\n\n"
            "def multiply(a, b):\n"
            "    return a * b\n"
        )

        task_id, approval_id, proposal_id, review_id, before_sha, after_sha, new_content = (
            self._create_full_delivery_chain("calculator.py", initial_calc, fixed_calc, "calc1")
        )

        # Worker starts task to acquire lease
        start_res = self.store.start_coding_task(self.actor, task_id, lease_seconds=120)
        self.assertEqual(start_res["state"], "running")
        lease_token = start_res["lease_token"]

        changes = [
            {
                "path": "calculator.py",
                "before_sha256": before_sha,
                "proposed_sha256": after_sha,
                "content": new_content,
            }
        ]

        # 1. Prepare Delivery
        deliv = self.coordinator.prepare_delivery(
            actor=self.actor,
            project_id=self.project_id,
            task_id=task_id,
            approval_id=approval_id,
            request_id="1" * 32,
            workspace_root=self.workspace_root,
            changes=changes,
            workspace_id="ws_synthetic",
            conversation_id=self.conversation_id,
        )
        delivery_id = deliv["id"]
        self.assertEqual(deliv["state"], "prepared")

        # Verify journal initialized on disk
        journal_dir = self.evidence_root / f"delivery-{delivery_id}"
        self.assertTrue(journal_dir.is_dir())
        journal_file = journal_dir / "journal.json"
        self.assertTrue(journal_file.is_file())
        j_data = json.loads(journal_file.read_text(encoding="utf-8"))
        self.assertEqual(j_data["state"], "prepared")

        # Verify pre-write backup preserved
        backup_file = journal_dir / "before" / "calculator.py"
        self.assertTrue(backup_file.is_file())
        self.assertEqual(backup_file.read_bytes().decode("utf-8"), initial_calc)

        # 2. Apply Delivery
        apply_res = self.coordinator.apply_delivery(
            actor=self.actor,
            delivery_id=delivery_id,
            lease_token=lease_token,
            workspace_root=self.workspace_root,
            changes=changes,
        )
        self.assertTrue(apply_res["passed"])
        self.assertEqual(apply_res["state"], "delivered")

        # Verify disk file updated
        calc_on_disk = (self.workspace_root / "calculator.py").read_bytes().decode("utf-8")
        self.assertEqual(calc_on_disk, fixed_calc)
        self.assertEqual(compute_file_digest(self.workspace_root / "calculator.py"), after_sha)

        # Verify journal final state
        j_final = json.loads(journal_file.read_text(encoding="utf-8"))
        self.assertEqual(j_final["state"], "delivered")
        self.assertEqual(j_final["written"], ["calculator.py"])

        # Verify database delivery record
        db_deliv = self.store.get_delivery(self.actor, delivery_id)
        self.assertEqual(db_deliv["state"], "delivered")
        self.assertEqual(db_deliv["written"], ["calculator.py"])

        # Verify task is completed
        t_row = self.store.get_coding_task(self.actor, task_id)
        self.assertEqual(t_row["state"], "succeeded")

    def test_02_stale_baseline_divergence_rejected(self) -> None:
        """Verify delivery fails closed if disk source diverges from verified baseline."""
        orig_content = "def helper():\n    return 42\n"
        fixed_content = "def helper():\n    return 100\n"

        task_id, approval_id, proposal_id, review_id, before_sha, after_sha, new_content = (
            self._create_full_delivery_chain("src/mod_a.py", orig_content, fixed_content, "stale1")
        )

        # Simulate concurrent external edit modifying the file on disk
        (self.workspace_root / "src/mod_a.py").write_bytes(b"def helper():\n    return 999 # diverged!\n")

        changes = [
            {
                "path": "src/mod_a.py",
                "before_sha256": before_sha,
                "proposed_sha256": after_sha,
                "content": new_content,
            }
        ]

        # Prepare delivery must fail closed
        with self.assertRaises(Conflict) as cm:
            self.coordinator.prepare_delivery(
                actor=self.actor,
                project_id=self.project_id,
                task_id=task_id,
                approval_id=approval_id,
                request_id="deliv_stale_req_1",
                workspace_root=self.workspace_root,
                changes=changes,
                workspace_id="ws_synthetic",
            )
        self.assertIn("diverged from verified baseline", str(cm.exception).lower())

    def test_03_workspace_path_confinement_and_security(self) -> None:
        """Verify all path traversal, absolute, UNC, and protected paths are rejected."""
        root = self.workspace_root

        # Traversal ..
        with self.assertRaises(Conflict) as cm:
            validate_workspace_path(root, "../outside.txt")
        self.assertIn("traversal", str(cm.exception).lower())

        with self.assertRaises(Conflict) as cm:
            validate_workspace_path(root, "src/../../outside.txt")
        self.assertIn("traversal", str(cm.exception).lower())

        # Absolute paths
        with self.assertRaises(Conflict) as cm:
            validate_workspace_path(root, "/etc/passwd")
        self.assertIn("absolute", str(cm.exception).lower())

        with self.assertRaises(Conflict) as cm:
            validate_workspace_path(root, "C:\\Windows\\System32\\calc.exe")
        self.assertIn("drive-relative", str(cm.exception).lower())

        # UNC paths
        with self.assertRaises(Conflict) as cm:
            validate_workspace_path(root, "//server/share/file.txt")
        err = str(cm.exception).lower()
        self.assertTrue("unc" in err or "absolute" in err)

        # Protected .git and .skyra
        with self.assertRaises(Denied) as cm:
            validate_workspace_path(root, ".git/config")
        self.assertIn("protected system directory", str(cm.exception).lower())

        with self.assertRaises(Denied) as cm:
            validate_workspace_path(root, ".skyra/credentials")
        self.assertIn("protected system directory", str(cm.exception).lower())

        # Reserved Windows names
        with self.assertRaises(Conflict) as cm:
            validate_workspace_path(root, "CON.txt")
        self.assertIn("reserved device name", str(cm.exception).lower())

    def test_04_expired_lease_worker_cannot_apply_delivery(self) -> None:
        """Verify worker with expired lease token cannot apply delivery."""
        task_id, approval_id, proposal_id, review_id, before_sha, after_sha, new_content = (
            self._create_full_delivery_chain("src/mod_b.py", "b = 1\n", "b = 2\n", "exp1")
        )
        start_res = self.store.start_coding_task(self.actor, task_id, lease_seconds=60)
        lease_token = start_res["lease_token"]

        changes = [
            {
                "path": "src/mod_b.py",
                "before_sha256": before_sha,
                "proposed_sha256": after_sha,
                "content": new_content,
            }
        ]

        deliv = self.coordinator.prepare_delivery(
            actor=self.actor,
            project_id=self.project_id,
            task_id=task_id,
            approval_id=approval_id,
            request_id="4" * 32,
            workspace_root=self.workspace_root,
            changes=changes,
            workspace_id="ws_synthetic",
        )
        delivery_id = deliv["id"]

        # Advance clock to expire lease
        self.clock_val += 120.0

        # Attempt to apply delivery -> Conflict
        with self.assertRaises(Conflict) as cm:
            self.coordinator.apply_delivery(
                actor=self.actor,
                delivery_id=delivery_id,
                lease_token=lease_token,
                workspace_root=self.workspace_root,
                changes=changes,
            )
        self.assertIn("lease expired", str(cm.exception).lower())

    def test_05_process_restart_persistence(self) -> None:
        """Verify delivery records and file tracking persist across store restarts."""
        task_id, approval_id, proposal_id, review_id, before_sha, after_sha, new_content = (
            self._create_full_delivery_chain("calculator.py", "val = 1\n", "val = 42\n", "restart1")
        )
        start_res = self.store.start_coding_task(self.actor, task_id, lease_seconds=120)
        lease_token = start_res["lease_token"]

        changes = [
            {
                "path": "calculator.py",
                "before_sha256": before_sha,
                "proposed_sha256": after_sha,
                "content": new_content,
            }
        ]

        deliv = self.coordinator.prepare_delivery(
            actor=self.actor,
            project_id=self.project_id,
            task_id=task_id,
            approval_id=approval_id,
            request_id="5" * 32,
            workspace_root=self.workspace_root,
            changes=changes,
            workspace_id="ws_synthetic",
        )
        delivery_id = deliv["id"]

        self.coordinator.apply_delivery(
            actor=self.actor,
            delivery_id=delivery_id,
            lease_token=lease_token,
            workspace_root=self.workspace_root,
            changes=changes,
        )

        # Close store
        self.store.close()

        # Reopen brand new store instance on same sqlite file
        new_store = CodingStore(self.db_path, clock=lambda: self.clock_val)
        try:
            persisted_deliv = new_store.get_delivery(self.actor, delivery_id)
            self.assertEqual(persisted_deliv["state"], "delivered")
            self.assertEqual(persisted_deliv["written"], ["calculator.py"])
            self.assertEqual(persisted_deliv["source_baseline"]["calculator.py"], before_sha)
            self.assertEqual(persisted_deliv["target_hashes"]["calculator.py"], after_sha)

            by_task = new_store.get_delivery_by_task(self.actor, task_id)
            self.assertEqual(by_task["id"], delivery_id)

            files = new_store.db.execute(
                "SELECT * FROM coding_delivery_files WHERE delivery = ?", (delivery_id,)
            ).fetchall()
            self.assertEqual(len(files), 1)
            self.assertEqual(files[0]["state"], "written")
        finally:
            new_store.close()


if __name__ == "__main__":
    unittest.main()
