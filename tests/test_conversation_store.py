"""Isolated unit and integration tests for conversation and message contracts on CodingStore.

Verifies:
1. Authorized conversation creation, ID format, and project-binding lookup.
2. Unauthorized conversation creation and cross-owner boundaries.
3. Message append with allowed roles ('user', 'assistant', 'tool') and validation.
4. Request-level idempotency: identical replay returns existing ID without new event.
5. Conflicting request ID reuse raises local Conflict.
6. Conversation-scoped request IDs: same request ID in different conversations does not conflict.
7. Cursor-based message pagination and stable message IDs.
8. Cross-owner read and write barriers (fail-closed local Denied).
9. Transaction rollback preserves state and prevents orphan events.
10. Event and transcript consistency (monotonic events, no duplicate events on replay).
11. Structured tool-message content preservation (exact JSON byte-for-byte fidelity).
12. Interaction with chat presentation metadata (auto-title, message_count, recent activity ordering).
13. ConversationCodingDispatcher integration with CodingStore (submit, lookup, status, withdraw).
14. Isolated execution with disposable SQLite databases; zero production database access.
"""
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from skyra_coding_service.canonical import canonical_encode, canonical_checksum
from skyra_coding_service.conversation import ConversationCodingDispatcher
from skyra_coding_service.errors import Conflict as LocalConflict, Denied as LocalDenied
from skyra_coding_service.store import CodingStore, SCHEMA_VERSION

Caller = namedtuple("Caller", ["actor", "role", "token_sha256"])


class TestDelegationService:
    """Minimal test delegation service simulating the engine bridge for ConversationCodingDispatcher."""

    def __init__(self, denied=LocalDenied, conflict=LocalConflict):
        self.denied = denied
        self.conflict = conflict
        self.jobs = {}
        self.connections = {}

    def register_connection(self, connection_id, project, delegate_hash, delegate_role):
        self.connections[connection_id] = {
            "id": connection_id,
            "project": project,
            "delegate": delegate_hash,
            "delegate_role": delegate_role,
        }

    def _row(self, core, caller, connection_id):
        if connection_id not in self.connections:
            raise self.denied("Connection unavailable")
        row = self.connections[connection_id]
        return row

    def submit(self, core, caller, connection, goal, conversation, request_id):
        task_id = "task-" + hashlib.sha256(request_id.encode()).hexdigest()[:12]
        task = {
            "task_id": task_id,
            "origin": "desktop" if caller.role == "controller" else "jarvis",
            "session_id": conversation,
            "state": "queued",
            "control": None,
        }
        self.jobs[request_id] = task
        self.jobs[task_id] = task
        return task

    def lookup(self, core, caller, connection, request_id):
        return self.jobs.get(request_id)

    def task(self, core, caller, task_id):
        if task_id not in self.jobs:
            raise self.denied("Task unavailable")
        return self.jobs[task_id]

    def cancel(self, core, caller, task_id):
        t = self.task(core, caller, task_id)
        t["state"] = "cancelled"
        t["control"] = "cancel"
        return t


