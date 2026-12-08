"""Isolated CodingStore integration tests for ChatDispatcher.

Work Order: SKYRA-C-04C-E-C
Validates ChatDispatcher compatibility with the independent CodingStore:
- Lifecycle state transitions (planned -> generating -> completed/failed/interrupted)
- Multi-threaded connection safety (thread-confined connections via store_factory)
- Caller authorization barriers
- Successful model completion and assistant-message persistence
- Provider failure handling and error sanitization
- Interruption, cancellation, and late callback protection
- Request idempotency and response history contracts
- Zero production persistence switching and zero dual-writes
"""

from concurrent.futures import Future
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from skyra_coding_service.canonical import canonical_checksum
from skyra_coding_service.chat_dispatch import (
    ChatDispatcher,
    ChatCapacityError,
    SAFE_FAILURES,
)
from skyra_coding_service.errors import Conflict, Denied
from skyra_coding_service.store.coding_store import CodingStore, SCHEMA_VERSION


class MockRuntime:
    """Deterministic mock conversation runtime for testing chat dispatch against CodingStore."""

    def __init__(self):
        self.invocations = []
        self.thread_ids = []
        self.started_events = {}
        self.release_events = {}
        self.mode = "success"  # "success", "failure", "exception", "block"
        self.failure_code = "provider_timeout"
        self.reply = "Synthetic assistant reply"
        self.usage = {"input_tokens": 12, "output_tokens": 8, "total_tokens": 20}
        self.lock = threading.Lock()

    def set_events(self, turn_id: str, started: threading.Event, release: threading.Event):
        with self.lock:
            self.started_events[turn_id] = started
            self.release_events[turn_id] = release

    def generate(self, core: CodingStore, actor: str, turn: str):
        with self.lock:
            self.invocations.append(turn)
            self.thread_ids.append(threading.get_ident())
            started = self.started_events.get(turn)
            release = self.release_events.get(turn)

        # Transition turn to generating
        core.start_model_turn(actor, turn)

        if started:
            started.set()

        if release:
            if not release.wait(timeout=10):
                raise RuntimeError("Mock provider timed out waiting for release")

        if self.mode == "success":
            core.complete_model_turn(
                actor,
                turn,
                reply=self.reply,
                response_payload={"reply": self.reply},
                usage=self.usage,
            )
        elif self.mode == "failure":
            core.fail_model_turn(
                actor,
                turn,
                error_code=self.failure_code,
                usage=self.usage,
            )
        elif self.mode == "exception":
            raise RuntimeError("Synthetic private provider network error: API_KEY_SECRET_123")


