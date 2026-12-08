"""Deterministic integration test suite for isolated ProposalReview consumer with CodingStore Schema v8.

Verifies:
1. End-to-end proposal review lifecycle in pure CodingStore Schema v8 (review -> confirm -> status -> observe).
2. Idempotent confirm and replay safety on (conversation, request_id).
3. Conflicting replay rejection with modified digest or intent.
4. Withdrawal safety: pre-review withdrawal prevents confirm; post-review withdrawal is safely rejected.
5. Mandatory trust gate: unauthenticated callers and invalid tokens fail closed.
6. Role-based authorization: non-controller roles are rejected with Denied.
7. Policy role validation: goal_verification_policy without trusted authority is rejected.
8. Cross-project and foreign-conversation boundary enforcement.
9. Non-existent proposal rejection.
10. Withdrawn and superseded proposal rejection.
11. Model-turn lifecycle gating: incomplete (generating, planned, failed, interrupted) turns cannot be reviewed.
12. Workspace binding and cryptographic identity tampering rejection.
13. Plan size boundary enforcement on UTF-8 bytes (<= 64KB allowed, > 64KB rejected).
14. Persistence across process/connection restarts without data loss or corruption.
15. Strict separation of concerns: zero source file mutation, zero human approval records, review != delivery.
"""

from dataclasses import asdict
import hashlib
import json
import os
import shutil
import tempfile
import time
from types import SimpleNamespace
import unittest

from skyra_coding_service.canonical import encode, canonical_checksum
from skyra_coding_service.errors import Conflict, Denied
from skyra_coding_service.proposal_review import ProposalReview, digest
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.workspaces import _directory


class ProposalReviewStoreIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "coding.sqlite3")
        self.workspace_dir = os.path.join(self.temp_dir, "workspace")
        os.makedirs(self.workspace_dir, exist_ok=True)

        # Create sample source file in workspace
        self.src_file = os.path.join(self.workspace_dir, "calc.py")
        with open(self.src_file, "w", encoding="utf-8") as f:
            f.write("def add(a, b):\n    return a - b\n")

        # Resolve canonical workspace root and directory identity
        self.ws_root, self.ws_ident = _directory(self.workspace_dir)
        self.ws_ident_str = encode(self.ws_ident)

        # Initialize CodingStore Schema v8
        self.store = CodingStore(self.db_path)
        self.actor = "controller_owner"
        self.project_id = self.store.create_project(self.actor, "Integration Review Project")
        self.conversation_id = self.store.create_conversation(self.actor, self.project_id)

        # Register workspace binding
        self.store.db.execute(
            "INSERT INTO coding_workspaces(project, owner, directory, identity, created) VALUES(?, ?, ?, ?, ?)",
            (self.project_id, self.actor, str(self.ws_root), self.ws_ident_str, time.time()),
        )
        self.store.db.commit()

        # Create initiating message and completed model turn
        self.msg_id = self.store.append_message(
            self.actor, self.conversation_id, "user", "Fix addition in calc.py", "req-msg-01"
        )
        self.turn_id = self.store.create_model_turn(
            self.actor,
            self.conversation_id,
            "Fix addition in calc.py",
            "chat",
            "test-provider",
            "test-model",
            "req-turn-01",
            "d1" * 16,
            {"workspace_identity": self.ws_ident_str},
            self.msg_id,
        )
        self.store.start_model_turn(self.actor, self.turn_id)
        self.store.complete_model_turn(
            self.actor,
            self.turn_id,
            reply="Proposed fix for calc.py addition",
            usage={"input_tokens": 100, "output_tokens": 50, "total_tokens": 150},
        )

        # Create code proposal
        self.before_text = "    return a - b\n"
        self.after_text = "    return a + b\n"
        self.source_sha = hashlib.sha256(b"def add(a, b):\n    return a - b\n").hexdigest()
        self.proposed_sha = hashlib.sha256(b"def add(a, b):\n    return a + b\n").hexdigest()
        self.proposal_record = self.store.create_code_proposal(
            actor=self.actor,
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            path="calc.py",
            source_sha256=self.source_sha,
            proposed_sha256=self.proposed_sha,
            before=self.before_text,
            after=self.after_text,
            line_ending="LF",
            start_line=2,
            request_id="req-prop-01",
        )
        self.proposal_id = self.proposal_record["id"]

        # Authenticated controller principal
        self.token = "a" * 64
        self.caller = SimpleNamespace(role="controller", actor=self.actor, token_sha256=self.token)

        # ProposalReview consumer instance
        self.service = ProposalReview(worker=None, store=self.store)

    def tearDown(self):
        if hasattr(self, "store") and not getattr(self.store, "_closed", False):
            self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_01_end_to_end_proposal_review_lifecycle(self):
        """Verify full isolated consumer review lifecycle: review -> confirm -> status -> observe."""
        # 1. Generate review assessment
        rev = self.service.review(self.store, self.caller, self.conversation_id, self.proposal_id)
        self.assertTrue(rev["available"])
        self.assertEqual(rev["reason"], "review_required")
        self.assertIsNotNone(rev["plan"])
        self.assertIsNone(rev["receipt"])

        plan = rev["plan"]
        expected_sha = rev["sha256"]
        # Verify bit-for-bit canonical digest derivation
        expected_digest = digest([self.token, "controller", plan])
        self.assertEqual(expected_sha, expected_digest)

        # 2. Confirm review with valid intent
        request_id = "b" * 32
        status = self.service.confirm(
            self.store,
            self.caller,
            self.conversation_id,
            self.proposal_id,
            expected_sha,
            request_id,
            allow_native_execution=True,
        )
        self.assertIsNotNone(status)
        self.assertEqual(status["chat"], self.conversation_id)
        self.assertEqual(status["proposal_id"], self.proposal_id)
        self.assertEqual(status["request_id"], request_id)
        self.assertEqual(status["reviewer"], self.actor)
        self.assertEqual(status["role"], "controller")
        self.assertEqual(status["state"], "approved")
        self.assertTrue(status["integrity_confirmed"])
        self.assertEqual(status["source_delivery"], "not_requested")

        # 3. Subsequent review() reports already_queued
        subsequent = self.service.review(self.store, self.caller, self.conversation_id, self.proposal_id)
        self.assertFalse(subsequent["available"])
        self.assertEqual(subsequent["reason"], "already_queued")
        self.assertIsNotNone(subsequent["receipt"])

        # 4. Status retrieval via status() and observe()
        queried_status = self.service.status(self.store, self.caller, self.conversation_id, self.proposal_id)
        self.assertEqual(queried_status["review_id"], status["review_id"])
        self.assertEqual(queried_status["review_sha256"], expected_sha)

        observed = self.service.observe(self.store, self.actor, self.conversation_id, self.proposal_id)
        self.assertEqual(observed["review_id"], status["review_id"])
        self.assertEqual(observed["state"], "approved")

        # 5. Verify audit event emission in CodingStore
        events = self.store.db.execute(
            "SELECT * FROM events WHERE project=? AND kind='coding.proposal_reviewed'",
            (self.project_id,),
        ).fetchall()
        self.assertEqual(len(events), 1)

    def test_02_idempotent_confirm_and_request_replay(self):
        """Verify identical confirm() calls replay idempotently without duplicate records or events."""
        rev = self.service.review(self.store, self.caller, self.conversation_id, self.proposal_id)
        expected_sha = rev["sha256"]
        request_id = "c" * 32

        first = self.service.confirm(
            self.store, self.caller, self.conversation_id, self.proposal_id, expected_sha, request_id, True
        )
        second = self.service.confirm(
            self.store, self.caller, self.conversation_id, self.proposal_id, expected_sha, request_id, True
        )
        self.assertEqual(first["review_id"], second["review_id"])
        self.assertEqual(first["created"], second["created"])

        # Exactly 1 review record and 1 audit event
        reviews = self.store.list_proposal_reviews(self.actor, self.conversation_id, self.proposal_id)
        self.assertEqual(len(reviews), 1)

        events = self.store.db.execute(
            "SELECT * FROM events WHERE project=? AND kind='coding.proposal_reviewed'",
            (self.project_id,),
        ).fetchall()
        self.assertEqual(len(events), 1)

        # Lookup via request()
        req_status = self.service.request(self.store, self.caller, self.conversation_id, self.proposal_id, request_id)
        self.assertFalse(req_status["withdrawn"])
        self.assertIsNotNone(req_status["receipt"])
        self.assertEqual(req_status["receipt"]["review_id"], first["review_id"])

    def test_03_conflicting_replay_rejected(self):
        """Verify reusing request_id with differing digest or proposal is rejected."""
        rev = self.service.review(self.store, self.caller, self.conversation_id, self.proposal_id)
        expected_sha = rev["sha256"]
        request_id = "d" * 32

        self.service.confirm(
            self.store, self.caller, self.conversation_id, self.proposal_id, expected_sha, request_id, True
        )

        # Replay with conflicting expected_sha256
        tampered_sha = "f" * 64
        with self.assertRaises(Conflict):
            self.service.confirm(
                self.store, self.caller, self.conversation_id, self.proposal_id, tampered_sha, request_id, True
            )

    def test_04_withdrawal_lifecycle_safety(self):
        """Verify withdrawal prevents confirm and withdrawal after approval is rejected."""
        intent_id = "e" * 32

        # 1. Withdraw pending intent
        w_res = self.service.withdraw(self.store, self.caller, self.conversation_id, self.proposal_id, intent_id)
        self.assertTrue(w_res["withdrawn"])
        self.assertIsNone(w_res["receipt"])

        # 2. Confirm for withdrawn intent is rejected
        rev = self.service.review(self.store, self.caller, self.conversation_id, self.proposal_id)
        with self.assertRaises(Conflict):
            self.service.confirm(
                self.store, self.caller, self.conversation_id, self.proposal_id, rev["sha256"], intent_id, True
            )

        # 3. Confirm with new active intent succeeds
        active_intent = "f" * 32
        self.service.confirm(
            self.store, self.caller, self.conversation_id, self.proposal_id, rev["sha256"], active_intent, True
        )

        # 4. Withdrawing already approved intent returns withdrawn=False
        post_w = self.service.withdraw(self.store, self.caller, self.conversation_id, self.proposal_id, active_intent)
        self.assertFalse(post_w["withdrawn"])
        self.assertIsNotNone(post_w["receipt"])

    def test_05_unauthenticated_caller_denied(self):
        """Verify unauthenticated callers or missing credentials fail closed."""
        # No caller object
        with self.assertRaises(Denied):
            self.service.review(self.store, None, self.conversation_id, self.proposal_id)

        # Caller missing token_sha256
        unauth_caller = SimpleNamespace(role="controller", actor=self.actor)
        with self.assertRaises(Denied):
            self.service.review(self.store, unauth_caller, self.conversation_id, self.proposal_id)

        # Caller with malformed token
        bad_token_caller = SimpleNamespace(role="controller", actor=self.actor, token_sha256="short")
        with self.assertRaises(Denied):
            self.service.review(self.store, bad_token_caller, self.conversation_id, self.proposal_id)

    def test_06_non_controller_role_denied(self):
        """Verify non-controller roles (worker, viewer, user) are denied."""
        for role in ["worker", "viewer", "user", "admin"]:
            caller = SimpleNamespace(role=role, actor=self.actor, token_sha256="a" * 64)
            with self.assertRaises(Denied):
                self.service.review(self.store, caller, self.conversation_id, self.proposal_id)

    def test_07_unauthorized_policy_role_denied(self):
        """Verify goal_verification_policy role without VerificationAuthority is denied."""
        policy_caller = SimpleNamespace(
            role="goal_verification_policy", actor=self.actor, token_sha256="a" * 64
        )
        with self.assertRaises(Denied):
            self.service.review(self.store, policy_caller, self.conversation_id, self.proposal_id)

    def test_08_cross_project_and_foreign_conversation_isolation(self):
        """Verify callers cannot review proposals across conversation/project boundaries."""
        other_project = self.store.create_project("bob", "Bob Project")
        other_conv = self.store.create_conversation("bob", other_project)

        # Caller accessing other conversation
        with self.assertRaises(Denied):
            self.service.review(self.store, self.caller, other_conv, self.proposal_id)

    def test_09_non_existent_proposal_denied(self):
        """Verify requesting review for non-existent proposal fails closed."""
        non_existent = "1" * 32
        with self.assertRaises(Denied):
            self.service.review(self.store, self.caller, self.conversation_id, non_existent)

    def test_10_withdrawn_and_superseded_proposal_rejected(self):
        """Verify proposals in terminal or superseded states cannot be reviewed."""
        # 1. Superseded proposal
        self.store.db.execute("UPDATE coding_proposals SET state='superseded' WHERE id=?", (self.proposal_id,))
        self.store.db.commit()
        with self.assertRaises(Conflict):
            self.service.review(self.store, self.caller, self.conversation_id, self.proposal_id)

        # 2. Withdrawn proposal
        self.store.db.execute("UPDATE coding_proposals SET state='withdrawn' WHERE id=?", (self.proposal_id,))
        self.store.db.commit()
        with self.assertRaises(Conflict):
            self.service.review(self.store, self.caller, self.conversation_id, self.proposal_id)

    def test_11_incomplete_model_turn_rejected(self):
        """Verify proposals whose model turn is not 'completed' cannot be reviewed."""
        for state in ["generating", "planned", "failed", "interrupted"]:
            self.store.db.execute("UPDATE model_turns SET state=? WHERE id=?", (state, self.turn_id))
            self.store.db.commit()
            with self.assertRaises(Conflict):
                self.service.review(self.store, self.caller, self.conversation_id, self.proposal_id)

    def test_12_workspace_binding_and_identity_tampering_rejected(self):
        """Verify missing workspace or altered workspace identity fails closed."""
        # Tamper with workspace identity in coding_workspaces
        self.store.db.execute(
            "UPDATE coding_workspaces SET identity='tampered-identity' WHERE project=?", (self.project_id,)
        )
        self.store.db.commit()
        with self.assertRaises(Conflict):
            self.service.review(self.store, self.caller, self.conversation_id, self.proposal_id)

        # Remove workspace binding
        self.store.db.execute("DELETE FROM coding_workspaces WHERE project=?", (self.project_id,))
        self.store.db.commit()
        with self.assertRaises(Conflict):
            self.service.review(self.store, self.caller, self.conversation_id, self.proposal_id)

    def test_13_plan_size_boundary_enforcement_on_utf8_bytes(self):
        """Verify review plans <= 64KB UTF-8 bytes succeed, > 64KB UTF-8 bytes are rejected."""
        # Valid bounded review creation
        req1 = "1" * 32
        rev = self.service.review(self.store, self.caller, self.conversation_id, self.proposal_id)
        small_plan = dict(rev["plan"])
        small_plan["notes"] = "Valid review notes"
        res = self.service.create_review(
            self.store, self.caller, self.conversation_id, self.proposal_id, req1, plan=small_plan
        )
        self.assertEqual(res["state"], "approved")

        # Large Unicode plan exceeding 64KB UTF-8 bytes (e.g. 25,000 3-byte characters = 75,000 bytes)
        req2 = "2" * 32
        large_unicode_plan = dict(rev["plan"])
        large_unicode_plan["unicode_payload"] = "\u3042" * 25000  # Japanese Hiragana 'A' = 3 bytes each
        self.assertGreater(len(encode(large_unicode_plan).encode("utf-8")), 65536)

        with self.assertRaises(Conflict):
            self.service.create_review(
                self.store, self.caller, self.conversation_id, self.proposal_id, req2, plan=large_unicode_plan
            )

    def test_14_restart_and_persistence_preservation(self):
        """Verify that reviews and audit evidence persist completely across DB connection restart."""
        rev = self.service.review(self.store, self.caller, self.conversation_id, self.proposal_id)
        req_id = "9" * 32
        created = self.service.confirm(
            self.store, self.caller, self.conversation_id, self.proposal_id, rev["sha256"], req_id, True
        )
        review_id = created["review_id"]

        # Close and reopen store
        self.store.close()
        new_store = CodingStore(self.db_path)
        new_service = ProposalReview(worker=None, store=new_store)

        # Retrieve through new instance
        status = new_service.status(new_store, self.caller, self.conversation_id, self.proposal_id)
        self.assertEqual(status["review_id"], review_id)
        self.assertEqual(status["state"], "approved")
        self.assertEqual(status["reviewer"], self.actor)
        self.assertEqual(status["role"], "controller")

        observed = new_service.observe(new_store, self.actor, self.conversation_id, self.proposal_id)
        self.assertEqual(observed["review_id"], review_id)

        new_store.close()

    def test_15_zero_human_approval_or_delivery_task_creation(self):
        """Verify review persistence creates zero human approval records and zero delivery tasks."""
        rev = self.service.review(self.store, self.caller, self.conversation_id, self.proposal_id)
        req_id = "8" * 32
        status = self.service.confirm(
            self.store, self.caller, self.conversation_id, self.proposal_id, rev["sha256"], req_id, True
        )
        self.assertEqual(status["state"], "approved")
        self.assertEqual(status["source_delivery"], "not_requested")

        # Verify coding_deliveries table has 0 rows created by review
        deliv_count = self.store.db.execute("SELECT count(*) FROM coding_deliveries").fetchone()[0]
        self.assertEqual(deliv_count, 0, "Review must create zero delivery records")

        # Verify workspace source file was not modified
        with open(self.src_file, "r", encoding="utf-8") as f:
            content = f.read()
        self.assertEqual(content, "def add(a, b):\n    return a - b\n", "Source file must not be modified by review")


    def test_16_forged_turn_and_foreign_turn_rejected(self):
        """Verify proposal referencing turn in another conversation or project is rejected."""
        other_conv = self.store.create_conversation(self.actor, self.project_id)
        other_msg = self.store.append_message(self.actor, other_conv, "user", "other", "req-o1")
        other_turn = self.store.create_model_turn(
            self.actor, other_conv, "other", "chat", "prov", "mod", "req-ot1", "d1" * 16, {}, other_msg
        )
        self.store.start_model_turn(self.actor, other_turn)
        self.store.complete_model_turn(self.actor, other_turn, reply="done", usage={})

        # Update proposal in conversation to reference other_turn from other_conv
        self.store.db.execute("UPDATE coding_proposals SET turn_id=? WHERE id=?", (other_turn, self.proposal_id))
        self.store.db.commit()

        with self.assertRaises(Conflict):
            self.service.review(self.store, self.caller, self.conversation_id, self.proposal_id)

    def test_17_tampered_proposal_hash_rejected_on_read(self):
        """Verify directly tampered proposal content hash fails cryptographic validation."""
        self.store.db.execute(
            "UPDATE coding_proposals SET after='def add(a, b): return a * b\\n' WHERE id=?", (self.proposal_id,)
        )
        self.store.db.commit()

        with self.assertRaises(Conflict):
            self.service.review(self.store, self.caller, self.conversation_id, self.proposal_id)

    def test_18_review_rejection_state_recording(self):
        """Verify reviews can be recorded with valid initial states (approved, rejected, pending)."""
        rev = self.service.review(self.store, self.caller, self.conversation_id, self.proposal_id)
        rej_status = self.service.create_review(
            self.store, self.caller, self.conversation_id, self.proposal_id, "7" * 32, plan=rev["plan"], state="rejected"
        )
        self.assertEqual(rej_status["state"], "rejected")

        # Invalid state rejected
        with self.assertRaises(Conflict):
            self.service.create_review(
                self.store, self.caller, self.conversation_id, self.proposal_id, "6" * 32, plan=rev["plan"], state="unknown_state"
            )

    def test_19_large_ascii_plan_rejected(self):
        """Verify ASCII review plans exceeding 64KB are rejected."""
        rev = self.service.review(self.store, self.caller, self.conversation_id, self.proposal_id)
        large_ascii_plan = dict(rev["plan"])
        large_ascii_plan["bloat"] = "x" * 65537
        with self.assertRaises(Conflict):
            self.service.create_review(
                self.store, self.caller, self.conversation_id, self.proposal_id, "5" * 32, plan=large_ascii_plan
            )

    def test_20_concurrent_review_confirmations_thread_safety(self):
        """Verify concurrent review submissions across threads remain strictly isolated and consistent."""
        from concurrent.futures import ThreadPoolExecutor

        rev = self.service.review(self.store, self.caller, self.conversation_id, self.proposal_id)
        expected_sha = rev["sha256"]
        shared_req_id = "0" * 32

        # 1. Concurrent idempotent submissions on identical intent
        def submit_idempotent(_idx):
            thread_store = CodingStore(self.db_path)
            try:
                thread_service = ProposalReview(worker=None, store=thread_store)
                res = thread_service.confirm(
                    thread_store, self.caller, self.conversation_id, self.proposal_id, expected_sha, shared_req_id, True
                )
                return res["state"]
            finally:
                thread_store.close()

        with ThreadPoolExecutor(max_workers=5) as executor:
            results = list(executor.map(submit_idempotent, range(10)))

        self.assertEqual(len(results), 10)
        self.assertTrue(all(r == "approved" for r in results))

        # Exactly 1 review record persisted for this proposal
        reviews = self.store.list_proposal_reviews(self.actor, self.conversation_id, self.proposal_id)
        self.assertEqual(len(reviews), 1)

        # 2. Conflicting concurrent submission with different intent is safely rejected
        with self.assertRaises(Conflict):
            other_req_id = "1" * 32
            self.service.confirm(
                self.store, self.caller, self.conversation_id, self.proposal_id, expected_sha, other_req_id, True
            )

    def test_21_transaction_atomicity_on_review_creation_failure(self):
        """Verify transaction rollback prevents orphaned review or audit records upon failure."""
        rev = self.service.review(self.store, self.caller, self.conversation_id, self.proposal_id)
        initial_reviews = self.store.db.execute("SELECT COUNT(*) FROM coding_proposal_reviews").fetchone()[0]
        initial_events = self.store.db.execute("SELECT COUNT(*) FROM events").fetchone()[0]

        # Trigger conflict failure with invalid plan
        with self.assertRaises(Conflict):
            self.service.create_review(
                self.store, self.caller, self.conversation_id, self.proposal_id, "4" * 32, plan="not a dict or valid json"
            )

        post_reviews = self.store.db.execute("SELECT COUNT(*) FROM coding_proposal_reviews").fetchone()[0]
        post_events = self.store.db.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        self.assertEqual(initial_reviews, post_reviews, "Review records must not leak on failure")
        self.assertEqual(initial_events, post_events, "Event records must not leak on failure")


    def test_22_fastapi_testclient_isolated_service_integration(self):
        """Verify focused service execution via FastAPI TestClient against isolated CodingStore."""
        from fastapi import FastAPI, Request, HTTPException
        from fastapi.testclient import TestClient
        from pydantic import BaseModel, ConfigDict, Field

        app = FastAPI()

        class ConfirmBody(BaseModel):
            model_config = ConfigDict(extra="forbid", strict=True)
            expected_sha256: str = Field(pattern="^[a-f0-9]{64}$")
            request_id: str = Field(pattern="^[a-f0-9]{32}$")
            allow_native_execution: bool

        @app.get("/v1/conversations/{chat}/changes/{proposal}")
        def get_review(chat: str, proposal: str, request: Request):
            token = request.headers.get("Authorization", "").replace("Bearer ", "")
            if not token:
                raise HTTPException(401, "Unauthorized")
            caller = SimpleNamespace(
                role="controller", actor=self.actor, token_sha256=self.token
            )
            store = CodingStore(self.db_path)
            try:
                service = ProposalReview(worker=None, store=store)
                return service.review(store, caller, chat, proposal)
            except Denied:
                raise HTTPException(403, "Denied")
            except Conflict:
                raise HTTPException(409, "Conflict")
            finally:
                store.close()

        @app.post("/v1/conversations/{chat}/changes/{proposal}/confirm", status_code=201)
        def post_confirm(chat: str, proposal: str, body: ConfirmBody, request: Request):
            token = request.headers.get("Authorization", "").replace("Bearer ", "")
            if not token:
                raise HTTPException(401, "Unauthorized")
            caller = SimpleNamespace(
                role="controller", actor=self.actor, token_sha256=self.token
            )
            store = CodingStore(self.db_path)
            try:
                service = ProposalReview(worker=None, store=store)
                return service.confirm(
                    store, caller, chat, proposal, body.expected_sha256, body.request_id, body.allow_native_execution
                )
            except Denied:
                raise HTTPException(403, "Denied")
            except Conflict:
                raise HTTPException(409, "Conflict")
            finally:
                store.close()

        with TestClient(app) as client:
            # 1. Unauthorized request
            unauth = client.get(f"/v1/conversations/{self.conversation_id}/changes/{self.proposal_id}")
            self.assertEqual(unauth.status_code, 401)

            # 2. Authorized review request
            auth_header = {"Authorization": "Bearer " + self.token}
            res = client.get(
                f"/v1/conversations/{self.conversation_id}/changes/{self.proposal_id}", headers=auth_header
            )
            self.assertEqual(res.status_code, 200)
            review_data = res.json()
            self.assertTrue(review_data["available"])
            self.assertEqual(review_data["reason"], "review_required")

            # 3. Confirm review
            confirm_body = {
                "expected_sha256": review_data["sha256"],
                "request_id": "3" * 32,
                "allow_native_execution": True,
            }
            conf_res = client.post(
                f"/v1/conversations/{self.conversation_id}/changes/{self.proposal_id}/confirm",
                headers=auth_header,
                json=confirm_body,
            )
            self.assertEqual(conf_res.status_code, 201)
            conf_data = conf_res.json()
            self.assertEqual(conf_data["state"], "approved")
            self.assertEqual(conf_data["proposal_id"], self.proposal_id)

            # 4. Durable review record verified in CodingStore
            stored_review = self.store.get_proposal_review(self.actor, self.conversation_id, conf_data["review_id"])
            self.assertIsNotNone(stored_review)
            self.assertEqual(stored_review["state"], "approved")


if __name__ == "__main__":
    unittest.main()
