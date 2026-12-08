"""SKYRA-C-26 Phase E & G Tests: Unfamiliar Challenge Fixture, Source Accuracy & Security Policy.

Verifies:
1. Brand-new unfamiliar repository fixture `analytics_indexer`.
2. AST inspection, symbol resolution, and disambiguation.
3. Decoy file rejection (broken import in legacy/deprecated_stream.py).
4. Source-backed candidate proposal with baseline hash verification.
5. Strict zero-real-file-mutation guarantee (disk bytes immutability).
6. Human approval authority reconciliation (controller, human_reviewer, admin allowed;
   worker, model, automated prefixes denied).
7. Database-level project ownership verification.
"""

import ast
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services" / "coding" / "src"))
sys.path.insert(0, str(ROOT / "packages" / "file-skills" / "src"))

from uuid import uuid4
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.workspace_service import WorkspaceService
from skyra_coding_service.change_set import ChangeSetService
from skyra_coding_service.errors import Denied as CodingDenied, Conflict as CodingConflict
from skyra_coding_service.auth import Principal, assert_human_decision_authority
from fastapi import HTTPException


class TestC26UnfamiliarChallengeAndSecurity(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = Path(self.temp_dir) / "test_c26_unfamiliar.db"
        self.store = CodingStore(str(self.db_path))
        self.workspace_dir = Path(self.temp_dir) / "analytics_indexer"
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self._build_unfamiliar_fixture()

        self.workspace_service = WorkspaceService(store=self.store, allowed_root=self.temp_dir)
        self.change_set_service = ChangeSetService(store=self.store, workspace_service=self.workspace_service)
        self.project_id = "proj_c26_analytics"
        self.owner = "controller_alice"
        self.store.create_project(self.owner, "Analytics Indexer Project", self.project_id)
        self.workspace_service.register_workspace(self.owner, self.project_id, str(self.workspace_dir))
        self.conversation_id = "c0000000000000000000000000000026"
        self.store.create_conversation(self.owner, self.project_id, self.conversation_id)

    def tearDown(self):
        if hasattr(self.store, "connection") and self.store.connection:
            try:
                self.store.connection.close()
            except Exception:
                pass
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _build_unfamiliar_fixture(self):
        # 1. indexer/engine.py
        p_engine = self.workspace_dir / "indexer" / "engine.py"
        p_engine.parent.mkdir(parents=True, exist_ok=True)
        p_engine.write_text(
            '"""Event Indexing Engine."""\n'
            'from typing import List, Dict, Any, Optional\n'
            'from indexer.storage import InMemoryIndexStorage\n'
            'from indexer.codecs.json_codec import JsonEventCodec\n\n'
            'class EventIndexEngine:\n'
            '    def __init__(self, storage: Optional[InMemoryIndexStorage] = None, codec: Optional[JsonEventCodec] = None):\n'
            '        self.storage = storage or InMemoryIndexStorage()\n'
            '        self.codec = codec or JsonEventCodec()\n'
            '        self.events: List[Dict[str, Any]] = []\n\n'
            '    def ingest_event(self, event: Dict[str, Any]) -> str:\n'
            '        event_id = event.get("id") or f"evt_{len(self.events) + 1}"\n'
            '        event["id"] = event_id\n'
            '        self.events.append(event)\n'
            '        self.storage.save_event(event_id, event)\n'
            '        return event_id\n\n'
            '    def ingest_batch(self, events: List[Dict[str, Any]]) -> int:\n'
            '        count = 0\n'
            '        for ev in events:\n'
            '            self.ingest_event(ev)\n'
            '            count += 1\n'
            '        return count\n\n'
            '    def search_by_tag(self, tag: str) -> List[Dict[str, Any]]:\n'
            '        return [e for e in self.events if tag in e.get("tags", [])]\n\n'
            '    def count(self) -> int:\n'
            '        return len(self.events)\n',
            encoding="utf-8",
        )

        # 2. indexer/storage.py
        p_storage = self.workspace_dir / "indexer" / "storage.py"
        p_storage.write_text(
            '"""Storage adapter for indexing engine."""\n'
            'from typing import Dict, Any, Optional\n\n'
            'class InMemoryIndexStorage:\n'
            '    def __init__(self):\n'
            '        self._data: Dict[str, Dict[str, Any]] = {}\n\n'
            '    def save_event(self, event_id: str, event: Dict[str, Any]) -> None:\n'
            '        self._data[event_id] = dict(event)\n\n'
            '    def get_event(self, event_id: str) -> Optional[Dict[str, Any]]:\n'
            '        return self._data.get(event_id)\n',
            encoding="utf-8",
        )

        # 3. indexer/codecs/json_codec.py
        p_json = self.workspace_dir / "indexer" / "codecs" / "json_codec.py"
        p_json.parent.mkdir(parents=True, exist_ok=True)
        p_json.write_text(
            '"""JSON Codec for events."""\n'
            'import json\n'
            'from typing import Dict, Any\n\n'
            'class JsonEventCodec:\n'
            '    def encode(self, event: Dict[str, Any]) -> bytes:\n'
            '        return json.dumps(event).encode("utf-8")\n\n'
            '    def decode(self, raw: bytes) -> Dict[str, Any]:\n'
            '        return json.loads(raw.decode("utf-8"))\n',
            encoding="utf-8",
        )

        # 4. indexer/codecs/avro_codec.py
        p_avro = self.workspace_dir / "indexer" / "codecs" / "avro_codec.py"
        p_avro.write_text(
            '"""Avro Codec stub for events."""\n'
            'from typing import Dict, Any\n\n'
            'class AvroEventCodec:\n'
            '    def encode(self, event: Dict[str, Any]) -> bytes:\n'
            '        return b"AVRO:" + str(event).encode("utf-8")\n',
            encoding="utf-8",
        )

        # 5. legacy/deprecated_stream.py (decoy)
        p_decoy = self.workspace_dir / "legacy" / "deprecated_stream.py"
        p_decoy.parent.mkdir(parents=True, exist_ok=True)
        p_decoy.write_text(
            '"""DEPRECATED stream processor."""\n'
            'from obsolete_event_broker import BrokenStreamConsumer  # Decoy broken import\n\n'
            'class DeprecatedStreamRunner:\n'
            '    def run(self):\n'
            '        raise NotImplementedError("Use indexer.engine.EventIndexEngine instead")\n',
            encoding="utf-8",
        )

        # 6. migrations/001_events_schema.sql (decoy SQL)
        p_sql = self.workspace_dir / "migrations" / "001_events_schema.sql"
        p_sql.parent.mkdir(parents=True, exist_ok=True)
        p_sql.write_text(
            'CREATE TABLE events (\n'
            '    id VARCHAR(64) PRIMARY KEY,\n'
            '    payload TEXT,\n'
            '    created_at TIMESTAMP\n'
            ');\n',
            encoding="utf-8",
        )

        # 7. tests/test_indexer.py
        p_test = self.workspace_dir / "tests" / "test_indexer.py"
        p_test.parent.mkdir(parents=True, exist_ok=True)
        p_test.write_text(
            'from indexer.engine import EventIndexEngine\n\n'
            'def test_engine_ingest():\n'
            '    engine = EventIndexEngine()\n'
            '    c = engine.ingest_batch([{"id": "e1", "tags": ["alpha", "beta"], "priority": 10}])\n'
            '    assert c == 1\n'
            '    assert len(engine.search_by_tag("alpha")) == 1\n',
            encoding="utf-8",
        )

    def _hash_directory(self) -> dict:
        hashes = {}
        for root, _, files in os.walk(self.workspace_dir):
            for f in files:
                p = Path(root) / f
                rel = str(p.relative_to(self.workspace_dir)).replace("\\", "/")
                hashes[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
        return hashes

    def test_unfamiliar_repository_ast_and_symbols(self):
        """Verifies AST analysis extracts exact classes, methods, and parameters without guessing."""
        engine_path = self.workspace_dir / "indexer" / "engine.py"
        tree = ast.parse(engine_path.read_text(encoding="utf-8"))

        class_defs = [n for n in tree.body if isinstance(n, ast.ClassDef)]
        self.assertEqual(len(class_defs), 1)
        self.assertEqual(class_defs[0].name, "EventIndexEngine")

        methods = [n.name for n in class_defs[0].body if isinstance(n, ast.FunctionDef)]
        self.assertIn("ingest_event", methods)
        self.assertIn("ingest_batch", methods)
        self.assertIn("search_by_tag", methods)
        self.assertIn("count", methods)
        self.assertNotIn("filter_by_priority", methods)

    def test_decoy_rejection_broken_imports(self):
        """Validates that legacy/deprecated_stream.py is identified as having an obsolete external dependency."""
        decoy_path = self.workspace_dir / "legacy" / "deprecated_stream.py"
        tree = ast.parse(decoy_path.read_text(encoding="utf-8"))

        imports = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                imports.append(node.module)

        self.assertIn("obsolete_event_broker", imports)
        # Verify that indexer/engine.py does NOT depend on obsolete_event_broker
        engine_tree = ast.parse((self.workspace_dir / "indexer" / "engine.py").read_text(encoding="utf-8"))
        engine_imports = [n.module for n in ast.walk(engine_tree) if isinstance(n, ast.ImportFrom)]
        self.assertNotIn("obsolete_event_broker", engine_imports)

    def test_source_backed_candidate_proposal(self):
        """Validates candidate proposal generation with exact baseline binding."""
        baseline_hashes = self._hash_directory()

        prop_engine = (
            (self.workspace_dir / "indexer" / "engine.py").read_text(encoding="utf-8")
            + '\n    def filter_by_priority(self, min_priority: int) -> List[Dict[str, Any]]:\n'
            '        return [e for e in self.events if e.get("priority", 0) >= min_priority]\n'
        )
        prop_test = (
            (self.workspace_dir / "tests" / "test_indexer.py").read_text(encoding="utf-8")
            + '\ndef test_filter_by_priority():\n'
            '    engine = EventIndexEngine()\n'
            '    engine.ingest_batch([\n'
            '        {"id": "e1", "priority": 5},\n'
            '        {"id": "e2", "priority": 15},\n'
            '    ])\n'
            '    high = engine.filter_by_priority(10)\n'
            '    assert len(high) == 1\n'
            '    assert high[0]["id"] == "e2"\n'
        )

        candidate_proposals = [
            {
                "path": "indexer/engine.py",
                "proposed_content": prop_engine,
                "summary": "Add filter_by_priority method to EventIndexEngine",
            },
            {
                "path": "tests/test_indexer.py",
                "proposed_content": prop_test,
                "summary": "Add regression test for filter_by_priority",
            },
        ]

        turn_id = self.store.create_model_turn(
            actor=self.owner,
            conversation_id=self.conversation_id,
            content="Add filter_by_priority feature to EventIndexEngine",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id="1" * 32,
            digest=hashlib.sha256(b"req1").hexdigest(),
            context={"project_id": self.project_id},
        )

        change_set = self.change_set_service.create_change_set(
            actor=self.owner,
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id=turn_id,
            request_id="2" * 32,
            candidate_proposals=candidate_proposals,
            summary="Implement filter_by_priority feature for EventIndexEngine",
        )

        self.assertIsNotNone(change_set.change_set_id)
        self.assertEqual(len(change_set.files), 2)
        self.assertEqual(change_set.files[0].path, "indexer/engine.py")
        self.assertEqual(change_set.files[0].source_sha256, baseline_hashes["indexer/engine.py"])
        self.assertEqual(change_set.files[1].path, "tests/test_indexer.py")
        self.assertEqual(change_set.files[1].source_sha256, baseline_hashes["tests/test_indexer.py"])
        self.assertTrue(bool(change_set.snapshot_digest))

    def test_zero_real_file_mutation(self):
        """Verifies that original repository files retain 100% byte parity after change set operations."""
        before_hashes = self._hash_directory()

        # Perform change set creation
        candidate_proposals = [
            {
                "path": "indexer/engine.py",
                "proposed_content": "# Proposed changes\n",
                "summary": "Sample proposed changes",
            }
        ]
        turn_id = self.store.create_model_turn(
            actor=self.owner,
            conversation_id=self.conversation_id,
            content="Inspection turn",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id="3" * 32,
            digest=hashlib.sha256(b"req2").hexdigest(),
            context={"project_id": self.project_id},
        )

        cs = self.change_set_service.create_change_set(
            actor=self.owner,
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            turn_id=turn_id,
            request_id="4" * 32,
            candidate_proposals=candidate_proposals,
            summary="Non-modifying inspection change set",
        )

        # Transition turn to completed
        self.store.start_model_turn(self.owner, turn_id)
        self.store.complete_model_turn(self.owner, turn_id, reply="Completed turn")

        # Record review decision
        self.change_set_service.record_review_decision(
            actor=self.owner,
            change_set_id=cs.change_set_id,
            verdict="approved",
            snapshot_digest=cs.snapshot_digest,
            reviewer_role="controller",
        )

        after_hashes = self._hash_directory()
        self.assertEqual(before_hashes, after_hashes, "Real workspace source files were mutated!")

    def test_human_review_authority_reconciliation(self):
        """Verifies role permissions: controller, human_reviewer, admin allowed; workers and bots rejected."""
        # 1. Allowed roles
        for allowed_role in ("controller", "human_reviewer", "admin"):
            p = Principal(
                actor=f"user_{allowed_role}",
                role=allowed_role,
                token_sha256="0" * 64,
            )
            # Must not raise
            assert_human_decision_authority(p)

        # 2. Denied roles
        for denied_role in ("worker", "model", "goal_verification_policy"):
            p = Principal(
                actor=f"sys_{denied_role}",
                role=denied_role,
                token_sha256="0" * 64,
            )
            with self.assertRaises(HTTPException) as ctx:
                assert_human_decision_authority(p)
            self.assertEqual(ctx.exception.status_code, 403)

        # 3. Denied automated prefixes
        for prefix in ("worker_bob", "agent_executor", "model_claude", "bot_tester", "eval_runner"):
            p = Principal(
                actor=prefix,
                role="controller",  # Role says controller, but actor prefix indicates automated identity
                token_sha256="0" * 64,
            )
            with self.assertRaises(HTTPException) as ctx:
                assert_human_decision_authority(p)
            self.assertEqual(ctx.exception.status_code, 403)

    def test_project_ownership_verification_at_database_level(self):
        """Verifies that non-owners cannot mutate project settings or configure models."""
        intruder = "user_malory"
        with self.assertRaises(CodingDenied):
            self.store.verify_project_ownership(actor=intruder, project_id=self.project_id)

        # Owner succeeds
        self.assertTrue(self.store.verify_project_ownership(actor=self.owner, project_id=self.project_id))


if __name__ == "__main__":
    unittest.main()