class TestChatDispatchCodingStore(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.root = Path(self.temp_dir)
        self.db_path = self.root / "test_dispatch.sqlite3"
        self.store = CodingStore(self.db_path)
        self.runtime = MockRuntime()
        self.dispatchers = []

        # Setup standard actor, project, and conversation
        self.actor = "owner"
        self.project_id = self.store.create_project(self.actor, "Test Project")
        self.conversation_id = self.store.create_conversation(
            self.actor, self.project_id
        )

    def tearDown(self):
        for dispatcher in self.dispatchers:
            try:
                dispatcher.close()
                dispatcher.executor.shutdown(wait=True, cancel_futures=True)
            except Exception:
                pass
        try:
            self.store.close()
        except Exception:
            pass
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def store_factory(self) -> CodingStore:
        """Returns a new thread-confined CodingStore instance on the calling thread."""
        return CodingStore(self.db_path)

    def create_dispatcher(self, **kwargs) -> ChatDispatcher:
        dispatcher = ChatDispatcher(
            self.db_path,
            self.runtime,
            store_factory=self.store_factory,
            **kwargs,
        )
        self.dispatchers.append(dispatcher)
        return dispatcher

    def create_turn(
        self,
        name: str,
        request_id: str | None = None,
        conversation_id: str | None = None,
    ) -> str:
        conv_id = conversation_id or self.store.create_conversation(
            self.actor, self.project_id
        )
        req_id = request_id or name
        content = f"Prompt for {name}"
        digest = canonical_checksum(
            {"content": content, "provider": "test-provider", "model": "test-model", "mode": "chat"}
        )
        context = {"system": "test", "history": []}
        return self.store.create_model_turn(
            self.actor,
            conv_id,
            content,
            "chat",
            "test-provider",
            "test-model",
            req_id,
            digest,
            context,
        )

    def wait_turn_state(self, turn_id: str, expected_state: str, timeout: float = 5.0) -> dict:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with closing(self.store_factory()) as store:
                data = store.get_model_turn(self.actor, turn_id)
                if data["state"] == expected_state:
                    return data
            time.sleep(0.02)
        self.fail(f"Turn {turn_id} did not reach expected state '{expected_state}' within {timeout}s")

    # =========================================================================
    # 1. Dispatcher Initialization & Compatibility
    # =========================================================================

    def test_dispatcher_initialization_with_store_factory(self):
        """Dispatcher accepts store_factory and instantiates thread-confined CodingStore."""
        dispatcher = self.create_dispatcher()
        self.assertEqual(dispatcher.database, self.db_path)
        self.assertIsNotNone(dispatcher.store_factory)

        turn = self.create_turn("init")
        status = dispatcher.status(self.actor, turn)
        self.assertEqual(status["turn_id"], turn)
        self.assertEqual(status["state"], "planned")
        self.assertEqual(status["scheduling"], "not_started")

    def test_default_store_factory_preserves_legacy_core(self):
        """Omitting store_factory preserves Core(self.database) invocation path."""
        # ChatDispatcher without store_factory points to Core
        dispatcher = ChatDispatcher(self.db_path, self.runtime)
        self.dispatchers.append(dispatcher)
        self.assertIsNone(dispatcher.store_factory)

    # =========================================================================
    # 2. Authorization & Admission Barriers
    # =========================================================================

    def test_authorized_start_succeeds(self):
        """Owner can start a planned turn."""
        turn = self.create_turn("auth-start")
        dispatcher = self.create_dispatcher()
        status = dispatcher.start(self.actor, turn)
        self.assertEqual(status["turn_id"], turn)
        self.assertIn(status["state"], {"planned", "generating", "completed"})

    def test_foreign_actor_cannot_start_status_or_stop(self):
        """Unauthorized actor receives Denied on start, status, and stop without state mutation."""
        turn = self.create_turn("foreign-actor")
        dispatcher = self.create_dispatcher()

        for operation in (dispatcher.start, dispatcher.status, dispatcher.stop):
            with self.assertRaises(Denied):
                operation("malicious_actor", turn)

        with closing(self.store_factory()) as store:
            data = store.get_model_turn(self.actor, turn)
            self.assertEqual(data["state"], "planned")
        self.assertEqual(dispatcher.jobs, {})

    def test_nonexistent_turn_raises_denied(self):
        """Nonexistent turn ID raises Denied to prevent identifier scanning."""
        dispatcher = self.create_dispatcher()
        with self.assertRaises(Denied):
            dispatcher.status(self.actor, "nonexistent-turn-id")
        with self.assertRaises(Denied):
            dispatcher.start(self.actor, "nonexistent-turn-id")
        with self.assertRaises(Denied):
            dispatcher.stop(self.actor, "nonexistent-turn-id")

    # =========================================================================
    # 3. Model Turn Start Transitions & Idempotency
    # =========================================================================

    def test_valid_planned_to_generating_transition(self):
        """Starting a planned turn transitions to generating and runs via executor."""
        turn = self.create_turn("trans-gen")
        started = threading.Event()
        release = threading.Event()
        self.runtime.set_events(turn, started, release)

        dispatcher = self.create_dispatcher()
        dispatcher.start(self.actor, turn)

        self.assertTrue(started.wait(timeout=5))
        with closing(self.store_factory()) as store:
            data = store.get_model_turn(self.actor, turn)
            self.assertEqual(data["state"], "generating")

        release.set()
        self.wait_turn_state(turn, "completed")

    def test_repeated_start_does_not_dispatch_twice(self):
        """Repeated start calls while generating return status idempotently without duplicate tasks."""
        turn = self.create_turn("dup-start")
        started = threading.Event()
        release = threading.Event()
        self.runtime.set_events(turn, started, release)

        dispatcher = self.create_dispatcher()
        dispatcher.start(self.actor, turn)
        self.assertTrue(started.wait(timeout=5))

        # Repeated starts while running
        for _ in range(5):
            st = dispatcher.start(self.actor, turn)
            self.assertEqual(st["turn_id"], turn)

        release.set()
        self.wait_turn_state(turn, "completed")
        # Exactly one invocation in runtime
        self.assertEqual(self.runtime.invocations, [turn])

    def test_start_on_terminal_turn_does_not_dispatch(self):
        """Starting a turn that is already completed/failed does not submit to executor."""
        turn = self.create_turn("terminal-turn")
        with closing(self.store_factory()) as store:
            store.start_model_turn(self.actor, turn)
            store.complete_model_turn(self.actor, turn, "Done", {"reply": "Done"})

        dispatcher = self.create_dispatcher()
        status = dispatcher.start(self.actor, turn)
        self.assertEqual(status["state"], "completed")
        self.assertEqual(status["scheduling"], "terminal")
        self.assertEqual(self.runtime.invocations, [])

    def test_capacity_limits_preserve_planned_state(self):
        """Exceeding dispatcher capacity raises ChatCapacityError, keeping turn planned."""
        dispatcher = self.create_dispatcher(workers=1, capacity=1, per_actor=1)
        first = self.create_turn("first-cap")
        second = self.create_turn("second-cap")

        started = threading.Event()
        release = threading.Event()
        self.runtime.set_events(first, started, release)

        dispatcher.start(self.actor, first)
        self.assertTrue(started.wait(timeout=5))

        with self.assertRaises(ChatCapacityError):
            dispatcher.start(self.actor, second)

        with closing(self.store_factory()) as store:
            self.assertEqual(store.get_model_turn(self.actor, second)["state"], "planned")

        release.set()
        self.wait_turn_state(first, "completed")

    # =========================================================================
    # 4. Successful Model Completion & Message Persistence
    # =========================================================================

    def test_successful_model_completion_persists_assistant_message(self):
        """Successful generation persists assistant message in messages table."""
        turn = self.create_turn("success-persist")
        dispatcher = self.create_dispatcher()
        dispatcher.start(self.actor, turn)

        data = self.wait_turn_state(turn, "completed")
        self.assertIsNotNone(data["assistant_message"])
        self.assertEqual(data["response"], {"reply": "Synthetic assistant reply"})

        with closing(self.store_factory()) as store:
            messages = store.messages(self.actor, data["conversation"])
            assistant_msgs = [m for m in messages if m["role"] == "assistant"]
            self.assertEqual(len(assistant_msgs), 1)
            self.assertEqual(assistant_msgs[0]["content"], "Synthetic assistant reply")
            self.assertEqual(assistant_msgs[0]["request_id"], f"model-assistant:{turn}")

    def test_successful_completion_persists_events_and_usage(self):
        """Successful completion emits model_turn.completed event and persists valid usage."""
        turn = self.create_turn("success-events")
        dispatcher = self.create_dispatcher()
        dispatcher.start(self.actor, turn)

        data = self.wait_turn_state(turn, "completed")
        self.assertEqual(data["usage"]["total_tokens"], 20)

        with closing(self.store_factory()) as store:
            events = store.events(self.actor, self.project_id)
            completed_events = [e for e in events if e["kind"] == "model_turn.completed" and e["subject"] == turn]
            self.assertEqual(len(completed_events), 1)

    # =========================================================================
    # 5. Provider Failure Handling & Error Sanitization
    # =========================================================================

    def test_provider_failure_transitions_to_failed_and_preserves_usage(self):
        """Provider failure marks turn failed, preserves partial usage, and writes no assistant message."""
        turn = self.create_turn("provider-fail")
        self.runtime.mode = "failure"
        self.runtime.failure_code = "provider_timeout"
        self.runtime.usage = {"input_tokens": 15, "output_tokens": 0, "total_tokens": 15}

        dispatcher = self.create_dispatcher()
        dispatcher.start(self.actor, turn)

        data = self.wait_turn_state(turn, "failed")
        self.assertEqual(data["error"], "provider_timeout")
        self.assertEqual(data["usage"]["total_tokens"], 15)
        self.assertIsNone(data["assistant_message"])

        status = dispatcher.status(self.actor, turn)
        self.assertEqual(status["failure"], "provider_timeout")

        with closing(self.store_factory()) as store:
            messages = store.messages(self.actor, data["conversation"])
            assistant_msgs = [m for m in messages if m["role"] == "assistant"]
            self.assertEqual(len(assistant_msgs), 0)

    def test_unhandled_exception_masked_to_dispatch_failed(self):
        """Unhandled exceptions in runtime.generate are masked to dispatch_failed without secret leakage."""
        turn = self.create_turn("unhandled-exc")
        self.runtime.mode = "exception"

        dispatcher = self.create_dispatcher()
        dispatcher.start(self.actor, turn)

        data = self.wait_turn_state(turn, "failed")
        self.assertEqual(data["error"], "dispatch_failed")

        status = dispatcher.status(self.actor, turn)
        self.assertEqual(status["failure"], "dispatch_failed")
        self.assertNotIn("API_KEY_SECRET_123", json.dumps(status))

        with closing(self.store_factory()) as store:
            events = store.events(self.actor, self.project_id)
            failed_events = [e for e in events if e["kind"] == "model_turn.dispatch_failed" and e["subject"] == turn]
            self.assertEqual(len(failed_events), 1)

    # =========================================================================
    # 6. Interruption, Stop Semantics & Late Callback Protection
    # =========================================================================

    def test_stop_while_generating_records_interrupted(self):
        """Stopping a running turn records interrupted state and emits model_turn.interrupted."""
        turn = self.create_turn("stop-generating")
        started = threading.Event()
        release = threading.Event()
        self.runtime.set_events(turn, started, release)

        dispatcher = self.create_dispatcher()
        dispatcher.start(self.actor, turn)
        self.assertTrue(started.wait(timeout=5))

        stop_result = dispatcher.stop(self.actor, turn)
        self.assertEqual(stop_result["state"], "interrupted")

        release.set()
        dispatcher.executor.shutdown(wait=True)

        with closing(self.store_factory()) as store:
            data = store.get_model_turn(self.actor, turn)
            self.assertEqual(data["state"], "interrupted")
            # Zero assistant messages appended
            messages = store.messages(self.actor, data["conversation"])
            self.assertFalse(any(m["role"] == "assistant" for m in messages))

    def test_interrupt_before_start_transitions_to_interrupted(self):
        """Stopping a planned turn before dispatch starts records interrupted state immediately."""
        turn = self.create_turn("stop-planned")
        dispatcher = self.create_dispatcher()
        result = dispatcher.stop(self.actor, turn)
        self.assertEqual(result["state"], "interrupted")

        with closing(self.store_factory()) as store:
            data = store.get_model_turn(self.actor, turn)
            self.assertEqual(data["state"], "interrupted")

    def test_provider_exception_after_interruption_preserves_interrupted_state(self):
        """Provider exception occurring after interruption has already won does not overwrite state."""
        turn = self.create_turn("exc-after-interrupt")
        with closing(self.store_factory()) as store:
            store.start_model_turn(self.actor, turn)
            store.interrupt_model_turn(self.actor, turn)

        # Simulating provider throwing an exception after turn was interrupted
        with closing(self.store_factory()) as store:
            data = store.get_model_turn(self.actor, turn)
            self.assertEqual(data["state"], "interrupted")
            # Attemping fail_model_turn on already terminal turn
            with self.assertRaises(Conflict):
                store.fail_model_turn(self.actor, turn, "generation_failed")

            # Verify state remained interrupted
            refreshed = store.get_model_turn(self.actor, turn)
            self.assertEqual(refreshed["state"], "interrupted")

    def test_repeated_stop_is_idempotent(self):
        """Repeated stop calls on interrupted turn return status without error."""
        turn = self.create_turn("repeat-stop")
        started = threading.Event()
        release = threading.Event()
        self.runtime.set_events(turn, started, release)

        dispatcher = self.create_dispatcher()
        dispatcher.start(self.actor, turn)
        self.assertTrue(started.wait(timeout=5))

        res1 = dispatcher.stop(self.actor, turn)
        res2 = dispatcher.stop(self.actor, turn)
        self.assertEqual(res1["state"], "interrupted")
        self.assertEqual(res2["state"], "interrupted")

        release.set()
        dispatcher.executor.shutdown(wait=True)

    def test_late_completion_cannot_resurrect_interrupted_turn(self):
        """Late provider callback attempting completion on interrupted turn fails closed (Conflict)."""
        turn = self.create_turn("late-completion")
        with closing(self.store_factory()) as store:
            store.start_model_turn(self.actor, turn)
            store.interrupt_model_turn(self.actor, turn)

        # Attempt late completion directly on store
        with closing(self.store_factory()) as store:
            with self.assertRaises(Conflict):
                store.complete_model_turn(self.actor, turn, "Late reply", {"reply": "Late reply"})

            # Verify turn remains interrupted
            data = store.get_model_turn(self.actor, turn)
            self.assertEqual(data["state"], "interrupted")
            self.assertIsNone(data["assistant_message"])

    def test_stop_racing_completion_deterministic(self):
        """Stop racing provider completion results in exactly one terminal winner."""
        turn = self.create_turn("stop-race")
        barrier = threading.Barrier(2)
        winner = []

        def provider_complete():
            with closing(self.store_factory()) as store:
                store.start_model_turn(self.actor, turn)
                barrier.wait()
                try:
                    store.complete_model_turn(self.actor, turn, "Reply", {"reply": "Reply"})
                    winner.append("complete")
                except Conflict:
                    pass

        t = threading.Thread(target=provider_complete)
        t.start()

        dispatcher = self.create_dispatcher()
        barrier.wait()
        dispatcher.stop(self.actor, turn)
        t.join()

        with closing(self.store_factory()) as store:
            data = store.get_model_turn(self.actor, turn)
            self.assertIn(data["state"], {"completed", "interrupted"})
            if data["state"] == "interrupted":
                self.assertIsNone(data["assistant_message"])
            elif data["state"] == "completed":
                self.assertIsNotNone(data["assistant_message"])

    def test_shutdown_cancels_queued_work_and_interrupts_planned(self):
        """Closing dispatcher cancels queued turns and transitions planned turns to interrupted."""
        dispatcher = self.create_dispatcher(workers=1, capacity=3, per_actor=3)
        a = self.create_turn("active-job")
        b = self.create_turn("queued-job")

        started = threading.Event()
        release = threading.Event()
        self.runtime.set_events(a, started, release)

        dispatcher.start(self.actor, a)
        self.assertTrue(started.wait(timeout=5))
        dispatcher.start(self.actor, b)

        # Close dispatcher while b is queued
        dispatcher.close()

        with closing(self.store_factory()) as store:
            self.assertEqual(store.get_model_turn(self.actor, b)["state"], "interrupted")

        release.set()
        self.wait_turn_state(a, "completed")

    # =========================================================================
    # 7. Multi-Threaded Safety & Thread Confinement
    # =========================================================================

    def test_multi_threaded_background_connections_are_confined(self):
        """Each background task executes with its own thread-confined CodingStore connection."""
        turn1 = self.create_turn("thread-1")
        turn2 = self.create_turn("thread-2")

        dispatcher = self.create_dispatcher(workers=2, capacity=4, per_actor=4)
        dispatcher.start(self.actor, turn1)
        dispatcher.start(self.actor, turn2)

        self.wait_turn_state(turn1, "completed")
        self.wait_turn_state(turn2, "completed")

        main_thread = threading.get_ident()
        # Verify background threads executed on non-main threads
        self.assertTrue(all(tid != main_thread for tid in self.runtime.thread_ids))
        self.assertEqual(len(self.runtime.invocations), 2)

    # =========================================================================
    # 8. Responses History Contract
    # =========================================================================

    def test_responses_history_retrieves_turn_statuses(self):
        """responses() returns bounded turn projections for owned user messages."""
        turn = self.create_turn("resp-turn")
        dispatcher = self.create_dispatcher()
        dispatcher.start(self.actor, turn)
        self.wait_turn_state(turn, "completed")

        with closing(self.store_factory()) as store:
            turn_data = store.get_model_turn(self.actor, turn)
            user_msg_id = turn_data["user_message"]
            conv_id = turn_data["conversation"]

        res = dispatcher.responses(self.actor, conv_id, [user_msg_id])
        self.assertEqual(res["project"], self.project_id)
        self.assertEqual(res["conversation"], conv_id)
        self.assertEqual(len(res["items"]), 1)
        self.assertEqual(res["items"][0]["turn_id"], turn)
        self.assertEqual(res["items"][0]["message_id"], user_msg_id)
        self.assertEqual(res["items"][0]["state"], "completed")

    def test_responses_history_rejects_unowned_or_invalid_messages(self):
        """responses() raises LocalDenied for messages outside conversation and ValueError for invalid IDs."""
        turn = self.create_turn("resp-unowned")
        dispatcher = self.create_dispatcher()

        with closing(self.store_factory()) as store:
            turn_data = store.get_model_turn(self.actor, turn)
            user_msg_id = turn_data["user_message"]
            conv_id = turn_data["conversation"]

        # Different actor
        with self.assertRaises(Denied):
            dispatcher.responses("other_actor", conv_id, [user_msg_id])

        # Invalid IDs
        for invalid_ids in ([], [user_msg_id, user_msg_id], [-1], [0], list(range(1, 62))):
            with self.assertRaises(ValueError):
                dispatcher.responses(self.actor, conv_id, invalid_ids)

    # =========================================================================
    # 9. Two Distinct Projects Execution Isolation
    # =========================================================================

    def test_two_projects_keep_dispatch_scopes_isolated(self):
        """Two projects run independently through dispatcher without cross-project interference."""
        second_proj = self.store.create_project(self.actor, "Second Project")
        with closing(self.store_factory()) as store:
            second_conv = store.create_conversation(self.actor, second_proj)
            sec_content = "Second project prompt"
            sec_digest = canonical_checksum(
                {"content": sec_content, "provider": "test-provider", "model": "test-model", "mode": "chat"}
            )
            turn_second = store.create_model_turn(
                self.actor,
                second_conv,
                sec_content,
                "chat",
                "test-provider",
                "test-model",
                "sec-req",
                sec_digest,
                {"system": "test"},
            )

        turn_first = self.create_turn("first-project-turn")

        dispatcher = self.create_dispatcher(workers=2, capacity=4, per_actor=4)
        st1 = dispatcher.start(self.actor, turn_first)
        st2 = dispatcher.start(self.actor, turn_second)

        self.assertEqual(st1["project"], self.project_id)
        self.assertEqual(st2["project"], second_proj)

        self.wait_turn_state(turn_first, "completed")
        self.wait_turn_state(turn_second, "completed")

    # =========================================================================
    # 10. Subprocess Standalone Import Isolation
    # =========================================================================

    def test_subprocess_standalone_import_isolation(self):
        """Verifies that ChatDispatcher with CodingStore runs in a clean subprocess with zero Jarvis imports."""
        src_dir = Path(__file__).resolve().parent.parent / "services" / "coding" / "src"
        escaped_src = str(src_dir).replace("\\", "\\\\")
        escaped_db = str(self.db_path).replace("\\", "\\\\")

        script = f"""
import sys
# Ensure only skyra_coding_service is in sys.path
sys.path = [r"{escaped_src}"] + [p for p in sys.path if "jarvis" not in p.lower() and "site-packages" not in p.lower() or "stdlib" in p.lower() or "python3" in p.lower()]

from skyra_coding_service.chat_dispatch import ChatDispatcher
from skyra_coding_service.store.coding_store import CodingStore

db_path = r"{escaped_db}"
store = CodingStore(db_path)
dispatcher = ChatDispatcher(db_path, None, store_factory=lambda: CodingStore(db_path))

# Check loaded modules
loaded_jarvis = [m for m in sys.modules if "jarvis" in m.lower()]
assert not loaded_jarvis, f"Unexpected jarvis modules loaded: {{loaded_jarvis}}"
print("SUBPROCESS_STANDALONE_OK")
"""
        result = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(result.returncode, 0, f"Subprocess failed:\nSTDOUT: {result.stdout}\nSTDERR: {result.stderr}")
        self.assertIn("SUBPROCESS_STANDALONE_OK", result.stdout)

    # =========================================================================
    # 11. Edge Invariants: Unobserved Restarts, HTTP Routing & Production Guard
    # =========================================================================

    def test_dispatcher_restart_with_generating_turn_is_unobserved_and_not_replayed(self):
        """A turn left in generating state from a prior crashed process is marked 'unobserved' and never replayed."""
        turn = self.create_turn("crashed-turn")
        with closing(self.store_factory()) as store:
            store.start_model_turn(self.actor, turn)

        # New dispatcher instance simulating service restart
        new_dispatcher = self.create_dispatcher()
        status = new_dispatcher.status(self.actor, turn)
        self.assertEqual(status["state"], "generating")
        self.assertEqual(status["scheduling"], "unobserved")

        # Starting this unobserved turn does not re-dispatch to executor
        started_status = new_dispatcher.start(self.actor, turn)
        self.assertEqual(started_status["scheduling"], "unobserved")
        self.assertEqual(self.runtime.invocations, [])

        # Can be stopped cleanly
        stopped_status = new_dispatcher.stop(self.actor, turn)
        self.assertEqual(stopped_status["state"], "interrupted")

    def test_fastapi_http_routes_with_coding_store(self):
        """FastAPI route installation with store_factory correctly routes /start, /dispatch, /stop, and /response-status."""
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from types import SimpleNamespace
        from skyra_coding_service.chat_dispatch import install_chat_dispatch

        app = FastAPI()

        @app.middleware("http")
        async def mock_auth_middleware(request, call_next):
            # Inject trusted controller principal
            request.state.principal = SimpleNamespace(actor="owner", role="controller")
            return await call_next(request)

        dispatcher = install_chat_dispatch(
            app, self.db_path, self.runtime, store_factory=self.store_factory
        )
        self.dispatchers.append(dispatcher)

        turn = self.create_turn("http-turn")
        url = f"/v1/model-turns/{turn}"

        with TestClient(app) as client:
            # 1. Start turn via HTTP
            res_start = client.post(f"{url}/start")
            self.assertEqual(res_start.status_code, 200)
            self.assertIn(res_start.json()["state"], {"planned", "generating", "completed"})

            # 2. Get status via HTTP
            res_status = client.get(f"{url}/dispatch")
            self.assertEqual(res_status.status_code, 200)
            self.assertEqual(res_status.json()["turn_id"], turn)

            # Wait for turn completion
            self.wait_turn_state(turn, "completed")

            # 3. Query response history via HTTP
            with closing(self.store_factory()) as store:
                turn_data = store.get_model_turn(self.actor, turn)
                user_msg = turn_data["user_message"]
                conv = turn_data["conversation"]

            res_hist = client.post(
                f"/v1/conversations/{conv}/response-status",
                json={"message_ids": [user_msg]},
            )
            self.assertEqual(res_hist.status_code, 200)
            items = res_hist.json()["items"]
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["turn_id"], turn)
            self.assertEqual(items[0]["state"], "completed")

    def test_no_production_files_created_and_zero_dual_writes(self):
        """Verifies that no core.sqlite3 or coding.sqlite3 exist in workspace and only temporary db is mutated."""
        workspace_core = Path("core.sqlite3")
        workspace_coding = Path("coding.sqlite3")
        self.assertFalse(workspace_core.exists(), "core.sqlite3 must not be created in workspace root")
        self.assertFalse(workspace_coding.exists(), "coding.sqlite3 must not be created in workspace root")

        # Verify only test_dispatch.sqlite3 was written to in temp directory
        temp_files = {p.name for p in self.root.iterdir() if p.exists()}
        self.assertTrue(any("test_dispatch.sqlite3" in name for name in temp_files))
        self.assertFalse(any("core.sqlite3" in name for name in temp_files))


if __name__ == "__main__":
    unittest.main()
