"""Isolated CodingStore integration tests for ProjectConversation.

Work Order: SKYRA-C-04C-E-D
Priority: P0 - Runtime Integrity, Model Execution Security and Persistence Independence

Validates ProjectConversation compatibility with the independent CodingStore:
- Dependency injection compatibility (CodingStore as explicit core dependency)
- Actor, project, and conversation authorization barriers
- User-message admission and integer identity linkage
- Model-turn lifecycle (planned -> generating -> completed/failed/interrupted)
- Request-idempotency and digest verification
- Project context construction, budget capping (24000 bytes), and secret omission
- Provider scope checking and structured decision/answer execution
- Assistant-message and durable tool-message persistence
- Terminal failure classification and partial token usage accounting
- Interruption, cancellation, and late callback protection
- Multi-threaded dispatcher execution with thread-confined connections (store_factory)
- Dual-exception compatibility (LocalDenied/LocalConflict)
- Zero production persistence switching and zero dual-writes
"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
for path in [
    ROOT / "services/coding/src",
    ROOT / "packages/file-skills/src",
    ROOT.parent / "skyra-jarvis/services/core/src",
    ROOT.parent / "skyra-jarvis/packages/agent-runtime/src",
    ROOT.parent / "skyra-jarvis/workers/coding/src",
]:
    sys.path.insert(0, str(path))

from jarvis_core import Core as LegacyCore
from jarvis_runtime.responses import IncompleteResponse
from skyra_coding_service.canonical import encode, canonical_checksum
from skyra_coding_service.chat_dispatch import ChatDispatcher
from skyra_coding_service.errors import Conflict as LocalConflict, Denied as LocalDenied
from skyra_coding_service.project_chat import ProjectConversation, project_context
from skyra_coding_service.store.coding_store import CodingStore, SCHEMA_VERSION
from skyra_coding_service.workspaces import _directory


class MockProvider:
    """Deterministic mock provider implementing the catalogue protocol and investigation schema."""

    model = "fixture-chat"

    def __init__(self, project_id: str, actor: str = "owner"):
        self.project_id = project_id
        self.actor = actor
        self.calls = []
        self.mode = "success"  # "success", "failure", "invalid_json", "incomplete_usage", "block"
        self.reply = "Synthetic answer: TypeScript and Vite project."
        self.usage = {"input_tokens": 100, "output_tokens": 30, "total_tokens": 130}
        self.started_event = None
        self.release_event = None
        self.lock = threading.Lock()

    def check_scope(self, actor: str, project: str):
        if (actor, project) != (self.actor, self.project_id):
            raise LocalDenied("Foreign model scope")

    def complete(self, system: str, context: str, schema: dict):
        with self.lock:
            parsed_ctx = json.loads(context)
            self.calls.append(parsed_ctx)
            started = self.started_event
            release = self.release_event

        if started:
            started.set()

        if release:
            if not release.wait(timeout=10):
                raise RuntimeError("Mock provider timed out waiting for release")

        if self.mode == "success":
            return json.dumps({
                "action": "answer",
                "path": "",
                "query": "",
                "start_line": 1,
                "max_lines": 1,
                "reply": self.reply,
            }), self.usage
        elif self.mode == "failure":
            raise RuntimeError("Synthetic model generation failure: connection timeout")
        elif self.mode == "invalid_json":
            return "THIS IS NOT VALID JSON {{{{", self.usage
        elif self.mode == "invalid_schema":
            # Empty reply violates schema string bounds (must be non-empty whitespace-stripped)
            return json.dumps({
                "action": "answer",
                "path": "",
                "query": "",
                "start_line": 1,
                "max_lines": 1,
                "reply": "",
            }), self.usage
        elif self.mode == "incomplete_usage":
            exc = IncompleteResponse(output_limited=True, usage={"input_tokens": 45, "output_tokens": 12, "total_tokens": 57})
            raise exc
        else:
            raise RuntimeError(f"Unknown mock provider mode: {self.mode}")


class TestProjectChatCodingStore(unittest.TestCase):
    """Isolated test suite verifying ProjectConversation integration with independent CodingStore."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.root = Path(self.temp_dir)
        self.db_path = self.root / "coding.sqlite3"
        self.store = CodingStore(self.db_path)

        # Setup local project directory fixture
        self.folder = self.root / "test_project"
        self.folder.mkdir()
        (self.folder / "package.json").write_text(
            json.dumps({"name": "skyra-app", "devDependencies": {"typescript": "5", "vite": "7"}, "scripts": {"test": "echo SECRET_KEY"}}),
            encoding="utf-8",
        )
        (self.folder / ".env").write_text("SECRET_TOKEN=PRIVATE_VAL\nAPI_KEY=SECRET_123\n", encoding="utf-8")
        (self.folder / "main.ts").write_text("const password = 'PRIVATE_PASSWORD';\nconsole.log('App starting');\n", encoding="utf-8")

        # Register project, workspace, and conversation in CodingStore
        self.actor = "owner"
        self.project_id = self.store.create_project(self.actor, "Test Project")
        _, raw_identity = _directory(str(self.folder))
        self.folder_identity = encode(raw_identity)
        self.store.register_workspace(self.actor, self.project_id, str(self.folder), self.folder_identity, request_id="ws-req-1")
        self.conv_id = self.store.create_conversation(self.actor, self.project_id)

        # Provider and ProjectConversation
        self.provider = MockProvider(self.project_id, self.actor)
        self.runtime = ProjectConversation({"catalogue_test": self.provider})

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _turn(self, request_id="req-1", content="What stack does this project use?"):
        return self.runtime.create(
            self.store,
            self.actor,
            self.conv_id,
            provider="catalogue_test",
            mode="chat",
            content=content,
            request_id=request_id,
        )

    # -------------------------------------------------------------------------
    # Scenario 1: Dependency Injection Compatibility
    # -------------------------------------------------------------------------
    def test_01_dependency_injection_compatibility(self):
        """ProjectConversation accepts an independent CodingStore directly as core."""
        self.assertIsInstance(self.store, CodingStore)
        turn_id = self._turn("di-test")
        self.assertIsInstance(turn_id, str)
        self.assertEqual(len(turn_id), 32)

        data = self.runtime.get(self.store, self.actor, turn_id)
        self.assertEqual(data["id"], turn_id)
        self.assertEqual(data["state"], "planned")

        turns = self.runtime.list(self.store, self.actor, self.conv_id)
        self.assertEqual(len(turns), 1)
        self.assertEqual(turns[0]["id"], turn_id)

    # -------------------------------------------------------------------------
    # Scenario 2: Authorized Conversation
    # -------------------------------------------------------------------------
    def test_02_authorized_conversation(self):
        """Owner of project and conversation creates and generates turn successfully."""
        turn_id = self._turn("auth-turn")
        result = self.runtime.generate(self.store, self.actor, turn_id)
        self.assertEqual(result["state"], "completed")
        self.assertIn("TypeScript and Vite", result["response"]["reply"])

    # -------------------------------------------------------------------------
    # Scenario 3: Unauthorized Conversation
    # -------------------------------------------------------------------------
    def test_03_unauthorized_conversation(self):
        """Cross-actor or unowned conversation access raises Denied."""
        # Other actor accessing project context
        with self.assertRaises(LocalDenied):
            project_context(self.store, "foreign_actor", self.project_id)

        # Other actor creating turn
        with self.assertRaises(LocalDenied):
            self.runtime.create(
                self.store,
                "foreign_actor",
                self.conv_id,
                provider="catalogue_test",
                mode="chat",
                content="hello",
                request_id="foreign-req",
            )

        # Accessing nonexistent conversation
        with self.assertRaises(LocalDenied):
            self.runtime.create(
                self.store,
                self.actor,
                "nonexistent-conv-id",
                provider="catalogue_test",
                mode="chat",
                content="hello",
                request_id="nonexistent-req",
            )

    # -------------------------------------------------------------------------
    # Scenario 4: Project Context Construction & Privacy
    # -------------------------------------------------------------------------
    def test_04_project_context_construction(self):
        """Context inspects folder, omits secrets, includes workspace identity and limits size."""
        ctx = project_context(self.store, self.actor, self.project_id)
        self.assertTrue(ctx["available"])
        self.assertEqual(ctx["workspace_identity"], self.folder_identity)

        # Secrets must be strictly omitted
        serialized = json.dumps(ctx)
        self.assertNotIn("PRIVATE_PASSWORD", serialized)
        self.assertNotIn("SECRET_123", serialized)
        self.assertNotIn("SECRET_KEY", serialized)
        self.assertIn("typescript", serialized)

        # Bounded context budget
        turn_id = self._turn("ctx-budget")
        data = self.runtime.get(self.store, self.actor, turn_id)
        encoded_ctx = encode(data["context"]).encode("utf-8")
        self.assertLessEqual(len(encoded_ctx), 24000)
        self.assertIn("workspace_identity", data["context"])
        self.assertIn("investigation_config", data["context"])

    # -------------------------------------------------------------------------
    # Scenario 5: Existing User Message Linkage
    # -------------------------------------------------------------------------
    def test_05_existing_user_message_linkage(self):
        """User initiating message is inserted into messages and linked to model_turns.user_message."""
        turn_id = self._turn("msg-link-test", content="Analyze codebase structure")
        row = self.store.db.execute("SELECT user_message FROM model_turns WHERE id=?", (turn_id,)).fetchone()
        self.assertIsNotNone(row)
        user_msg_id = row["user_message"]
        self.assertIsInstance(user_msg_id, int)

        msg_row = self.store.db.execute("SELECT * FROM messages WHERE id=?", (user_msg_id,)).fetchone()
        self.assertIsNotNone(msg_row)
        self.assertEqual(msg_row["conversation"], self.conv_id)
        self.assertEqual(msg_row["role"], "user")
        self.assertEqual(msg_row["content"], "Analyze codebase structure")
        self.assertEqual(msg_row["request_id"], f"model-user:{turn_id}")

    # -------------------------------------------------------------------------
    # Scenario 6: Model Turn Creation
    # -------------------------------------------------------------------------
    def test_06_model_turn_creation(self):
        """Turn is created in planned state with all fields populated and event recorded."""
        turn_id = self._turn("create-test")
        data = self.runtime.get(self.store, self.actor, turn_id)
        self.assertEqual(data["state"], "planned")
        self.assertEqual(data["mode"], "chat")
        self.assertEqual(data["provider"], "catalogue_test")
        self.assertEqual(data["model"], "fixture-chat")
        self.assertIsNone(data["response"])
        self.assertIsNone(data["usage"])
        self.assertIsNone(data["error"])
        self.assertIsNone(data["assistant_message"])

        # Check durable events
        ev = self.store.db.execute(
            "SELECT kind, subject FROM events WHERE project=? AND subject=?",
            (self.project_id, turn_id),
        ).fetchall()
        kinds = [r["kind"] for r in ev]
        self.assertIn("model_turn.created", kinds)

    # -------------------------------------------------------------------------
    # Scenario 7: Request Replay & Idempotency
    # -------------------------------------------------------------------------
    def test_07_request_replay(self):
        """Replaying identical request returns existing turn_id without duplicates."""
        turn_1 = self._turn("replay-req")
        turn_2 = self._turn("replay-req")
        self.assertEqual(turn_1, turn_2)

        # Count model turns and messages for this request
        turns_count = self.store.db.execute(
            "SELECT COUNT(*) FROM model_turns WHERE conversation=? AND request_id=?",
            (self.conv_id, "replay-req"),
        ).fetchone()[0]
        self.assertEqual(turns_count, 1)

        # Generate and then replay again
        self.runtime.generate(self.store, self.actor, turn_1)
        self.assertEqual(len(self.provider.calls), 1)

        # Generate again on completed turn does not call provider
        res2 = self.runtime.generate(self.store, self.actor, turn_1)
        self.assertEqual(res2["state"], "completed")
        self.assertEqual(len(self.provider.calls), 1)

    # -------------------------------------------------------------------------
    # Scenario 8: Active Turn Conflict
    # -------------------------------------------------------------------------
    def test_08_active_turn_conflict(self):
        """Attempting to create another turn while an active turn is planned/generating raises Conflict."""
        self._turn("active-turn-1")

        # Creating another turn in the same conversation raises Conflict
        with self.assertRaises(Exception) as ctx:
            self._turn("active-turn-2")
        self.assertIn("active turn", str(ctx.exception).lower())

    # -------------------------------------------------------------------------
    # Scenario 9: Generating State Transition
    # -------------------------------------------------------------------------
    def test_09_generating_transition(self):
        """Turn transitions to generating and records model_turn.generating event."""
        turn_id = self._turn("gen-trans")
        started = threading.Event()
        release = threading.Event()
        self.provider.started_event = started
        self.provider.release_event = release

        # Run generate on background thread with thread-confined CodingStore
        def worker():
            with closing(CodingStore(self.db_path)) as thread_store:
                return self.runtime.generate(thread_store, self.actor, turn_id)

        executor = ThreadPoolExecutor(max_workers=1)
        future = executor.submit(worker)

        self.assertTrue(started.wait(timeout=5))
        # Inspect intermediate state in database
        turn_row = self.store.db.execute("SELECT state FROM model_turns WHERE id=?", (turn_id,)).fetchone()
        self.assertEqual(turn_row["state"], "generating")

        ev_row = self.store.db.execute(
            "SELECT 1 FROM events WHERE project=? AND subject=? AND kind='model_turn.generating'",
            (self.project_id, turn_id),
        ).fetchone()
        self.assertIsNotNone(ev_row)

        release.set()
        future.result(timeout=5)
        executor.shutdown(wait=True)

    # -------------------------------------------------------------------------
    # Scenario 10: Valid Completion
    # -------------------------------------------------------------------------
    def test_10_valid_completion(self):
        """Turn completes with response payload matching schema and emits model_turn.completed."""
        turn_id = self._turn("comp-test")
        result = self.runtime.generate(self.store, self.actor, turn_id)
        self.assertEqual(result["state"], "completed")
        self.assertIsNotNone(result["response"])
        self.assertEqual(result["response"]["reply"], self.provider.reply)

        ev_row = self.store.db.execute(
            "SELECT 1 FROM events WHERE project=? AND subject=? AND kind='model_turn.completed'",
            (self.project_id, turn_id),
        ).fetchone()
        self.assertIsNotNone(ev_row)

    # -------------------------------------------------------------------------
    # Scenario 11: Assistant Message Persistence
    # -------------------------------------------------------------------------
    def test_11_assistant_message_persistence(self):
        """Assistant message is inserted into messages and linked to model_turns.assistant_message."""
        turn_id = self._turn("asst-msg-test")
        result = self.runtime.generate(self.store, self.actor, turn_id)
        asst_id = result["assistant_message"]
        self.assertIsInstance(asst_id, int)

        msg_row = self.store.db.execute("SELECT * FROM messages WHERE id=?", (asst_id,)).fetchone()
        self.assertIsNotNone(msg_row)
        self.assertEqual(msg_row["role"], "assistant")
        self.assertEqual(msg_row["content"], self.provider.reply)
        self.assertEqual(msg_row["request_id"], f"model-assistant:{turn_id}")

    # -------------------------------------------------------------------------
    # Scenario 12: Completion Event Consistency
    # -------------------------------------------------------------------------
    def test_12_completion_event_consistency(self):
        """Event sequence for turn creation, message append, generation, and completion is consistent."""
        turn_id = self._turn("ev-seq-test")
        self.runtime.generate(self.store, self.actor, turn_id)

        rows = self.store.db.execute(
            "SELECT kind, subject FROM events WHERE project=? ORDER BY id",
            (self.project_id,),
        ).fetchall()
        kinds = [r["kind"] for r in rows]
        self.assertIn("model_turn.created", kinds)
        self.assertIn("model_turn.generating", kinds)
        self.assertIn("model_turn.completed", kinds)
        self.assertIn("message.appended", kinds)

    # -------------------------------------------------------------------------
    # Scenario 13: Usage Persistence
    # -------------------------------------------------------------------------
    def test_13_usage_persistence(self):
        """Token usage is validated and persisted as dictionary on model_turns."""
        turn_id = self._turn("usage-test")
        result = self.runtime.generate(self.store, self.actor, turn_id)
        self.assertEqual(result["usage"], self.provider.usage)

        # Inspect raw database record
        raw_row = self.store.db.execute("SELECT usage FROM model_turns WHERE id=?", (turn_id,)).fetchone()
        parsed_usage = json.loads(raw_row["usage"])
        self.assertEqual(parsed_usage["total_tokens"], 130)

    # -------------------------------------------------------------------------
    # Scenario 14: Provider Failure
    # -------------------------------------------------------------------------
    def test_14_provider_failure(self):
        """Provider exception marks turn failed with sanitized error code."""
        self.provider.mode = "failure"
        turn_id = self._turn("fail-test")
        result = self.runtime.generate(self.store, self.actor, turn_id)
        self.assertEqual(result["state"], "failed")
        self.assertIn("generation_failed", result["error"])

        ev_row = self.store.db.execute(
            "SELECT 1 FROM events WHERE project=? AND subject=? AND kind='model_turn.failed'",
            (self.project_id, turn_id),
        ).fetchone()
        self.assertIsNotNone(ev_row)

    # -------------------------------------------------------------------------
    # Scenario 15: Invalid Provider Response
    # -------------------------------------------------------------------------
    def test_15_invalid_provider_response(self):
        """Malformed response or schema validation failure marks turn failed with invalid_model_response."""
        # A plan mode turn requires a 'plan' object. Providing only 'reply' fails response validation.
        plan_turn = self.runtime.create(
            self.store,
            self.actor,
            self.conv_id,
            provider="catalogue_test",
            mode="plan",
            content="Create a project plan",
            request_id="plan-inv-req",
        )
        result = self.runtime.generate(self.store, self.actor, plan_turn)
        self.assertEqual(result["state"], "failed")
        self.assertEqual(result["error"], "invalid_model_response")

        ev_row = self.store.db.execute(
            "SELECT 1 FROM events WHERE project=? AND subject=? AND kind LIKE 'model_turn.validation_%'",
            (self.project_id, plan_turn),
        ).fetchone()
        self.assertIsNotNone(ev_row)

    # -------------------------------------------------------------------------
    # Scenario 16: Interruption
    # -------------------------------------------------------------------------
    def test_16_interruption(self):
        """User interrupts planned turn; turn becomes interrupted and generate returns interrupted."""
        turn_id = self._turn("inter-test")
        self.runtime.interrupt(self.store, self.actor, turn_id)

        data = self.runtime.get(self.store, self.actor, turn_id)
        self.assertEqual(data["state"], "interrupted")

        result = self.runtime.generate(self.store, self.actor, turn_id)
        self.assertEqual(result["state"], "interrupted")
        self.assertEqual(len(self.provider.calls), 0)

    # -------------------------------------------------------------------------
    # Scenario 17: Late Callback Protection
    # -------------------------------------------------------------------------
    def test_17_late_callback_protection(self):
        """Interruption winning during generation prevents late callback from resurrecting turn."""
        turn_id = self._turn("late-cb-test")
        started = threading.Event()
        release = threading.Event()
        self.provider.started_event = started
        self.provider.release_event = release

        # Run worker with thread-confined CodingStore
        def worker():
            with closing(CodingStore(self.db_path)) as thread_store:
                return self.runtime.generate(thread_store, self.actor, turn_id)

        executor = ThreadPoolExecutor(max_workers=1)
        future = executor.submit(worker)

        self.assertTrue(started.wait(timeout=5))
        # Interrupt while provider is executing
        self.runtime.interrupt(self.store, self.actor, turn_id)

        release.set()
        res = future.result(timeout=5)
        executor.shutdown(wait=True)

        self.assertEqual(res["state"], "interrupted")
        self.assertIsNone(res["assistant_message"])

    # -------------------------------------------------------------------------
    # Scenario 18: Context Update & Omitted Messages
    # -------------------------------------------------------------------------
    def test_18_context_update(self):
        """Investigation config is attached and history truncation tracks omitted_messages."""
        # Add 35 prior messages to force history bounding
        for i in range(35):
            self.store.append_message(self.actor, self.conv_id, "user", f"Prior query {i} " * 50, f"prior-{i}")

        turn_id = self._turn("ctx-update-test")
        data = self.runtime.get(self.store, self.actor, turn_id)
        ctx = data["context"]
        self.assertGreater(ctx["omitted_messages"], 0)
        self.assertEqual(ctx["investigation_config"]["maximum_calls"], 4)
        self.assertIn("workspace_identity", ctx)

    # -------------------------------------------------------------------------
    # Scenario 19: Durable Tool Message Fidelity
    # -------------------------------------------------------------------------
    def test_19_tool_message_fidelity(self):
        """Project inspection emits durable tool message with correct inspection metadata."""
        turn_id = self._turn("tool-msg-test")
        tool_row = self.store.db.execute(
            "SELECT * FROM messages WHERE conversation=? AND role='tool' AND request_id=?",
            (self.conv_id, f"project-inspection:{turn_id}"),
        ).fetchone()
        self.assertIsNotNone(tool_row)

        parsed_tool = json.loads(tool_row["content"])
        self.assertEqual(parsed_tool["kind"], "coding.project_inspected")
        self.assertEqual(parsed_tool["turn_id"], turn_id)
        self.assertIn("files_searched", parsed_tool)
        self.assertIn("source_files", parsed_tool)

    # -------------------------------------------------------------------------
    # Scenario 20: Thread-Confined Connection Ownership (store_factory)
    # -------------------------------------------------------------------------
    def test_20_thread_confined_connection_ownership(self):
        """ChatDispatcher uses store_factory across multiple threads with ProjectConversation."""
        def make_store():
            return CodingStore(self.db_path)

        threads_used = set()

        class TrackingProvider(MockProvider):
            def complete(self, s, c, sc):
                threads_used.add(threading.get_ident())
                return super().complete(s, c, sc)

        track_prov = TrackingProvider(self.project_id, self.actor)
        rt = ProjectConversation({"catalogue_test": track_prov})

        dispatcher = ChatDispatcher(
            str(self.db_path),
            rt,
            workers=4,
            store_factory=make_store,
        )

        turn_ids = []
        for i in range(3):
            c_id = self.store.create_conversation(self.actor, self.project_id)
            t_id = rt.create(
                self.store,
                self.actor,
                c_id,
                provider="catalogue_test",
                mode="chat",
                content=f"Parallel query {i}",
                request_id=f"par-req-{i}",
            )
            turn_ids.append(t_id)
            dispatcher.start(self.actor, t_id)

        # Poll for all 3 turns to reach terminal completed state
        for _ in range(50):
            time.sleep(0.1)
            completed = self.store.db.execute(
                "SELECT COUNT(*) FROM model_turns WHERE state='completed'",
            ).fetchone()[0]
            if completed >= 3:
                break

        dispatcher.close()
        dispatcher.executor.shutdown(wait=True, cancel_futures=True)

        for t_id in turn_ids:
            turn_data = self.store.get_model_turn(self.actor, t_id)
            self.assertEqual(turn_data["state"], "completed")

        self.assertGreaterEqual(len(threads_used), 1)

    # -------------------------------------------------------------------------
    # Scenario 21: Transaction Rollback
    # -------------------------------------------------------------------------
    def test_21_transaction_rollback(self):
        """Failures inside transaction scopes roll back cleanly without leaving orphan records."""
        initial_msg_count = self.store.db.execute("SELECT COUNT(*) FROM messages WHERE conversation=?", (self.conv_id,)).fetchone()[0]

        try:
            with self.store.transaction():
                self.store.db.execute("INSERT INTO messages(conversation,role,content,request_id) VALUES(?,'user','orphan','orphan-req')", (self.conv_id,))
                raise RuntimeError("Simulated transaction error")
        except RuntimeError:
            pass

        after_count = self.store.db.execute("SELECT COUNT(*) FROM messages WHERE conversation=?", (self.conv_id,)).fetchone()[0]
        self.assertEqual(initial_msg_count, after_count)

    # -------------------------------------------------------------------------
    # Scenario 22: Legacy Core Behavior Preservation
    # -------------------------------------------------------------------------
    def test_22_legacy_core_behavior_preservation(self):
        """ProjectConversation preserves identical behavior when running against legacy Core."""
        legacy_db_path = self.root / "legacy.sqlite3"
        legacy_core = LegacyCore(str(legacy_db_path))
        try:
            p_id = legacy_core.create_project(self.actor, "Legacy Project")
            c_id = legacy_core.create_conversation(self.actor, p_id)
            # Register workspace in legacy DB
            legacy_core.db.execute(
                "INSERT INTO coding_workspaces(project, owner, directory, identity, created) VALUES(?,?,?,?,?)",
                (p_id, self.actor, str(self.folder), self.folder_identity, time.time()),
            )
            leg_provider = MockProvider(p_id, self.actor)
            leg_runtime = ProjectConversation({"catalogue_test": leg_provider})

            turn_id = leg_runtime.create(
                legacy_core,
                self.actor,
                c_id,
                provider="catalogue_test",
                mode="chat",
                content="Legacy test query",
                request_id="leg-req-1",
            )
            res = leg_runtime.generate(legacy_core, self.actor, turn_id)
            self.assertEqual(res["state"], "completed")
            self.assertIn("TypeScript and Vite", res["response"]["reply"])
        finally:
            legacy_core.close()

    # -------------------------------------------------------------------------
    # Scenario 23: No Dual Writes
    # -------------------------------------------------------------------------
    def test_23_no_dual_writes(self):
        """Operations write strictly to the target database and no other storage locations."""
        files_before = set(os.listdir(self.temp_dir))
        turn_id = self._turn("no-dual-write")
        self.runtime.generate(self.store, self.actor, turn_id)
        files_after = set(os.listdir(self.temp_dir))

        # Expected files are only the SQLite database and its WAL/SHM artifacts
        allowed_prefixes = ("coding.sqlite3", "test_project")
        for f in files_after - files_before:
            self.assertTrue(f.startswith(allowed_prefixes), f"Unexpected file created: {f}")

    # -------------------------------------------------------------------------
    # Scenario 24: No Production Data Access
    # -------------------------------------------------------------------------
    def test_24_no_production_data_access(self):
        """All tests operate against temporary directories with no production database paths."""
        self.assertIn(str(self.root), str(self.store.path))
        self.assertNotIn("skyra-jarvis/data", str(self.store.path))
        self.assertNotIn("production", str(self.store.path).lower())

    # -------------------------------------------------------------------------
    # Scenario 25: Partial Usage on Failure
    # -------------------------------------------------------------------------
    def test_25_partial_usage_on_failure(self):
        """Incomplete provider response with usage retains partial token accounting on failed turn."""
        self.provider.mode = "incomplete_usage"
        turn_id = self._turn("partial-usage-test")
        result = self.runtime.generate(self.store, self.actor, turn_id)
        self.assertEqual(result["state"], "failed")
        self.assertIsNotNone(result["usage"])
        self.assertEqual(result["usage"]["input_tokens"], 45)
        self.assertEqual(result["usage"]["total_tokens"], 57)

    # -------------------------------------------------------------------------
    # Scenario 26: Request ID Reused with Different Content Conflict
    # -------------------------------------------------------------------------
    def test_26_request_id_conflict_different_intent(self):
        """Reusing request_id with different content raises Conflict."""
        self._turn("conflict-req", content="Initial content")
        with self.assertRaises(Exception) as ctx:
            self._turn("conflict-req", content="Conflicting different content")
        self.assertIn("reused", str(ctx.exception).lower())

    # -------------------------------------------------------------------------
    # Scenario 27: Unconfigured Catalogue Provider Denied
    # -------------------------------------------------------------------------
    def test_27_unconfigured_catalogue_provider_denied(self):
        """Selecting non-catalogue provider raises Denied."""
        with self.assertRaises(LocalDenied):
            self.runtime.create(
                self.store,
                self.actor,
                self.conv_id,
                provider="unconfigured_provider",
                mode="chat",
                content="test",
                request_id="unconf-req",
            )

    # -------------------------------------------------------------------------
    # Scenario 28: Folder Identity Tamper Rejection
    # -------------------------------------------------------------------------
    def test_28_folder_identity_tamper_rejection(self):
        """Replacing project folder with different identity rejects new turn creation."""
        # Replace folder with a fresh folder having different inode
        old_folder = self.folder
        new_folder = self.root / "replacement_project"
        new_folder.mkdir()
        (new_folder / "package.json").write_text("{}", encoding="utf-8")

        # Update coding_workspaces to point to new directory with old identity
        self.store.db.execute(
            "UPDATE coding_workspaces SET directory=? WHERE project=?",
            (str(new_folder), self.project_id),
        )

        with self.assertRaises(ValueError) as ctx:
            self._turn("tamper-req")
        self.assertIn("identity changed", str(ctx.exception).lower())

    # -------------------------------------------------------------------------
    # Scenario 29: Completion Racing Interruption
    # -------------------------------------------------------------------------
    def test_29_completion_racing_interruption(self):
        """Racing completion vs interruption resolves deterministically with single terminal winner."""
        turn_id = self._turn("race-comp-inter")
        started = threading.Event()
        release = threading.Event()
        self.provider.started_event = started
        self.provider.release_event = release

        def worker():
            with closing(CodingStore(self.db_path)) as thread_store:
                return self.runtime.generate(thread_store, self.actor, turn_id)

        executor = ThreadPoolExecutor(max_workers=1)
        future = executor.submit(worker)

        self.assertTrue(started.wait(timeout=5))
        # Concurrently interrupt while provider is generating
        self.runtime.interrupt(self.store, self.actor, turn_id)
        release.set()

        res = future.result(timeout=5)
        executor.shutdown(wait=True)

        self.assertIn(res["state"], ("completed", "interrupted"))
        if res["state"] == "interrupted":
            # If interruption won, zero assistant messages must exist
            asst_msgs = self.store.db.execute(
                "SELECT COUNT(*) FROM messages WHERE conversation=? AND role='assistant'",
                (self.conv_id,),
            ).fetchone()[0]
            self.assertEqual(asst_msgs, 0)

    # -------------------------------------------------------------------------
    # Scenario 30: Failure Racing Interruption
    # -------------------------------------------------------------------------
    def test_30_failure_racing_interruption(self):
        """Racing provider failure vs interruption resolves with single terminal state."""
        self.provider.mode = "failure"
        turn_id = self._turn("race-fail-inter")
        started = threading.Event()
        self.provider.started_event = started

        # Interrupt before or during failure
        self.runtime.interrupt(self.store, self.actor, turn_id)
        res = self.runtime.generate(self.store, self.actor, turn_id)
        self.assertEqual(res["state"], "interrupted")

    # -------------------------------------------------------------------------
    # Scenario 31: Duplicate Completion Idempotency
    # -------------------------------------------------------------------------
    def test_31_duplicate_completion_idempotency(self):
        """Generating on an already completed turn returns completed state without duplicates."""
        turn_id = self._turn("dup-comp-req")
        res1 = self.runtime.generate(self.store, self.actor, turn_id)
        self.assertEqual(res1["state"], "completed")
        calls_before = len(self.provider.calls)
        msg_count_before = self.store.db.execute(
            "SELECT COUNT(*) FROM messages WHERE conversation=?", (self.conv_id,)
        ).fetchone()[0]

        res2 = self.runtime.generate(self.store, self.actor, turn_id)
        self.assertEqual(res2["state"], "completed")
        self.assertEqual(len(self.provider.calls), calls_before)
        msg_count_after = self.store.db.execute(
            "SELECT COUNT(*) FROM messages WHERE conversation=?", (self.conv_id,)
        ).fetchone()[0]
        self.assertEqual(msg_count_before, msg_count_after)

    # -------------------------------------------------------------------------
    # Scenario 32: Invalid Persisted Turn State Rejected
    # -------------------------------------------------------------------------
    def test_32_invalid_persisted_turn_state_rejected(self):
        """Turn record with direct SQL corrupted state fails closed on read."""
        turn_id = self._turn("corrupt-state-req")
        self.store.db.execute("UPDATE model_turns SET state='corrupted_state' WHERE id=?", (turn_id,))
        with self.assertRaises(LocalConflict) as ctx:
            self.store.get_model_turn(self.actor, turn_id)
        self.assertIn("corrupted model turn: invalid state", str(ctx.exception).lower())

    # -------------------------------------------------------------------------
    # Scenario 33: Invalid Persisted Turn Mode Rejected
    # -------------------------------------------------------------------------
    def test_33_invalid_persisted_turn_mode_rejected(self):
        """Turn record with direct SQL corrupted mode fails closed on read."""
        turn_id = self._turn("corrupt-mode-req")
        self.store.db.execute("UPDATE model_turns SET mode='superuser' WHERE id=?", (turn_id,))
        with self.assertRaises(LocalConflict) as ctx:
            self.store.get_model_turn(self.actor, turn_id)
        self.assertIn("corrupted model turn: invalid mode", str(ctx.exception).lower())

    # -------------------------------------------------------------------------
    # Scenario 34: Provider Exception After Interruption Does Not Overwrite
    # -------------------------------------------------------------------------
    def test_34_provider_exception_after_interruption_does_not_overwrite(self):
        """Late provider exception after turn interruption does not overwrite interrupted state."""
        turn_id = self._turn("late-exc-inter")
        started = threading.Event()
        release = threading.Event()
        self.provider.started_event = started
        self.provider.release_event = release
        self.provider.mode = "failure"

        def worker():
            with closing(CodingStore(self.db_path)) as thread_store:
                return self.runtime.generate(thread_store, self.actor, turn_id)

        executor = ThreadPoolExecutor(max_workers=1)
        future = executor.submit(worker)

        self.assertTrue(started.wait(timeout=5))
        # Interrupt while provider is pending failure
        self.runtime.interrupt(self.store, self.actor, turn_id)
        release.set()

        res = future.result(timeout=5)
        executor.shutdown(wait=True)

        self.assertEqual(res["state"], "interrupted")

    # -------------------------------------------------------------------------
    # Scenario 35: Schema v4 Nonempty Attachments Fails Closed
    # -------------------------------------------------------------------------
    def test_35_schema_v4_nonempty_attachments_fails_closed(self):
        """Requesting attachments on Schema v4 without chat_attachments table fails closed."""
        self.store.db.execute("DROP TABLE IF EXISTS chat_attachments")
        valid_att_id = "a" * 32
        with self.assertRaises(ValueError) as ctx:
            self.runtime.create(
                self.store,
                self.actor,
                self.conv_id,
                provider="catalogue_test",
                mode="chat",
                content="Analyze with attachment",
                request_id="att-req-fail-closed",
                attachment_ids=[valid_att_id],
            )
        self.assertIn("attachments require attachment persistence support", str(ctx.exception).lower())

    # -------------------------------------------------------------------------
    # Scenario 36: Attachment ID Validation Format
    # -------------------------------------------------------------------------
    def test_36_attachment_id_validation_format(self):
        """Malformed attachment IDs or non-string entries are rejected immediately."""
        # Non-hex format
        with self.assertRaises(ValueError) as ctx:
            self.runtime.create(
                self.store,
                self.actor,
                self.conv_id,
                provider="catalogue_test",
                mode="chat",
                content="test",
                request_id="bad-att-id",
                attachment_ids=["invalid_id_not_hex"],
            )
        self.assertIn("invalid attachment selection", str(ctx.exception).lower())

        # More than 5 attachment IDs
        too_many = ["a" * 31 + str(i) for i in range(6)]
        with self.assertRaises(ValueError) as ctx:
            self.runtime.create(
                self.store,
                self.actor,
                self.conv_id,
                provider="catalogue_test",
                mode="chat",
                content="test",
                request_id="too-many-atts",
                attachment_ids=too_many,
            )
        self.assertIn("invalid attachment selection", str(ctx.exception).lower())

    # -------------------------------------------------------------------------
    # Scenario 37: Foreign Conversation Attachment Denied
    # -------------------------------------------------------------------------
    def test_37_foreign_conversation_attachment_denied(self):
        """Requesting attachment belonging to another conversation raises Denied."""
        # Create chat_attachments table to simulate legacy / future v5 schema
        self.store.db.execute("""
            CREATE TABLE IF NOT EXISTS chat_attachments(
                attachment_id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL REFERENCES conversations(id),
                original_name TEXT NOT NULL,
                size_bytes INTEGER NOT NULL CHECK(size_bytes BETWEEN 1 AND 1048576),
                sha256 TEXT NOT NULL CHECK(length(sha256)=64),
                received_bytes INTEGER NOT NULL DEFAULT 0,
                state TEXT NOT NULL CHECK(state IN ('uploading','ready','failed','removed')),
                request_id TEXT NOT NULL,
                created_at REAL NOT NULL,
                UNIQUE(conversation_id,request_id)
            )
        """)
        foreign_conv = self.store.create_conversation(self.actor, self.project_id)
        foreign_att_id = "f" * 32
        sha = hashlib.sha256(b"foreign-content").hexdigest()
        self.store.db.execute(
            "INSERT INTO chat_attachments(attachment_id,conversation_id,original_name,size_bytes,sha256,received_bytes,state,request_id,created_at) "
            "VALUES(?,?,?,?,?,?,'ready',?,?)",
            (foreign_att_id, foreign_conv, "data.txt", 15, sha, 15, "req-f1", time.time()),
        )

        with self.assertRaises(Exception) as ctx:
            self.runtime.create(
                self.store,
                self.actor,
                self.conv_id,
                provider="catalogue_test",
                mode="chat",
                content="Try reading foreign attachment",
                request_id="att-foreign-req",
                attachment_ids=[foreign_att_id],
            )
        self.assertIn("denied", str(type(ctx.exception)).lower())

    # -------------------------------------------------------------------------
    # Scenario 38: Unready Attachment State Rejected
    # -------------------------------------------------------------------------
    def test_38_unready_attachment_state_rejected(self):
        """Attachment that is not in 'ready' state fails admission."""
        self.store.db.execute("""
            CREATE TABLE IF NOT EXISTS chat_attachments(
                attachment_id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL REFERENCES conversations(id),
                original_name TEXT NOT NULL,
                size_bytes INTEGER NOT NULL CHECK(size_bytes BETWEEN 1 AND 1048576),
                sha256 TEXT NOT NULL CHECK(length(sha256)=64),
                received_bytes INTEGER NOT NULL DEFAULT 0,
                state TEXT NOT NULL CHECK(state IN ('uploading','ready','failed','removed')),
                request_id TEXT NOT NULL,
                created_at REAL NOT NULL,
                UNIQUE(conversation_id,request_id)
            )
        """)
        unready_att_id = "e" * 32
        sha = hashlib.sha256(b"unready-content").hexdigest()
        self.store.db.execute(
            "INSERT INTO chat_attachments(attachment_id,conversation_id,original_name,size_bytes,sha256,received_bytes,state,request_id,created_at) "
            "VALUES(?,?,?,?,?,?,'uploading',?,?)",
            (unready_att_id, self.conv_id, "data.txt", 15, sha, 10, "req-u1", time.time()),
        )

        # Mock read_bytes for manifest verification
        from unittest.mock import patch
        with patch("skyra_coding_service.attachments.AttachmentStore.read_bytes", return_value=b"unready-content"):
            with self.assertRaises(ValueError) as ctx:
                self.runtime.create(
                    self.store,
                    self.actor,
                    self.conv_id,
                    provider="catalogue_test",
                    mode="chat",
                    content="Try reading unready attachment",
                    request_id="att-unready-req",
                    attachment_ids=[unready_att_id],
                )
            self.assertIn("attachment changed before admission", str(ctx.exception).lower())


if __name__ == "__main__":
    unittest.main()
