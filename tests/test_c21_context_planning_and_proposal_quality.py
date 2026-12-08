"""Tests for SKYRA-C-21: Context Planning, Proposal Quality Evaluation, and Cold Restart Session Persistence."""

import asyncio
import hashlib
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

from skyra_coding_service.agent_orchestration import AgentExecutionService, evaluate_proposal_quality
from skyra_coding_service.agent_tools import ToolRegistry
from skyra_coding_service.change_set import ChangeSetService
from skyra_coding_service.model_adapter import DeterministicModelAdapter, ModelResponse
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.workspace_service import WorkspaceService


class TestC21ContextPlanningAndProposalQuality(unittest.TestCase):
    """Verifies context planning budgeting, proposal quality evaluation diagnostics, and cold restart persistence."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="skyra_c21_planning_")
        self.db_path = os.path.join(self.temp_dir, "planning.db")
        self.store = CodingStore(self.db_path)
        self.workspace_svc = WorkspaceService(store=self.store, allowed_root=self.temp_dir)
        self.tool_reg = ToolRegistry(workspace_service=self.workspace_svc)

        self.project_id = "p" * 32
        self.proj_dir = os.path.join(self.temp_dir, "project")
        os.makedirs(self.proj_dir, exist_ok=True)
        self.store.create_project(actor="controller", name="Planning Demo", project_id=self.project_id)
        self.workspace_svc.register_workspace(actor="controller", project_id=self.project_id, directory=self.proj_dir)

        # Create sample files
        self._write_file("service.py", "def compute(x):\n    return x * 2\n")
        self._write_file("util.py", "def helper():\n    return 'help'\n")
        self._write_file("large.py", "\n".join([f"line_{i} = {i}" for i in range(120)]))

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _write_file(self, rel_path: str, content: str):
        full_path = os.path.join(self.proj_dir, rel_path)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, "w", encoding="utf-8") as f:
            f.write(content)

    def test_01_context_budgeting_and_omission_tracking(self):
        """Phase D: Verify retrieve_task_context tracks truncation and omitted files with bounded budgets."""
        # Query with small budget to force truncation and omission
        ctx = self.workspace_svc.retrieve_task_context(
            actor="controller",
            project_id=self.project_id,
            user_request="Inspect service.py and large.py and util.py",
            max_context_bytes=350,
        )

        self.assertIn("inspected_files", ctx)
        self.assertIn("context_budget_report", ctx)
        report = ctx["context_budget_report"]

        self.assertLessEqual(report["total_bytes"], 350)
        self.assertIn("items_included", report)
        self.assertIn("items_truncated", report)
        self.assertIn("items_omitted", report)

        # Check provenance tags on inspected files
        for f in ctx["inspected_files"]:
            self.assertEqual(f["project_id"], self.project_id)
            self.assertIn("path", f)
            self.assertIn("sha256", f)
            self.assertEqual(f["freshness_status"], "fresh")
            self.assertIn("line_range", f)

    def test_02_proposal_quality_evaluation_valid_proposal(self):
        """Phase D: Verify evaluate_proposal_quality passes on well-formed proposal with matching hash."""
        reader, _ = self.workspace_svc._get_reader("controller", self.project_id)
        current_bytes = reader.read_bytes("service.py")
        current_sha = hashlib.sha256(current_bytes).hexdigest()

        valid_prop = {
            "path": "service.py",
            "summary": "Optimize compute function",
            "proposed_content": "def compute(x):\n    return x << 1\n",
            "before_sha256": current_sha,
            "diff": "--- a/service.py\n+++ b/service.py\n@@ -1,2 +1,2 @@\n-def compute(x):\n-    return x * 2\n+def compute(x):\n+    return x << 1\n",
        }

        eval_res = evaluate_proposal_quality(valid_prop, self.workspace_svc, self.project_id, "controller")
        self.assertTrue(eval_res["is_valid"])
        self.assertTrue(eval_res["checks"]["target_relevance"])
        self.assertTrue(eval_res["checks"]["baseline_hash_validity"])
        self.assertTrue(eval_res["checks"]["diff_coherence"])
        self.assertEqual(len(eval_res["issues"]), 0)

    def test_03_proposal_quality_evaluation_invalid_path_and_hash(self):
        """Phase D: Verify evaluate_proposal_quality catches path traversal, invalid hash, and bad diff."""
        # 1. Path traversal attempt
        bad_path_prop = {
            "path": "../etc/passwd",
            "summary": "Bad path attempt",
            "proposed_content": "bad",
        }
        res1 = evaluate_proposal_quality(bad_path_prop, self.workspace_svc, self.project_id, "controller")
        self.assertFalse(res1["is_valid"])
        self.assertFalse(res1["checks"]["target_relevance"])

        # 2. Stale baseline hash
        stale_hash_prop = {
            "path": "service.py",
            "summary": "Stale update",
            "proposed_content": "modified",
            "before_sha256": "0" * 64,
        }
        res2 = evaluate_proposal_quality(stale_hash_prop, self.workspace_svc, self.project_id, "controller")
        self.assertFalse(res2["is_valid"])
        self.assertFalse(res2["checks"]["baseline_hash_validity"])
        self.assertTrue(any("Baseline hash mismatch" in issue for issue in res2["issues"]))

        # 3. Malformed diff headers
        bad_diff_prop = {
            "path": "service.py",
            "summary": "Bad diff markers",
            "proposed_content": "modified",
            "before_sha256": res2["current_sha256"],
            "diff": "just plain text without unified diff headers",
        }
        res3 = evaluate_proposal_quality(bad_diff_prop, self.workspace_svc, self.project_id, "controller")
        self.assertFalse(res3["is_valid"])
        self.assertFalse(res3["checks"]["diff_coherence"])

    def test_04_cold_restart_session_and_change_set_persistence(self):
        """Phase D: Verify multi-turn development session with proposals survives cold SQLite restart."""
        conv_id = self.store.create_conversation(actor="controller", project_id=self.project_id)
        cs_service = ChangeSetService(store=self.store, workspace_service=self.workspace_svc)

        turn_id = self.store.create_model_turn(
            actor="controller",
            conversation_id=conv_id,
            content="Generate proposal",
            mode="chat",
            provider="deterministic",
            model="deterministic-local-v1",
            request_id="req_cold_01",
            digest="a" * 64,
            context={"project_id": self.project_id},
        )

        # Create proposal and change set
        cs = cs_service.create_change_set(
            actor="controller",
            project_id=self.project_id,
            conversation_id=conv_id,
            turn_id=turn_id,
            request_id="req_cold_01",
            candidate_proposals=[{
                "path": "service.py",
                "summary": "Add input validation",
                "proposed_content": "def compute(x):\n    if x < 0:\n        raise ValueError()\n    return x * 2\n",
            }],
            summary="Input validation change set",
        )
        cs_id = cs.change_set_id

        self.store.start_model_turn(actor="controller", turn_id=turn_id)
        self.store.complete_model_turn(
            actor="controller",
            turn_id=turn_id,
            reply="Done generating proposals",
            response_payload={"status": "completed"},
        )

        # Record an authorized human review decision
        cs_service.record_review_decision(
            actor="controller",
            change_set_id=cs_id,
            verdict="approved",
            snapshot_digest=cs.snapshot_digest,
            feedback="LGTM",
            reviewer_role="controller",
        )

        # COLD RESTART: Close store, re-open from sqlite file
        self.store.close()

        restarted_store = CodingStore(self.db_path)
        try:
            # Verify conversation survives
            conv_restarted = restarted_store.get_conversation(actor="controller", conversation_id=conv_id)
            self.assertIsNotNone(conv_restarted)

            # Verify change set survives
            restarted_cs_svc = ChangeSetService(store=restarted_store, workspace_service=self.workspace_svc)
            cs_recovered = restarted_cs_svc.get_change_set(actor="controller", change_set_id=cs_id)
            self.assertIsNotNone(cs_recovered)
            self.assertEqual(cs_recovered.change_set_id, cs_id)
            self.assertEqual(len(cs_recovered.files), 1)
            self.assertEqual(cs_recovered.files[0].path, "service.py")

            # Verify review survives
            reviews = restarted_cs_svc.get_conversation_reviews(actor="controller", conversation_id=conv_id)
            self.assertEqual(len(reviews), 1)
            self.assertEqual(reviews[0]["verdict"], "approved")
            self.assertEqual(reviews[0]["feedback"], "LGTM")
        finally:
            restarted_store.close()
            # Re-open for tearDown
            self.store = CodingStore(self.db_path)


if __name__ == "__main__":
    unittest.main()
