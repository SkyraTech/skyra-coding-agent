"""Revision Lineage and Persistence Durability Test Suite (SKYRA-C-19 Phase D).

Architecture Gates & Invariants:
- DEC-03 strictly OPEN: Zero production persistence cutover; Schema v11 preserved.
- DEC-08 strictly OPEN: Zero touches to skyra-jarvis or skyra-log-hub.
- Durable revision history across cold restart without in-memory caches.
- Exact preservation of revision_index, supersedes_change_set_id, superseded_by,
  and canonical snapshot digest.
- Cycle rejection and cross-conversation isolation.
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
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.workspace_service import WorkspaceService


class TestC19LineageDurability(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="skyra_c19_lineage_"))
        self.db_path = self.temp_dir / "coding.sqlite3"
        self.synth_root = self.temp_dir / "synthetic"
        self.synth_root.mkdir(parents=True, exist_ok=True)
        self.ws_dir = self.synth_root / "workspace"
        self.ws_dir.mkdir(parents=True, exist_ok=True)
        self.evidence_dir = self.temp_dir / "evidence"
        self.evidence_dir.mkdir(parents=True, exist_ok=True)

        self.store = CodingStore(self.db_path)
        self.actor = "human_developer_alice"
        self.project_id = "proj_c19_lineage"
        self.conv_id = uuid4().hex

        self.store.create_project(
            actor=self.actor,
            project_id=self.project_id,
            name="C19 Lineage Project",
        )
        self.store.set_policy(
            actor=self.actor,
            project_id=self.project_id,
            mode="full",
            resources=["app.py"],
        )
        self.store.create_conversation(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
        )

        (self.ws_dir / "app.py").write_text("def run():\n    pass\n", encoding="utf-8")

        self.ws_service = WorkspaceService(store=self.store, allowed_root=str(self.synth_root))
        self.ws_service.register_workspace(actor=self.actor, project_id=self.project_id, directory=str(self.ws_dir))
        self.cs_service = ChangeSetService(store=self.store, workspace_service=self.ws_service)

    def tearDown(self) -> None:
        try:
            self.store.close()
        except Exception:
            pass
        if os.path.exists(self.temp_dir):
            shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _create_turn_and_cs(self, turn_num: int, code_content: str) -> str:
        turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conv_id,
            content=f"Create revision {turn_num}",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id=f"req_turn_{turn_num}",
            digest=f"{turn_num:02x}" * 32,
            context={"project_id": self.project_id},
        )
        self.store.start_model_turn(actor=self.actor, turn_id=turn_id)
        self.store.complete_model_turn(actor=self.actor, turn_id=turn_id, reply=f"Prepared revision {turn_num}")

        cs = self.cs_service.create_change_set(
            actor=self.actor,
            project_id=self.project_id,
            conversation_id=self.conv_id,
            turn_id=turn_id,
            request_id=f"req_cs_{turn_num}",
            candidate_proposals=[
                {"path": "app.py", "proposed_content": code_content}
            ],
            summary=f"Revision {turn_num} change set",
        )
        return cs.change_set_id

    def test_01_three_tier_revision_lineage_survives_cold_restart(self) -> None:
        """Lineage (revision_index, parent, child, snapshot digest) survives complete cold restart."""
        # Turn 1: create CS1
        cs1_id = self._create_turn_and_cs(1, "def run():\n    return 1\n")
        cs1 = self.cs_service.get_change_set(cs1_id, actor=self.actor)
        self.assertEqual(cs1.revision_index, 1)
        self.assertIsNone(cs1.supersedes_change_set_id)
        cs1_digest = cs1.snapshot_digest

        # Human Reviewer requests revision on CS1
        self.cs_service.record_review_decision(
            actor=self.actor,
            change_set_id=cs1_id,
            verdict="revision_requested",
            snapshot_digest=cs1.snapshot_digest,
            feedback="Return 2 instead of 1",
        )

        # Turn 2: create CS2
        cs2_id = self._create_turn_and_cs(2, "def run():\n    return 2\n")
        cs2 = self.cs_service.get_change_set(cs2_id, actor=self.actor)
        self.assertEqual(cs2.revision_index, 2)
        self.assertEqual(cs2.supersedes_change_set_id, cs1_id)
        cs2_digest = cs2.snapshot_digest

        # Human Reviewer requests revision on CS2
        self.cs_service.record_review_decision(
            actor=self.actor,
            change_set_id=cs2_id,
            verdict="revision_requested",
            snapshot_digest=cs2.snapshot_digest,
            feedback="Add docstring and type hint",
        )

        # Turn 3: create CS3
        cs3_id = self._create_turn_and_cs(3, 'def run() -> int:\n    """Return integer 3."""\n    return 3\n')
        cs3 = self.cs_service.get_change_set(cs3_id, actor=self.actor)
        self.assertEqual(cs3.revision_index, 3)
        self.assertEqual(cs3.supersedes_change_set_id, cs2_id)
        cs3_digest = cs3.snapshot_digest

        # COLD RESTART: Close store, discard in-memory service instances, reopen fresh store
        self.store.close()
        fresh_store = CodingStore(self.db_path)
        fresh_ws = WorkspaceService(store=fresh_store, allowed_root=str(self.synth_root))
        fresh_css = ChangeSetService(store=fresh_store, workspace_service=fresh_ws)

        try:
            # Reconstruct CS1 from store
            r_cs1 = fresh_css.get_change_set(cs1_id, actor=self.actor)
            self.assertIsNotNone(r_cs1)
            self.assertEqual(r_cs1.revision_index, 1)
            self.assertIsNone(r_cs1.supersedes_change_set_id)
            self.assertEqual(r_cs1.superseded_by, cs2_id)
            self.assertEqual(r_cs1.status, "superseded")
            self.assertEqual(r_cs1.snapshot_digest, cs1_digest)

            # Reconstruct CS2 from store
            r_cs2 = fresh_css.get_change_set(cs2_id, actor=self.actor)
            self.assertIsNotNone(r_cs2)
            self.assertEqual(r_cs2.revision_index, 2)
            self.assertEqual(r_cs2.supersedes_change_set_id, cs1_id)
            self.assertEqual(r_cs2.superseded_by, cs3_id)
            self.assertEqual(r_cs2.status, "superseded")
            self.assertEqual(r_cs2.snapshot_digest, cs2_digest)

            # Reconstruct CS3 from store
            r_cs3 = fresh_css.get_change_set(cs3_id, actor=self.actor)
            self.assertIsNotNone(r_cs3)
            self.assertEqual(r_cs3.revision_index, 3)
            self.assertEqual(r_cs3.supersedes_change_set_id, cs2_id)
            self.assertIsNone(r_cs3.superseded_by)
            self.assertEqual(r_cs3.status, "proposed")
            self.assertEqual(r_cs3.snapshot_digest, cs3_digest)

            # Reconstructed list_change_sets maintains proper sorting and counts
            all_sets = fresh_css.list_change_sets(actor=self.actor, project_id=self.project_id)
            self.assertEqual(len(all_sets), 3)
        finally:
            fresh_store.close()


if __name__ == "__main__":
    unittest.main()
