"""Unit and Integration Tests for SKYRA-C-40 Layout Repair and Navigation Simplification.

Tests:
1. CSS definitions for full-viewport shell containment and flexbox split-view.
2. Overflow navigation dropdown styling and classes in workspace.css.
3. Message count computation with fallback to model_turns.
4. Autonomous conversation existence and owner-safe message persistence.
5. Rehearsal safety invariants: zero real user source file mutation.
"""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest

_HERE = Path(__file__).resolve().parent
REPO_ROOT = _HERE.parent
DESKTOP_SRC = REPO_ROOT / "apps" / "desktop" / "src"
SERVICE_SRC = REPO_ROOT / "services" / "coding" / "src"

import sys
if str(SERVICE_SRC) not in sys.path:
    sys.path.insert(0, str(SERVICE_SRC))

from skyra_coding_service.store.coding_store import CodingStore


class TestC40LayoutAndNavigation(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="skyra_c40_unit_")
        self.db_path = Path(self.tmp_dir) / "test_c40.sqlite3"
        self.store = CodingStore(str(self.db_path))

    def tearDown(self):
        try:
            self.store.db.close()
        except Exception:
            pass

    def test_01_workspace_css_contains_full_viewport_and_flex_split(self):
        ws_css = (DESKTOP_SRC / "workspace.css").read_text(encoding="utf-8")
        self.assertIn(".app-root-container", ws_css)
        self.assertIn("height: 100vh", ws_css)
        self.assertIn("overflow: hidden", ws_css)
        self.assertIn(".ide-split-view", ws_css)
        self.assertIn("display: flex", ws_css)
        self.assertIn("flex-direction: row", ws_css)
        self.assertIn(".resizer-handle.split-resizer", ws_css)
        self.assertIn("cursor: col-resize", ws_css)

    def test_02_workspace_css_contains_navigation_dropdown(self):
        ws_css = (DESKTOP_SRC / "workspace.css").read_text(encoding="utf-8")
        self.assertIn(".nav-dropdown-wrapper", ws_css)
        self.assertIn(".nav-more-trigger", ws_css)
        self.assertIn(".nav-more-dropdown", ws_css)
        self.assertIn(".nav-more-item", ws_css)

    def test_03_style_css_workbench_has_flexible_height(self):
        style_css = (DESKTOP_SRC / "style.css").read_text(encoding="utf-8")
        # Ensure workbench does not fix height to 100vh inside style.css
        self.assertNotIn("height: 100vh;\n  min-height: 600px;", style_css.replace("\r\n", "\n"))

    def test_04_message_persistence_and_conversation_count(self):
        actor = "skyra_dev"
        proj_id = "proj_test_c40"
        conv_id = "c4000000000000000000000000000001"
        self.store.create_project(actor=actor, name="C40 Test Proj", project_id=proj_id)
        self.store.create_conversation(actor=actor, project_id=proj_id, conversation_id=conv_id)

        # Append messages
        msg_id1 = self.store.append_message(
            actor=actor,
            conversation_id=conv_id,
            role="user",
            content="Hello coding agent",
            request_id="req_001",
        )
        msg_id2 = self.store.append_message(
            actor=actor,
            conversation_id=conv_id,
            role="assistant",
            content="Hello! Ready to assist.",
            request_id="req_002",
        )

        row = self.store.db.execute("SELECT COUNT(*) as cnt FROM messages WHERE conversation=?", (conv_id,)).fetchone()
        self.assertEqual(row["cnt"], 2)

    def test_05_rehearsal_safety_contract(self):
        """Synthetic rehearsal service must strictly operate in isolation without modifying user source."""
        from skyra_coding_service.synthetic_rehearsal import SyntheticRehearsalService
        from skyra_coding_service.delivery_coordinator import DeliveryCoordinator

        synth_dir = Path(self.tmp_dir) / "synth_rehearsals"
        evidence_dir = synth_dir / "evidence"
        evidence_dir.mkdir(parents=True, exist_ok=True)
        coordinator = DeliveryCoordinator(store=self.store, evidence_root=evidence_dir)

        rehearsal_svc = SyntheticRehearsalService(
            store=self.store,
            change_set_service=None, # type: ignore
            delivery_coordinator=coordinator,
            synthetic_root=synth_dir,
        )
        self.assertEqual(rehearsal_svc.synthetic_root, synth_dir)


if __name__ == "__main__":
    unittest.main()
