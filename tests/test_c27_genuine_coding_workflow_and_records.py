"""Tests for Genuine Coding Agent Workflow and Authoritative Records for SKYRA-C-27.

Validates Workstream B, C, D:
1. Tool execution & observation trace against analytics_indexer (not visual calculator).
2. Candidate proposal persisted in SQLite store and retrievable via change_set_service.
3. Authoritative human review approval recorded and retrievable via review history.
4. Synthetic delivery rehearsal executed in dedicated synthetic workspace, leaving real repository strictly untouched (0 bytes modified).
5. Cross-project isolation between proj_analytics and proj_visual.
"""
from __future__ import annotations

import asyncio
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
from skyra_coding_service.agent_tools import ToolRegistry
from skyra_coding_service.errors import Denied as CodingDenied, Conflict as CodingConflict


class TestC27GenuineCodingWorkflowAndRecords(unittest.TestCase):
    """Test genuine coding agent execution, candidate proposal, review, and rehearsal."""

    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp(prefix="skyra_c27_rec_"))
        self.db_path = self.temp_dir / "store_c27.db"
        self.store = CodingStore(str(self.db_path))
        self.auth = AuthService()

        self.owner = "controller_c27"
        self.auth.create_principal(self.owner, role="controller")
        self.auth.create_principal("worker_c27", role="worker")

        # Project 1: analytics_indexer
        self.proj_analytics = "proj_analytics"
        self.ws_analytics = self.temp_dir / "analytics_indexer"
        self.ws_analytics.mkdir(parents=True, exist_ok=True)
        indexer_dir = self.ws_analytics / "indexer"
        indexer_dir.mkdir(parents=True, exist_ok=True)
        tests_dir = self.ws_analytics / "tests"
        tests_dir.mkdir(parents=True, exist_ok=True)

        self.orig_indexer_content = (
            '"""Analytics Event Indexer Service."""\n'
            'class EventIndexer:\n'
            '    def __init__(self):\n'
            '        self.events = []\n\n'
            '    def add_event(self, event_id: str, payload: dict):\n'
            '        self.events.append({"id": event_id, "data": payload})\n'
        )
        with open(str(indexer_dir / "indexer.py"), "w", encoding="utf-8") as f:
            f.write(self.orig_indexer_content)

        with open(str(indexer_dir / "storage.py"), "w", encoding="utf-8") as f:
            f.write('"""Storage Backend."""\nclass Storage:\n    pass\n')

        with open(str(tests_dir / "test_indexer.py"), "w", encoding="utf-8") as f:
            f.write('def test_index():\n    assert True\n')

        # Project 2: visual project (calculator)
        self.proj_visual = "proj_visual_01"
        self.ws_visual = self.temp_dir / "visual_project"
        self.ws_visual.mkdir(parents=True, exist_ok=True)
        with open(str(self.ws_visual / "calculator.py"), "w", encoding="utf-8") as f:
            f.write('"""Visual Calculator."""\ndef add(a, b): return a + b\n')

        self.config = CodingConfig(
            title="C27 Test",
            synthetic_workspace_root=str(self.temp_dir),
            allow_synthetic_delivery=True,
            dev_mode=True,
        )
        self.container = CodingServiceContainer.create(
            config=self.config,
            store=self.store,
            auth_service=self.auth,
        )

        # Register projects and workspaces
        self.store.create_project(self.owner, "Analytics Indexer", self.proj_analytics)
        self.container.workspace_service.register_workspace(self.owner, self.proj_analytics, str(self.ws_analytics))
        self.store.set_policy(self.owner, self.proj_analytics, mode="full", resources=["indexer/indexer.py", "indexer/storage.py", "tests/test_indexer.py"])

        self.store.create_project(self.owner, "Visual Project", self.proj_visual)
        self.container.workspace_service.register_workspace(self.owner, self.proj_visual, str(self.ws_visual))
        self.store.set_policy(self.owner, self.proj_visual, mode="full", resources=["calculator.py"])

    def tearDown(self):
        self.store.close()
        shutil.rmtree(str(self.temp_dir), ignore_errors=True)

    def test_01_tool_execution_observation_trace(self):
        """Tool execution against analytics_indexer dispatches tools and captures real observations."""
        registry = ToolRegistry(workspace_service=self.container.workspace_service)
        # List files
        list_obs = asyncio.run(registry.execute("workspace_list_files", {}, actor=self.owner, project_id=self.proj_analytics))
        self.assertEqual(list_obs.tool_name, "workspace_list_files")
        self.assertIn("indexer/indexer.py", list_obs.content)
        self.assertIn("indexer/storage.py", list_obs.content)

        # Read file
        read_obs = asyncio.run(registry.execute("workspace_read_file", {"path": "indexer/indexer.py"}, actor=self.owner, project_id=self.proj_analytics))
        self.assertEqual(read_obs.tool_name, "workspace_read_file")
        self.assertIn("class EventIndexer", read_obs.content)
        self.assertIsNotNone(read_obs.source_sha256)

    def test_02_candidate_proposal_persisted_in_store(self):
        """Candidate proposal for analytics_indexer is durably persisted in SQLite coding_proposals."""
        conv_id = uuid4().hex
        self.store.create_conversation(self.owner, self.proj_analytics, conv_id)
        turn_id = self.store.create_model_turn(
            actor=self.owner,
            conversation_id=conv_id,
            content="Implement filter_by_priority for EventIndexer",
            mode="chat",
            provider="deterministic",
            model="deterministic-local-v1",
            request_id="req_turn_01",
            digest="d" * 64,
            context={"project_id": self.proj_analytics},
        )
        self.store.start_model_turn(self.owner, turn_id)
        self.store.complete_model_turn(self.owner, turn_id, reply="Proposed implementation")

        cs = self.container.agent_service.change_set_service.create_change_set(
            actor=self.owner,
            project_id=self.proj_analytics,
            conversation_id=conv_id,
            turn_id=turn_id,
            request_id="req_cs_01",
            candidate_proposals=[{
                "path": "indexer/indexer.py",
                "proposed_content": (
                    '"""Analytics Event Indexer Service."""\n'
                    'class EventIndexer:\n'
                    '    def __init__(self):\n'
                    '        self.events = []\n\n'
                    '    def add_event(self, event_id: str, payload: dict):\n'
                    '        self.events.append({"id": event_id, "data": payload})\n\n'
                    '    def filter_by_priority(self, priority: str) -> list:\n'
                    '        """Filter stored events by payload priority."""\n'
                    '        return [e for e in self.events if e.get("data", {}).get("priority") == priority]\n'
                ),
                "summary": "Add filter_by_priority method to EventIndexer",
            }],
        )
        self.assertIsNotNone(cs.change_set_id)
        self.assertEqual(cs.project_id, self.proj_analytics)
        self.assertEqual(cs.status, "proposed")
        self.assertEqual(len(cs.files), 1)
        self.assertEqual(cs.files[0].path, "indexer/indexer.py")

        # Query back via change_set_service
        fetched = self.container.agent_service.change_set_service.get_change_set(cs.change_set_id, actor=self.owner)
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched.change_set_id, cs.change_set_id)

    def test_03_authoritative_review_stored_and_retrievable(self):
        """Authoritative human review approval is recorded and retrievable via history API."""
        conv_id = uuid4().hex
        self.store.create_conversation(self.owner, self.proj_analytics, conv_id)
        turn_id = self.store.create_model_turn(
            actor=self.owner,
            conversation_id=conv_id,
            content="Implement filter_by_priority for EventIndexer",
            mode="chat",
            provider="deterministic",
            model="deterministic-local-v1",
            request_id="req_turn_02",
            digest="a" * 64,
            context={"project_id": self.proj_analytics},
        )
        self.store.start_model_turn(self.owner, turn_id)
        self.store.complete_model_turn(self.owner, turn_id, reply="Done")

        cs = self.container.agent_service.change_set_service.create_change_set(
            actor=self.owner,
            project_id=self.proj_analytics,
            conversation_id=conv_id,
            turn_id=turn_id,
            request_id="req_cs_02",
            candidate_proposals=[{
                "path": "indexer/indexer.py",
                "proposed_content": self.orig_indexer_content + "\n    def filter_by_priority(self): pass\n",
                "summary": "Stub filter_by_priority",
            }],
        )

        # Record review decision
        rev = self.container.agent_service.change_set_service.record_review_decision(
            actor=self.owner,
            change_set_id=cs.change_set_id,
            verdict="approved",
            snapshot_digest=cs.snapshot_digest,
            feedback="Confirmed C-27 authoritative human approval",
        )
        self.assertEqual(rev["verdict"], "approved")
        self.assertEqual(rev["status"], "approved")

        # Fetch history
        hist = self.container.agent_service.change_set_service.get_change_set_history(self.owner, cs.change_set_id)
        self.assertEqual(hist["status"], "approved")
        self.assertEqual(len(hist["reviews"]), 1)
        self.assertEqual(hist["reviews"][0]["verdict"], "approved")
        self.assertEqual(hist["reviews"][0]["reviewer"], self.owner)

    def test_04_synthetic_delivery_rehearsal_journal_immutability(self):
        """Synthetic delivery rehearsal stages files in sandbox; real workspace remains untouched."""
        conv_id = uuid4().hex
        self.store.create_conversation(self.owner, self.proj_analytics, conv_id)
        turn_id = self.store.create_model_turn(
            actor=self.owner,
            conversation_id=conv_id,
            content="Implement filter_by_priority for EventIndexer",
            mode="chat",
            provider="deterministic",
            model="deterministic-local-v1",
            request_id="req_turn_03",
            digest="a" * 64,
            context={"project_id": self.proj_analytics},
        )
        self.store.start_model_turn(self.owner, turn_id)
        self.store.complete_model_turn(self.owner, turn_id, reply="Done")

        cs = self.container.agent_service.change_set_service.create_change_set(
            actor=self.owner,
            project_id=self.proj_analytics,
            conversation_id=conv_id,
            turn_id=turn_id,
            request_id="req_cs_03",
            candidate_proposals=[{
                "path": "indexer/indexer.py",
                "proposed_content": self.orig_indexer_content + "\n    def filter_by_priority(self): pass\n",
                "summary": "Stub filter_by_priority",
            }],
        )

        self.container.agent_service.change_set_service.record_review_decision(
            actor=self.owner,
            change_set_id=cs.change_set_id,
            verdict="approved",
            snapshot_digest=cs.snapshot_digest,
        )

        # Prepare disposable synthetic workspace for rehearsal
        synth_ws = self.temp_dir / "disposable_synth_ws"
        synth_ws.mkdir(parents=True, exist_ok=True)
        (synth_ws / "indexer").mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(self.ws_analytics / "indexer" / "indexer.py"), str(synth_ws / "indexer" / "indexer.py"))

        # Run synthetic rehearsal targeting disposable workspace
        reh = self.container.agent_service.rehearse_delivery(
            actor=self.owner,
            change_set_id=cs.change_set_id,
            target_workspace=str(synth_ws),
        )
        self.assertEqual(reh.get("state"), "delivered")
        self.assertEqual(reh.get("staged_count"), 1)

        # Invariant: Original real workspace disk file is completely untouched
        with open(str(self.ws_analytics / "indexer" / "indexer.py"), "r", encoding="utf-8") as f:
            disk_content = f.read()
        self.assertEqual(disk_content, self.orig_indexer_content)
        self.assertNotIn("filter_by_priority", disk_content)

    def test_05_cross_project_isolation(self):
        """Conversations and change sets for proj_analytics cannot be accessed by proj_visual."""
        conv_id = uuid4().hex
        self.store.create_conversation(self.owner, self.proj_analytics, conv_id)

        # List conversations for proj_visual -> conv_id must not appear
        visual_convs = self.store.list_conversations(self.owner, self.proj_visual)
        self.assertNotIn(conv_id, [c["id"] for c in visual_convs])

        # List change sets for proj_visual -> empty
        visual_cs = self.container.agent_service.change_set_service.list_change_sets(self.owner, self.proj_visual)
        self.assertEqual(len(visual_cs), 0)


if __name__ == "__main__":
    unittest.main()