class ConversationAndMessageStoreTests(unittest.TestCase):
    """Direct conversation and message persistence tests on CodingStore."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_conv.sqlite3"
        self.store = CodingStore(self.db_path)
        self.owner = "alice"
        self.other = "bob"
        self.project = self.store.create_project(self.owner, "Alpha Project")
        self.other_project = self.store.create_project(self.other, "Beta Project")

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def test_conversation_creation_and_lookup(self):
        # 1. Authorized conversation creation
        conv_id = self.store.create_conversation(self.owner, self.project)
        self.assertIsInstance(conv_id, str)
        self.assertEqual(len(conv_id), 32)
        self.assertTrue(re.match(r"^[0-9a-f]{32}$", conv_id))

        # 2. Project resolution via verify_conversation and conversation_project alias
        self.assertEqual(self.project, self.store.verify_conversation(self.owner, conv_id))
        self.assertEqual(self.project, self.store.conversation_project(self.owner, conv_id))

        # 3. Conversation listing
        convs = self.store.conversations(self.owner, self.project)
        self.assertEqual(1, len(convs))
        self.assertEqual(conv_id, convs[0]["id"])
        self.assertEqual(self.project, convs[0]["project"])

        # 4. Event recording
        evs = self.store.events(self.owner, self.project)
        created_ev = next(e for e in evs if e["kind"] == "conversation.created")
        self.assertEqual(conv_id, created_ev["subject"])

        # 5. Unauthorized creation (foreign project) raises LocalDenied
        with self.assertRaises(LocalDenied):
            self.store.create_conversation(self.other, self.project)

        # 6. Unauthorized lookup (foreign actor) raises LocalDenied
        with self.assertRaises(LocalDenied):
            self.store.verify_conversation(self.other, conv_id)

        # 7. Nonexistent conversation lookup raises LocalDenied
        with self.assertRaises(LocalDenied):
            self.store.verify_conversation(self.owner, "0" * 32)

    def test_message_append_roles_and_validation(self):
        conv_id = self.store.create_conversation(self.owner, self.project)

        # 1. Allowed roles: user, assistant, tool
        m_user = self.store.append_message(self.owner, conv_id, "user", "User prompt", "req-u1")
        m_asst = self.store.append_message(self.owner, conv_id, "assistant", "Model reply", "req-a1")
        m_tool = self.store.append_message(self.owner, conv_id, "tool", '{"status":"ok"}', "req-t1")

        self.assertIsInstance(m_user, int)
        self.assertIsInstance(m_asst, int)
        self.assertIsInstance(m_tool, int)
        self.assertLess(m_user, m_asst)
        self.assertLess(m_asst, m_tool)

        # 2. Invalid role rejection
        for bad_role in ["system", "admin", "delegate", "", None]:
            with self.assertRaises(ValueError):
                self.store.append_message(self.owner, conv_id, bad_role, "Content", "req-bad-role")

        # 3. Invalid content rejection (non-string)
        for bad_content in [123, None, ["list"], {"key": "val"}]:
            with self.assertRaises(ValueError):
                self.store.append_message(self.owner, conv_id, "user", bad_content, "req-bad-content")

        # 4. Invalid request_id rejection (empty, whitespace, non-string)
        for bad_req in ["", "   ", None, 456]:
            with self.assertRaises(ValueError):
                self.store.append_message(self.owner, conv_id, "user", "Valid text", bad_req)

    def test_message_idempotency_and_conflict_rejection(self):
        conv_id = self.store.create_conversation(self.owner, self.project)

        # 1. First append
        m1 = self.store.append_message(self.owner, conv_id, "user", "Initial message", "req-idemp")

        # 2. Identical replay returns existing message ID without new row
        m1_replay = self.store.append_message(self.owner, conv_id, "user", "Initial message", "req-idemp")
        self.assertEqual(m1, m1_replay)
        self.assertEqual(1, len(self.store.messages(self.owner, conv_id)))

        # 3. Reused request_id with different content raises LocalConflict
        with self.assertRaises(LocalConflict) as ctx:
            self.store.append_message(self.owner, conv_id, "user", "Altered content", "req-idemp")
        self.assertIn("Request ID reused with different message", str(ctx.exception))

        # 4. Reused request_id with different role raises LocalConflict
        with self.assertRaises(LocalConflict) as ctx:
            self.store.append_message(self.owner, conv_id, "assistant", "Initial message", "req-idemp")
        self.assertIn("Request ID reused with different message", str(ctx.exception))

    def test_request_id_conversation_scoping(self):
        conv1 = self.store.create_conversation(self.owner, self.project)
        conv2 = self.store.create_conversation(self.owner, self.project)

        # Same request_id used in two different conversations does NOT conflict
        m1 = self.store.append_message(self.owner, conv1, "user", "Hello Conv 1", "shared-req-id")
        m2 = self.store.append_message(self.owner, conv2, "user", "Hello Conv 2", "shared-req-id")
        self.assertNotEqual(m1, m2)

        # Each conversation has exactly its own message
        self.assertEqual("Hello Conv 1", self.store.get_message(self.owner, conv1, m1)["content"])
        self.assertEqual("Hello Conv 2", self.store.get_message(self.owner, conv2, m2)["content"])

    def test_message_ordering_and_cursor_pagination(self):
        conv_id = self.store.create_conversation(self.owner, self.project)
        ids = []
        for i in range(10):
            mid = self.store.append_message(self.owner, conv_id, "user", f"Message {i}", f"page-req-{i}")
            ids.append(mid)

        # Monotonic ordering
        self.assertEqual(ids, sorted(ids))

        # Full retrieval (default limit 200)
        msgs = self.store.messages(self.owner, conv_id)
        self.assertEqual(10, len(msgs))
        self.assertEqual(ids, [m["id"] for m in msgs])

        # Pagination with after cursor
        page1 = self.store.messages(self.owner, conv_id, after=0, limit=3)
        self.assertEqual(3, len(page1))
        self.assertEqual(ids[:3], [m["id"] for m in page1])

        page2 = self.store.messages(self.owner, conv_id, after=page1[-1]["id"], limit=3)
        self.assertEqual(3, len(page2))
        self.assertEqual(ids[3:6], [m["id"] for m in page2])

        page3 = self.store.messages(self.owner, conv_id, after=page2[-1]["id"], limit=10)
        self.assertEqual(4, len(page3))
        self.assertEqual(ids[6:], [m["id"] for m in page3])

        # Past the end
        page_empty = self.store.messages(self.owner, conv_id, after=ids[-1], limit=10)
        self.assertEqual([], page_empty)

    def test_conversation_ordering_deep_invariants(self):
        conv_id = self.store.create_conversation(self.owner, self.project)

        # 1. Structural schema verification: messages table has no 'created' column.
        # Ordering is strictly by integer primary key (id / rowid), NOT by timestamp.
        cols = [r["name"] for r in self.store.db.execute("PRAGMA table_info(messages)").fetchall()]
        self.assertEqual(["id", "conversation", "role", "content", "request_id"], cols)

        # Sequential appends produce strictly increasing integer IDs
        m1 = self.store.append_message(self.owner, conv_id, "user", "Message A", "seq-1")
        m2 = self.store.append_message(self.owner, conv_id, "user", "Message B", "seq-2")
        m3 = self.store.append_message(self.owner, conv_id, "user", "Message C", "seq-3")

        msgs_eq = self.store.messages(self.owner, conv_id, after=0, limit=10)
        self.assertEqual([m1, m2, m3], [m["id"] for m in msgs_eq])
        self.assertTrue(m1 < m2 < m3)

        # 2. Lexicographical vs Integer ordering: insert > 10 messages so ID 10 exists
        # In string ordering, '10' < '2', but in numeric ordering 2 < 10.
        conv_lex = self.store.create_conversation(self.owner, self.project)
        lex_ids = []
        for i in range(12):
            mid = self.store.append_message(self.owner, conv_lex, "user", f"Lex {i}", f"lex-req-{i}")
            lex_ids.append(mid)

        retrieved = self.store.messages(self.owner, conv_lex, after=0, limit=20)
        retrieved_ids = [m["id"] for m in retrieved]
        self.assertEqual(lex_ids, retrieved_ids)
        self.assertEqual(retrieved_ids, sorted(retrieved_ids))  # Integer numeric order
        self.assertNotEqual(sorted([str(i) for i in retrieved_ids]), [str(i) for i in retrieved_ids])

        # 3. Separate SQLite connections under WAL mode
        from skyra_coding_service.store.coding_store import CodingStore
        second_store = CodingStore(self.db_path)
        try:
            m_conn2 = second_store.append_message(self.owner, conv_lex, "assistant", "From Conn 2", "req-conn2")
            self.assertGreater(m_conn2, lex_ids[-1])
            # Immediately visible on first connection
            first_conn_msgs = self.store.messages(self.owner, conv_lex, after=lex_ids[-1], limit=10)
            self.assertEqual(1, len(first_conn_msgs))
            self.assertEqual(m_conn2, first_conn_msgs[0]["id"])
        finally:
            second_store.close()

        # 4. Event ordering vs message ordering
        evs = self.store.events(self.owner, self.project, after=0, limit=100)
        msg_appended_events = [e for e in evs if e["kind"] == "message.appended"]
        self.assertTrue(len(msg_appended_events) >= len(lex_ids) + 3)
        # Event subjects record stringified message IDs
        event_msg_ids = [int(e["subject"]) for e in msg_appended_events]
        self.assertEqual(event_msg_ids, sorted(event_msg_ids))

    def test_get_message_and_get_message_by_request_id(self):
        conv_id = self.store.create_conversation(self.owner, self.project)
        mid = self.store.append_message(self.owner, conv_id, "tool", '{"result": 42}', "req-spec-1")

        # get_message by numeric ID
        msg_by_id = self.store.get_message(self.owner, conv_id, mid)
        self.assertEqual(mid, msg_by_id["id"])
        self.assertEqual("tool", msg_by_id["role"])
        self.assertEqual('{"result": 42}', msg_by_id["content"])
        self.assertEqual("req-spec-1", msg_by_id["request_id"])

        # get_message_by_request_id
        msg_by_req = self.store.get_message_by_request_id(self.owner, conv_id, "req-spec-1")
        self.assertEqual(msg_by_id, msg_by_req)

        # Nonexistent message lookups
        with self.assertRaises(LocalDenied):
            self.store.get_message(self.owner, conv_id, 999999)
        self.assertIsNone(self.store.get_message_by_request_id(self.owner, conv_id, "nonexistent-req"))

    def test_cross_owner_security_barriers(self):
        conv_alice = self.store.create_conversation(self.owner, self.project)
        mid = self.store.append_message(self.owner, conv_alice, "user", "Alice Secret", "req-sec-1")

        # Bob cannot read Alice's messages
        with self.assertRaises(LocalDenied):
            self.store.messages(self.other, conv_alice)

        with self.assertRaises(LocalDenied):
            self.store.get_message(self.other, conv_alice, mid)

        with self.assertRaises(LocalDenied):
            self.store.get_message_by_request_id(self.other, conv_alice, "req-sec-1")

        # Bob cannot write into Alice's conversation
        with self.assertRaises(LocalDenied):
            self.store.append_message(self.other, conv_alice, "user", "Intrusion", "req-intrude")

        # Bob cannot resolve Alice's conversation project
        with self.assertRaises(LocalDenied):
            self.store.verify_conversation(self.other, conv_alice)

    def test_transaction_rollback_and_event_consistency(self):
        conv_id = self.store.create_conversation(self.owner, self.project)
        initial_events = len(self.store.events(self.owner, self.project))

        # Failed transaction rolls back message and produces zero orphan events
        try:
            with self.store.transaction():
                self.store.append_message(self.owner, conv_id, "user", "Will abort", "tx-abort-1")
                raise RuntimeError("Simulated failure inside transaction")
        except RuntimeError:
            pass

        self.assertEqual([], self.store.messages(self.owner, conv_id))
        self.assertEqual(initial_events, len(self.store.events(self.owner, self.project)))

        # Successful append produces exactly one message.appended event
        mid = self.store.append_message(self.owner, conv_id, "user", "Committed", "tx-ok-1")
        events_after = self.store.events(self.owner, self.project)
        self.assertEqual(initial_events + 1, len(events_after))
        appended_ev = events_after[-1]
        self.assertEqual("message.appended", appended_ev["kind"])
        self.assertEqual(str(mid), appended_ev["subject"])

        # Identical replay does NOT create an extra event
        self.store.append_message(self.owner, conv_id, "user", "Committed", "tx-ok-1")
        self.assertEqual(initial_events + 1, len(self.store.events(self.owner, self.project)))

    def test_structured_tool_message_byte_preservation(self):
        conv_id = self.store.create_conversation(self.owner, self.project)

        # Structured goal execution receipt
        goal_receipt = {
            "schema_version": 1,
            "kind": "goal.verification_receipt",
            "goal_id": "goal-8a9b0c1d2e3f",
            "run_id": "run-4f5e6d7c8b9a",
            "checksum": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            "evidence": {
                "tests_passed": 42,
                "exit_code": 0,
                "files_modified": ["src/main.py", "tests/test_main.py"],
            },
        }
        encoded_content = canonical_encode(goal_receipt)
        expected_digest = canonical_checksum(encoded_content)

        mid = self.store.append_message(self.owner, conv_id, "tool", encoded_content, "req-goal-receipt")
        stored = self.store.get_message(self.owner, conv_id, mid)

        # Byte-for-byte and hash-for-hash identical
        self.assertEqual(encoded_content, stored["content"])
        self.assertEqual(expected_digest, canonical_checksum(stored["content"]))
        self.assertEqual(goal_receipt, json.loads(stored["content"]))

    def test_interaction_with_chat_presentation_metadata(self):
        from skyra_coding_service import chats

        conv_id = self.store.create_conversation(self.owner, self.project)

        # Initial chat state: New chat, 0 messages
        info_before = chats.info(self.store, self.owner, self.project, conv_id)["chat"]
        self.assertEqual("New chat", info_before["title"])
        self.assertEqual(0, info_before["message_count"])

        # Append first user message: triggers automatic title derivation
        self.store.append_message(self.owner, conv_id, "user", "Implement OAuth2 Flow", "m-first")

        info_after = chats.info(self.store, self.owner, self.project, conv_id)["chat"]
        self.assertEqual("Implement OAuth2 Flow", info_after["title"])
        self.assertFalse(info_after["custom_title"])
        self.assertEqual(1, info_after["message_count"])

        # Catalog activity ordering: conversation with newly appended message bumps to top
        older_conv = self.store.create_conversation(self.owner, self.project)
        self.store.append_message(self.owner, older_conv, "user", "Older Conversation", "m-old")

        # Now append message to first conv -> becomes most recently active
        self.store.append_message(self.owner, conv_id, "user", "Follow-up question", "m-second")
        cat = chats.catalog(self.store, self.owner, self.project)["chats"]
        self.assertEqual([conv_id, older_conv], [c["id"] for c in cat])

    def test_concurrent_message_appends_under_wal(self):
        conv_id = self.store.create_conversation(self.owner, self.project)

        def worker(idx):
            store = CodingStore(self.db_path)
            try:
                return store.append_message(self.owner, conv_id, "user", f"Concurrent Msg {idx}", f"conc-req-{idx}")
            finally:
                store.close()

        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(worker, i) for i in range(20)]
            mids = [f.result() for f in futures]

        self.assertEqual(20, len(mids))
        self.assertEqual(20, len(set(mids)))
        all_msgs = self.store.messages(self.owner, conv_id, limit=100)
        self.assertEqual(20, len(all_msgs))


class ConversationCodingDispatcherIntegrationTests(unittest.TestCase):
    """Integration tests verifying ConversationCodingDispatcher using CodingStore."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_dispatcher.sqlite3"
        self.store = CodingStore(self.db_path)
        self.service = TestDelegationService(denied=LocalDenied, conflict=LocalConflict)
        self.dispatcher = ConversationCodingDispatcher(self.service)

        self.owner = "alice"
        self.project = self.store.create_project(self.owner, "Workbench Project")
        self.session = self.store.create_conversation(self.owner, self.project)

        # Set up a test connection
        self.connection_id = "conn-1"
        self.token_hash = hashlib.sha256(b"owner-secret").hexdigest()
        self.service.register_connection(
            self.connection_id,
            self.project,
            self.token_hash,
            "controller",
        )
        self.controller_caller = Caller(actor=self.owner, role="controller", token_sha256=self.token_hash)
        self.delegate_caller = Caller(actor=self.owner, role="delegate", token_sha256=self.token_hash)

    def tearDown(self):
        self.store.close()
        self.temp_dir.cleanup()

    def test_controller_submit_creates_user_request_and_tool_receipt(self):
        receipt = self.dispatcher.submit(
            self.store,
            self.controller_caller,
            self.session,
            self.connection_id,
            "Make answer return 42",
            "cmd-1",
        )

        self.assertEqual(1, receipt["schema_version"])
        self.assertEqual(self.session, receipt["conversation_id"])
        self.assertIn("task", receipt)

        # Verify messages written in CodingStore
        msgs = self.store.messages(self.owner, self.session)
        self.assertEqual(2, len(msgs))

        # Controller submit -> role is 'user'
        self.assertEqual("user", msgs[0]["role"])
        self.assertEqual("Make answer return 42", msgs[0]["content"])
        self.assertEqual(receipt["request_message_id"], msgs[0]["id"])

        # Receipt -> role is 'tool'
        self.assertEqual("tool", msgs[1]["role"])
        parsed_receipt = json.loads(msgs[1]["content"])
        self.assertEqual("coding.submitted", parsed_receipt["kind"])
        self.assertEqual(receipt["receipt_message_id"], msgs[1]["id"])

    def test_delegate_submit_creates_tool_request_and_does_not_impersonate_user(self):
        # Update connection for delegate role
        self.service.register_connection(
            "conn-delegate",
            self.project,
            self.token_hash,
            "delegate",
        )
        receipt = self.dispatcher.submit(
            self.store,
            self.delegate_caller,
            self.session,
            "conn-delegate",
            "Fix test suite",
            "cmd-delegate-1",
        )

        msgs = self.store.messages(self.owner, self.session)
        self.assertEqual(2, len(msgs))

        # Delegate submit -> role is 'tool' (NEVER impersonates user)
        self.assertEqual("tool", msgs[0]["role"])
        parsed_req = json.loads(msgs[0]["content"])
        self.assertEqual("coding.request", parsed_req["kind"])
        self.assertEqual("Fix test suite", parsed_req["goal"])

        self.assertEqual("tool", msgs[1]["role"])

    def test_lookup_recovers_task_and_receipt_ids(self):
        submitted = self.dispatcher.submit(
            self.store,
            self.controller_caller,
            self.session,
            self.connection_id,
            "Task to lookup",
            "cmd-lookup",
        )

        found = self.dispatcher.lookup(
            self.store,
            self.controller_caller,
            self.session,
            self.connection_id,
            "cmd-lookup",
        )
        self.assertIsNotNone(found)
        self.assertEqual(submitted["task"]["task_id"], found["task"]["task_id"])
        self.assertEqual(submitted["request_message_id"], found["request_message_id"])
        self.assertEqual(submitted["receipt_message_id"], found["receipt_message_id"])

        # Lookup of nonexistent command returns None
        self.assertIsNone(
            self.dispatcher.lookup(
                self.store,
                self.controller_caller,
                self.session,
                self.connection_id,
                "cmd-nonexistent",
            )
        )

    def test_status_records_observation_message(self):
        submitted = self.dispatcher.submit(
            self.store,
            self.controller_caller,
            self.session,
            self.connection_id,
            "Observed Task",
            "cmd-obs",
        )
        task_id = submitted["task"]["task_id"]

        status_res = self.dispatcher.status(
            self.store,
            self.controller_caller,
            self.session,
            task_id,
            cancel=False,
        )
        self.assertEqual(1, status_res["schema_version"])
        self.assertEqual(task_id, status_res["task"]["task_id"])

        # Check observation message appended in CodingStore
        obs_msg = self.store.get_message(self.owner, self.session, status_res["status_message_id"])
        self.assertEqual("tool", obs_msg["role"])
        obs_data = json.loads(obs_msg["content"])
        self.assertEqual("coding.observed", obs_data["kind"])

    def test_withdraw_unadmitted_intent_seals_and_blocks_delayed_submit(self):
        # Withdraw an intent before submission
        withdrawn = self.dispatcher.withdraw(
            self.store,
            self.controller_caller,
            self.session,
            self.connection_id,
            "cmd-withdraw-first",
        )
        self.assertTrue(withdrawn["withdrawn"])
        self.assertIsNone(withdrawn["command"])
        self.assertIsNotNone(withdrawn["message_id"])

        # Check tombstone message recorded in CodingStore
        tombstone = self.store.get_message(self.owner, self.session, withdrawn["message_id"])
        self.assertEqual("tool", tombstone["role"])
        self.assertIn("coding.withdrawn", tombstone["content"])

        # Subsequent delayed submission with same request_id is blocked with conflict
        with self.assertRaises(LocalConflict) as ctx:
            self.dispatcher.submit(
                self.store,
                self.controller_caller,
                self.session,
                self.connection_id,
                "Late submission",
                "cmd-withdraw-first",
            )
        self.assertIn("Conversation request withdrawn", str(ctx.exception))

    def test_withdraw_already_admitted_intent_returns_command_without_tombstone(self):
        # First submit
        submitted = self.dispatcher.submit(
            self.store,
            self.controller_caller,
            self.session,
            self.connection_id,
            "Admitted task",
            "cmd-admit",
        )
        msg_count_before = len(self.store.messages(self.owner, self.session))

        # Now withdraw
        result = self.dispatcher.withdraw(
            self.store,
            self.controller_caller,
            self.session,
            self.connection_id,
            "cmd-admit",
        )
        self.assertFalse(result["withdrawn"])
        self.assertEqual(submitted["task"]["task_id"], result["command"]["task"]["task_id"])

        # No tombstone message added
        self.assertEqual(msg_count_before, len(self.store.messages(self.owner, self.session)))

    def test_withdraw_credential_mismatch_denied(self):
        bad_caller = Caller(actor=self.owner, role="controller", token_sha256="wrong-hash")
        with self.assertRaises(LocalDenied) as ctx:
            self.dispatcher.withdraw(
                self.store,
                bad_caller,
                self.session,
                self.connection_id,
                "cmd-bad-cred",
            )
        self.assertIn("Credential does not match", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
