"""Tests for practical coding workflows on fresh Project E fixture (Payment Gateway & Webhooks) for C-20."""

import asyncio
import os
import shutil
import sys
import tempfile
import unittest

_APPS = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
for p in [
    os.path.join(_APPS, "skyra-coding-agent", "services", "coding", "src"),
    os.path.join(_APPS, "skyra-coding-agent", "packages", "file-skills", "src"),
]:
    if p not in sys.path and os.path.exists(p):
        sys.path.insert(0, p)

from skyra_coding_service.agent_orchestration import AgentBudgets, AgentExecutionService
from skyra_coding_service.agent_tools import ToolRegistry
from skyra_coding_service.change_set import ChangeSetService
from skyra_coding_service.delivery_coordinator import DeliveryCoordinator
from skyra_coding_service.errors import Conflict, Denied
from skyra_coding_service.model_adapter import DeterministicModelAdapter
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.synthetic_rehearsal import SyntheticRehearsalService
from skyra_coding_service.verification_sandbox import VerificationEngine
from skyra_coding_service.workspace_service import WorkspaceService


class TestC20PracticalCodingAndFreshFixture(unittest.TestCase):
    """Verifies end-to-end coding workflow on Project E: Payment Gateway & Webhook Service."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp(prefix="skyra_c20_payment_")
        self.db_path = os.path.join(self.temp_dir, "coding_test.db")
        self.store = CodingStore(self.db_path)

        self.projects_dir = os.path.join(self.temp_dir, "projects")
        os.makedirs(self.projects_dir, exist_ok=True)
        self.workspace_svc = WorkspaceService(
            store=self.store,
            allowed_root=self.projects_dir,
        )

        self.project_id = "e" * 32
        self.proj_root = os.path.join(self.projects_dir, self.project_id)
        os.makedirs(self.proj_root, exist_ok=True)

        self.store.create_project(
            actor="controller",
            name="Payment Gateway Service",
            project_id=self.project_id,
        )
        self.workspace_svc.register_workspace(
            actor="controller",
            project_id=self.project_id,
            directory=self.proj_root,
        )

        # Create initial Project E files
        svc_dir = os.path.join(self.proj_root, "services")
        os.makedirs(svc_dir, exist_ok=True)
        self.initial_svc_path = os.path.join(svc_dir, "payment_gateway.py")
        with open(self.initial_svc_path, "w", encoding="utf-8") as f:
            f.write('"""Initial payment gateway stub."""\n\ndef process_payment(amount: float, currency: str) -> dict:\n    return {"status": "unprocessed"}\n')

        tests_dir = os.path.join(self.proj_root, "tests")
        os.makedirs(tests_dir, exist_ok=True)
        self.initial_test_path = os.path.join(tests_dir, "test_payment_gateway.py")
        with open(self.initial_test_path, "w", encoding="utf-8") as f:
            f.write('"""Initial payment gateway tests."""\nfrom services.payment_gateway import process_payment\n\ndef test_stub():\n    assert process_payment(10.0, "USD")["status"] == "unprocessed"\n')

        # Setup services
        self.tool_registry = ToolRegistry(workspace_service=self.workspace_svc)
        self.model_adapter = DeterministicModelAdapter()
        self.agent_svc = AgentExecutionService(
            store=self.store,
            workspace_service=self.workspace_svc,
            tool_registry=self.tool_registry,
            model_adapter=self.model_adapter,
        )
        self.change_set_svc = self.agent_svc.change_set_service
        self.verification_engine = self.agent_svc.verification_engine
        self.evidence_dir = os.path.join(self.temp_dir, "evidence")
        self.delivery_coordinator = DeliveryCoordinator(store=self.store, evidence_root=self.evidence_dir)
        self.rehearsal_engine = SyntheticRehearsalService(
            store=self.store,
            change_set_service=self.change_set_svc,
            delivery_coordinator=self.delivery_coordinator,
            synthetic_root=self.projects_dir,
        )

    def tearDown(self) -> None:
        self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_01_full_lifecycle_project_e_flow(self) -> None:
        """Verify full lifecycle: tool exploration -> multi-file proposals -> verification -> revision -> approval -> rehearsal."""
        # 1. Create conversation
        conv_id = self.store.create_conversation(
            actor="controller",
            project_id=self.project_id,
        )

        # 2. Agent Execution Turn 1: request multi-file change set for payment gateway
        run1 = asyncio.run(self.agent_svc.execute_run(
            actor="controller",
            project_id=self.project_id,
            conversation_id=conv_id,
            user_message="Please create a multi-file proposal change set for payment gateway and webhook test suite",
        ))

        self.assertIsNotNone(run1.turn_id)
        # Should have generated candidate proposals
        self.assertGreaterEqual(len(run1.candidate_proposals), 2)
        paths = [p["path"] for p in run1.candidate_proposals]
        self.assertIn("services/payment_gateway.py", paths)
        self.assertIn("tests/test_payment_gateway.py", paths)

        # 3. Create Change Set v1
        cs1 = self.change_set_svc.create_change_set(
            actor="controller",
            project_id=self.project_id,
            conversation_id=conv_id,
            turn_id=run1.turn_id,
            request_id="req_cs1",
            candidate_proposals=run1.candidate_proposals,
            summary="Initial Payment Gateway and Webhook Implementation",
        )
        self.assertEqual(cs1.status, "proposed")
        self.assertEqual(len(cs1.files), 2)

        # 4. Run Verification Sandbox on CS1
        verif1 = asyncio.run(self.agent_svc.verify_change_set(
            actor="controller",
            change_set_id=cs1.change_set_id,
        ))
        self.assertEqual(verif1["status"], "verified")

        cs1_fresh = self.change_set_svc.get_change_set(actor="controller", change_set_id=cs1.change_set_id)
        self.assertEqual(cs1_fresh.status, "verified")

        # 5. Human Reviewer requests revision
        rev_decision = self.change_set_svc.record_review_decision(
            actor="controller",
            reviewer_role="controller",
            change_set_id=cs1.change_set_id,
            verdict="revision_requested",
            snapshot_digest=cs1.snapshot_digest,
            feedback="Please add fee calculation and fee rate parameter to process_payment and test it",
        )
        self.assertEqual(rev_decision["verdict"], "revision_requested")

        cs1_rev = self.change_set_svc.get_change_set(actor="controller", change_set_id=cs1.change_set_id)
        self.assertEqual(cs1_rev.status, "revision_requested")

        # 6. Model iteration turn: model receives feedback and generates revised candidate proposals
        run2 = asyncio.run(self.agent_svc.execute_run(
            actor="controller",
            project_id=self.project_id,
            conversation_id=conv_id,
            user_message="Updated multi-file proposal for payment gateway incorporating fee calculation feedback",
        ))

        self.assertGreaterEqual(len(run2.candidate_proposals), 2)
        # Check that revision content has fee calculation
        svc_prop = next(p for p in run2.candidate_proposals if p["path"] == "services/payment_gateway.py")
        self.assertIn("fee_rate", svc_prop["proposed_content"])

        # 7. Create Change Set v2 (superseding v1)
        cs2 = self.change_set_svc.create_change_set(
            actor="controller",
            project_id=self.project_id,
            conversation_id=conv_id,
            turn_id=run2.turn_id,
            request_id="req_cs2",
            candidate_proposals=run2.candidate_proposals,
            summary="Revised Payment Gateway with Fee Calculation",
        )
        self.assertEqual(cs2.status, "proposed")
        self.assertEqual(cs2.supersedes_change_set_id, cs1.change_set_id)

        # 8. Verify CS2
        verif2 = asyncio.run(self.agent_svc.verify_change_set(
            actor="controller",
            change_set_id=cs2.change_set_id,
        ))
        self.assertEqual(verif2["status"], "verified")

        # 9. Verify automated actors cannot approve
        with self.assertRaises(Denied):
            self.change_set_svc.record_review_decision(
                actor="worker:bot",
                reviewer_role="controller",
                change_set_id=cs2.change_set_id,
                verdict="approved",
                snapshot_digest=cs2.snapshot_digest,
                feedback="Automated bot attempt",
            )

        # 10. Human reviewer approves CS2
        appr_decision = self.change_set_svc.record_review_decision(
            actor="controller",
            reviewer_role="controller",
            change_set_id=cs2.change_set_id,
            verdict="approved",
            snapshot_digest=cs2.snapshot_digest,
            feedback="Fee calculation implementation is solid and tests pass",
        )
        self.assertEqual(appr_decision["verdict"], "approved")

        cs2_appr = self.change_set_svc.get_change_set(change_set_id=cs2.change_set_id, actor="controller")
        self.assertEqual(cs2_appr.status, "approved")

        # 11. Synthetic Rehearsal into dedicated synthetic rehearsal workspace
        synth_target = os.path.join(self.projects_dir, "synth_dest")
        os.makedirs(os.path.join(synth_target, "services"), exist_ok=True)
        os.makedirs(os.path.join(synth_target, "tests"), exist_ok=True)
        # copy baseline files to match change set baseline hashes
        shutil.copy(self.initial_svc_path, os.path.join(synth_target, "services", "payment_gateway.py"))
        shutil.copy(self.initial_test_path, os.path.join(synth_target, "tests", "test_payment_gateway.py"))

        rehearsal = self.rehearsal_engine.rehearse(
            actor="controller",
            change_set_id=cs2.change_set_id,
            target_workspace=synth_target,
        )
        self.assertEqual(rehearsal["state"], "delivered")
        self.assertEqual(len(rehearsal["written_files"]), 2)

        # 12. Verify real user project files on disk remain UNMODIFIED (Zero real-file writes boundary)
        with open(self.initial_svc_path, "r", encoding="utf-8") as f:
            content = f.read()
        self.assertIn('"unprocessed"', content)

    def test_02_rejection_workflow_and_terminal_state(self) -> None:
        """Verify rejecting a change set moves it to rejected state and blocks delivery rehearsal."""
        conv_id = self.store.create_conversation(actor="controller", project_id=self.project_id)
        run = asyncio.run(self.agent_svc.execute_run(
            actor="controller",
            project_id=self.project_id,
            conversation_id=conv_id,
            user_message="Create multi-file proposal change set for payment gateway and webhook test suite",
        ))
        cs = self.change_set_svc.create_change_set(
            actor="controller",
            project_id=self.project_id,
            conversation_id=conv_id,
            turn_id=run.turn_id,
            request_id="req_reject_test",
            candidate_proposals=run.candidate_proposals,
            summary="Payment Gateway Proposal for Rejection Test",
        )

        rej = self.change_set_svc.record_review_decision(
            actor="controller",
            reviewer_role="controller",
            change_set_id=cs.change_set_id,
            verdict="rejected",
            snapshot_digest=cs.snapshot_digest,
            feedback="Approach does not align with security model.",
        )
        self.assertEqual(rej["verdict"], "rejected")

        # Delivery rehearsal must be rejected
        synth_dest = os.path.join(self.projects_dir, "synth_dest_rej")
        os.makedirs(synth_dest, exist_ok=True)
        with self.assertRaises(Denied):
            self.rehearsal_engine.rehearse(
                actor="controller",
                change_set_id=cs.change_set_id,
                target_workspace=synth_dest,
            )

    def test_03_superseded_change_set_rehearsal_strictly_blocked(self) -> None:
        """Verify rehearsal of an earlier change set that has been superseded is fail-closed blocked."""
        conv_id = self.store.create_conversation(actor="controller", project_id=self.project_id)
        run1 = asyncio.run(self.agent_svc.execute_run(
            actor="controller",
            project_id=self.project_id,
            conversation_id=conv_id,
            user_message="Initial multi-file proposal change set for payment gateway and webhook test suite",
        ))
        cs1 = self.change_set_svc.create_change_set(
            actor="controller",
            project_id=self.project_id,
            conversation_id=conv_id,
            turn_id=run1.turn_id,
            request_id="req_sup_1",
            candidate_proposals=run1.candidate_proposals,
            summary="CS1",
        )
        self.change_set_svc.record_review_decision(
            actor="controller",
            reviewer_role="controller",
            change_set_id=cs1.change_set_id,
            verdict="revision_requested",
            snapshot_digest=cs1.snapshot_digest,
            feedback="Revise please",
        )
        run2 = asyncio.run(self.agent_svc.execute_run(
            actor="controller",
            project_id=self.project_id,
            conversation_id=conv_id,
            user_message="Revised multi-file proposal change set for payment gateway with fee calculation",
        ))
        cs2 = self.change_set_svc.create_change_set(
            actor="controller",
            project_id=self.project_id,
            conversation_id=conv_id,
            turn_id=run2.turn_id,
            request_id="req_sup_2",
            candidate_proposals=run2.candidate_proposals,
            summary="CS2",
        )
        self.assertEqual(cs2.supersedes_change_set_id, cs1.change_set_id)

        # cs1 is superseded by cs2
        synth_dest = os.path.join(self.projects_dir, "synth_dest_sup")
        os.makedirs(synth_dest, exist_ok=True)
        with self.assertRaises(Denied):
            self.rehearsal_engine.rehearse(
                actor="controller",
                change_set_id=cs1.change_set_id,
                target_workspace=synth_dest,
            )


if __name__ == "__main__":
    unittest.main()
