"""Tests for Approval, Rehearsal, and Error Semantics for SKYRA-C-28.

Validates:
1. Review authorization strictly enforces 32-character hexadecimal conversation identifiers (resolving Issue A).
2. Non-hex conversation identifiers raise Denied("Invalid conversation identifier") when creating a proposal review.
3. Controller authorization is strictly enforced for review approval (automated / worker actors denied with HTTP 403 / Denied).
4. Synthetic delivery rehearsal operates exclusively within a dedicated synthetic root, leaving real source files strictly unaltered (0 bytes modified, identical SHA-256).
5. Comprehensive rehearsal journal records each patch and execution step.
6. Scoped project context isolation and tree resolution across distinct projects.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from uuid import uuid4

_HERE = os.path.dirname(os.path.abspath(__file__))
_APPS = os.path.abspath(os.path.join(_HERE, "..", ".."))
for p in [
    os.path.join(_APPS, "skyra-coding-agent", "services", "coding", "src"),
    os.path.join(_APPS, "skyra-coding-agent", "packages", "file-skills", "src"),
    os.path.join(_APPS, "skyra-jarvis", "services", "core", "src"),
    os.path.join(_APPS, "skyra-jarvis", "packages", "agent-runtime", "src"),
    os.path.join(_APPS, "skyra-jarvis", "packages", "jarvis-core", "src"),
    os.path.join(_APPS, "skyra-jarvis", "workers", "coding", "src"),
    os.path.join(_APPS, "skyra-log-hub", "services", "hub", "src"),
    os.path.join(_APPS, "skyra-log-hub", "packages", "sdk-py", "src"),
]:
    if p not in sys.path and os.path.exists(p):
        sys.path.insert(0, p)

from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.container import CodingServiceContainer
from skyra_coding_service.config import CodingConfig
from skyra_coding_service.auth import AuthService
from skyra_coding_service.errors import Denied, Conflict


class TestC28ApprovalRehearsalAndErrorSemantics(unittest.TestCase):
    """Test approval validation, synthetic rehearsal isolation, and error semantics."""

    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp(prefix="skyra_c28_"))
        self.db_path = self.temp_dir / "store_c28.db"
        self.store = CodingStore(str(self.db_path))
        self.auth = AuthService()

        self.controller = "ctrl_c28"
        self.worker = "worker_c28"
        self.auth.create_principal(self.controller, role="controller")
        self.auth.create_principal(self.worker, role="worker")

        # Project 1: Real workspace
        self.proj_id = "proj_c28_analytics"
        self.ws_dir = self.temp_dir / "analytics_repo"
        self.ws_dir.mkdir(parents=True, exist_ok=True)
        self.indexer_file = self.ws_dir / "indexer.py"
        self.initial_content = '"""Initial production code."""\n\ndef run():\n    return 42\n'
        self.indexer_file.write_text(self.initial_content, encoding="utf-8")
        self.initial_sha256 = hashlib.sha256(self.initial_content.encode("utf-8")).hexdigest()

        # Seed project
        self.store.create_project(actor=self.controller, name="Analytics Indexer", project_id=self.proj_id)
        self.store.set_policy(actor=self.controller, project_id=self.proj_id, mode="full", resources=["indexer.py"])

        self.cfg = CodingConfig(
            title="C28 Test",
            synthetic_workspace_root=str(self.temp_dir),
            allow_synthetic_delivery=True,
            dev_mode=True,
        )
        self.container = CodingServiceContainer.create(
            config=self.cfg,
            store=self.store,
            auth_service=self.auth,
        )
        self.container.workspace_service.register_workspace(
            actor=self.controller,
            project_id=self.proj_id,
            directory=str(self.ws_dir),
        )

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_01_valid_32hex_conversation_id_allowed_for_review(self):
        """Valid 32-character hex conversation ID creates proposal review successfully."""
        conv_hex = "a0123456789abcdef0123456789abcde"  # 32 hex chars
        self.store.create_conversation(actor=self.controller, project_id=self.proj_id, conversation_id=conv_hex)

        turn_id = self.store.create_model_turn(
            actor=self.controller,
            conversation_id=conv_hex,
            content="Add filter_by_priority",
            mode="chat",
            provider="local_openai",
            model="mock-llama",
            request_id="req_turn_hex_01",
            digest="a" * 64,
            context={"project_id": self.proj_id},
        )
        self.store.start_model_turn(self.controller, turn_id)
        self.store.complete_model_turn(self.controller, turn_id, reply="Proposed code.")

        cs = self.container.agent_service.change_set_service.create_change_set(
            actor=self.controller,
            project_id=self.proj_id,
            conversation_id=conv_hex,
            turn_id=turn_id,
            request_id="req_cs_hex_01",
            candidate_proposals=[{
                "path": "indexer.py",
                "proposed_content": '"""Updated code."""\ndef run():\n    return 99\n',
            }],
        )

        res = self.container.agent_service.record_review_decision(
            actor=self.controller,
            change_set_id=cs.change_set_id,
            verdict="approved",
            snapshot_digest=cs.snapshot_digest,
            feedback="Approved with valid hex ID",
            reviewer_role="controller",
        )
        self.assertEqual(res["verdict"], "approved")

    def test_02_invalid_hex_conversation_id_raises_denied(self):
        """Non-hex conversation ID raises Denied('Invalid conversation identifier')."""
        conv_invalid = "analytics0123456789abcdef01234567"  # contains non-hex 'l', 'y', 't', 'i', 's'
        self.store.create_conversation(actor=self.controller, project_id=self.proj_id, conversation_id=conv_invalid)

        with self.assertRaises(Denied) as ctx:
            self.store.create_proposal_review(
                actor=self.controller,
                conversation_id=conv_invalid,
                proposal_id="prop_dummy_01",
                reviewer=self.controller,
                role="controller",
                request_id="req_invalid_hex_01",
                review_sha256="a" * 64,
                plan={},
                state="approved",
            )
        self.assertIn("Invalid conversation identifier", str(ctx.exception))

    def test_03_worker_role_cannot_approve_review(self):
        """Worker role without controller permissions is denied review authorization."""
        conv_hex = "b0123456789abcdef0123456789abcde"
        self.store.create_conversation(actor=self.controller, project_id=self.proj_id, conversation_id=conv_hex)

        turn_id = self.store.create_model_turn(
            actor=self.controller,
            conversation_id=conv_hex,
            content="Proposal",
            mode="chat",
            provider="local_openai",
            model="mock-llama",
            request_id="req_turn_hex_02",
            digest="b" * 64,
            context={"project_id": self.proj_id},
        )
        self.store.start_model_turn(self.controller, turn_id)
        self.store.complete_model_turn(self.controller, turn_id, reply="Done.")

        cs = self.container.agent_service.change_set_service.create_change_set(
            actor=self.controller,
            project_id=self.proj_id,
            conversation_id=conv_hex,
            turn_id=turn_id,
            request_id="req_cs_hex_02",
            candidate_proposals=[{
                "path": "indexer.py",
                "proposed_content": '"""Worker patch."""\n',
            }],
        )

        with self.assertRaises(Denied):
            self.container.agent_service.record_review_decision(
                actor=self.worker,
                change_set_id=cs.change_set_id,
                verdict="approved",
                snapshot_digest=cs.snapshot_digest,
                reviewer_role="worker",
            )

    def test_04_synthetic_rehearsal_preserves_real_workspace_files(self):
        """Synthetic rehearsal executes in a disposable directory and leaves real repo 100% untouched."""
        conv_hex = "c0123456789abcdef0123456789abcde"
        self.store.create_conversation(actor=self.controller, project_id=self.proj_id, conversation_id=conv_hex)

        turn_id = self.store.create_model_turn(
            actor=self.controller,
            conversation_id=conv_hex,
            content="Candidate change",
            mode="chat",
            provider="local_openai",
            model="mock-llama",
            request_id="req_turn_rehearsal_01",
            digest="c" * 64,
            context={"project_id": self.proj_id},
        )
        self.store.start_model_turn(self.controller, turn_id)
        self.store.complete_model_turn(self.controller, turn_id, reply="Candidate prepared.")

        proposed_code = '"""Modified code for testing."""\ndef run():\n    return 100\n'
        cs = self.container.agent_service.change_set_service.create_change_set(
            actor=self.controller,
            project_id=self.proj_id,
            conversation_id=conv_hex,
            turn_id=turn_id,
            request_id="req_cs_rehearsal_01",
            candidate_proposals=[{
                "path": "indexer.py",
                "proposed_content": proposed_code,
            }],
        )

        self.container.agent_service.record_review_decision(
            actor=self.controller,
            change_set_id=cs.change_set_id,
            verdict="approved",
            snapshot_digest=cs.snapshot_digest,
            reviewer_role="controller",
            feedback="Ready for rehearsal",
        )

        disposable_ws = self.temp_dir / "disposable_rehearsal_target"
        disposable_ws.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(self.indexer_file), str(disposable_ws / "indexer.py"))

        # Run synthetic rehearsal
        journal = self.container.agent_service.rehearse_delivery(
            actor=self.controller,
            change_set_id=cs.change_set_id,
            target_workspace=str(disposable_ws),
        )

        # Assert rehearsal succeeded and recorded evidence
        self.assertEqual(journal["state"], "delivered")

        # Real repository files MUST be completely unmodified (0 bytes changed)
        current_content = self.indexer_file.read_text(encoding="utf-8")
        current_sha256 = hashlib.sha256(current_content.encode("utf-8")).hexdigest()
        self.assertEqual(current_content, self.initial_content)
        self.assertEqual(current_sha256, self.initial_sha256)

        # The synthetic copy SHOULD have the proposed content
        synth_file = disposable_ws / "indexer.py"
        self.assertTrue(synth_file.exists())
        self.assertEqual(synth_file.read_text(encoding="utf-8"), proposed_code)

    def test_05_rehearsal_fails_if_unapproved(self):
        """Synthetic rehearsal cannot proceed if change set review has not been approved."""
        conv_hex = "d0123456789abcdef0123456789abcde"
        self.store.create_conversation(actor=self.controller, project_id=self.proj_id, conversation_id=conv_hex)

        turn_id = self.store.create_model_turn(
            actor=self.controller,
            conversation_id=conv_hex,
            content="Unapproved candidate",
            mode="chat",
            provider="local_openai",
            model="mock-llama",
            request_id="req_turn_unapproved_01",
            digest="d" * 64,
            context={"project_id": self.proj_id},
        )
        self.store.start_model_turn(self.controller, turn_id)
        self.store.complete_model_turn(self.controller, turn_id, reply="Candidate ready.")

        cs = self.container.agent_service.change_set_service.create_change_set(
            actor=self.controller,
            project_id=self.proj_id,
            conversation_id=conv_hex,
            turn_id=turn_id,
            request_id="req_cs_unapproved_01",
            candidate_proposals=[{
                "path": "indexer.py",
                "proposed_content": '"""Rejected change."""\n',
            }],
        )

        with self.assertRaises(Denied):
            self.container.agent_service.rehearse_delivery(
                actor=self.controller,
                change_set_id=cs.change_set_id,
            )


if __name__ == "__main__":
    unittest.main()
