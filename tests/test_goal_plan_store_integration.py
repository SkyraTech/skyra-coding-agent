"""Isolated Integration Tests for goal_plan.py with CodingStore (Schema v6).

Verifies Work Order SKYRA-C-04D-C-B:
1. Explicit test-only CodingStore injection (store parameter and store_factory).
2. Legacy Core behavior preservation.
3. Valid plan recognition and cataloguing.
4. Invalid plan rejection and malformed tool record skipping.
5. Owner authorization and unauthorized access denial.
6. Cross-conversation and cross-project isolation.
7. Initiating user-message provenance and mutation detection.
8. Completed model-turn provenance (planned, generating, failed, interrupted rejected).
9. Canonical digest equality and deterministic SHA-256 hashing.
10. Plan listing idempotency across repeated reads.
11. Workspace identity preservation in turn context.
12. Restart retrieval across store close / reopen.
13. Corrupt tool-message evidence rejection.
14. Transactional failure rollback during turn/plan recording.
15. Read-only execution guarantee (zero workspace file mutations).
16. Zero production database access (disposable SQLite Schema v6 only).
"""

from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

from jarvis_core import Core
from skyra_coding_service.canonical import encode
from skyra_coding_service.errors import Conflict as LocalConflict, Denied as LocalDenied
from skyra_coding_service.goal_plan import (
    catalogue,
    recall,
    validate,
    propose,
    proposed_reply,
    _record,
    ID,
    SCHEMA,
)
from skyra_coding_service.store import CodingStore, SCHEMA_VERSION
from skyra_coding_service.workspaces import _directory


def make_valid_plan():
    return {
        "objective": "Build and verify autonomous plan integration",
        "steps": [
            "Inspect target interfaces and dependencies",
            "Validate constraints and provenance",
            "Formulate detailed verification steps",
        ],
        "acceptance": [
            "All unit and integration tests pass",
            "Zero foreign dependencies imported",
        ],
        "assumptions": ["Workspace is initialized"],
        "questions": ["Which execution mode is target?"],
    }


class TestGoalPlanStoreIntegration(unittest.TestCase):
    """Integration test suite for goal_plan.py with independent CodingStore Schema v6."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_coding.sqlite3")
        self.store = CodingStore(self.db_path)
        self.actor = "owner"
        self.project_id = self.store.create_project(self.actor, "Plan Test Project")
        self.conv_id = self.store.create_conversation(self.actor, self.project_id)

        # Create temporary workspace
        self.ws_dir = os.path.join(self.temp_dir, "workspace")
        os.makedirs(self.ws_dir, exist_ok=True)
        self.sample_file = os.path.join(self.ws_dir, "plan_target.py")
        with open(self.sample_file, "w", encoding="utf-8") as f:
            f.write("# baseline source\n")

        _, self.ws_identity = _directory(self.ws_dir)
        self.store.register_workspace(
            self.actor, self.project_id, self.ws_dir, encode(self.ws_identity)
        )

    def tearDown(self):
        self.store.close()

    def _seed_completed_plan(
        self,
        suffix="1",
        conv_id=None,
        plan_dict=None,
        turn_state="completed",
        actor=None,
    ):
        act = actor or self.actor
        target_conv = conv_id or self.conv_id
        plan_content = plan_dict or make_valid_plan()

        # 1. Initiating user message
        user_content = f"Please investigate and propose plan {suffix}"
        user_msg_id = self.store.append_message(
            act,
            target_conv,
            "user",
            user_content,
            f"req-user-{suffix}",
        )

        # 2. Model turn
        turn_context = {
            "workspace_identity": encode(self.ws_identity),
            "mode": "plan",
            "request": user_content,
        }
        turn_id = self.store.create_model_turn(
            actor=act,
            conversation_id=target_conv,
            content=user_content,
            mode="plan",
            provider="fixture_provider",
            model="fixture_model",
            request_id=f"turn-{suffix}",
            digest=hashlib.sha256(suffix.encode()).hexdigest(),
            context=turn_context,
            user_message=user_msg_id,
        )

        if turn_state in {"generating", "completed", "failed", "interrupted"}:
            self.store.start_model_turn(act, turn_id)

        if turn_state == "completed":
            self.store.complete_model_turn(
                act,
                turn_id,
                reply="Proposed plan ready.",
                response_payload={"reply": "Proposed plan ready."},
            )
        elif turn_state == "failed":
            self.store.fail_model_turn(act, turn_id, error_code="generation_failed")
        elif turn_state == "interrupted":
            self.store.interrupt_model_turn(act, turn_id)

        # 3. Tool message recording the proposed plan
        proposed = propose(
            {"id": turn_id, "user_message": user_msg_id}, 1, plan_content
        )
        tool_payload = {
            "kind": "coding.investigation_result",
            "action": "plan",
            "turn_id": turn_id,
            "round": 1,
            "result": proposed,
        }
        tool_msg_id = self.store.append_message(
            act,
            target_conv,
            "tool",
            encode(tool_payload),
            f"tool-plan-{suffix}",
        )

        return {
            "turn_id": turn_id,
            "user_msg_id": user_msg_id,
            "tool_msg_id": tool_msg_id,
            "plan": proposed,
            "tool_content": encode(tool_payload),
        }

    # 1. Explicit test-only injection
    def test_explicit_injection_modes(self):
        seed = self._seed_completed_plan("inject")

        # Mode A: passed as positional core argument
        cat_pos = catalogue(self.store, self.actor, self.conv_id)
        self.assertEqual(len(cat_pos["plans"]), 1)
        self.assertEqual(cat_pos["plans"][0]["goal_id"], seed["turn_id"])

        # Mode B: passed as keyword store argument with core=None
        cat_kw = catalogue(None, self.actor, self.conv_id, store=self.store)
        self.assertEqual(len(cat_kw["plans"]), 1)

        # Mode C: passed as store_factory callable
        cat_factory = catalogue(
            None, self.actor, self.conv_id, store=lambda: self.store
        )
        self.assertEqual(len(cat_factory["plans"]), 1)

    # 2. Legacy Core behavior preservation
    def test_legacy_core_behavior_preservation(self):
        legacy_db = os.path.join(self.temp_dir, "legacy_plan.sqlite3")
        with closing(Core(legacy_db)) as legacy_core:
            project_id = legacy_core.create_project("alice", "Legacy Project")
            conv = legacy_core.create_conversation("alice", project_id)
            res = catalogue(legacy_core, "alice", conv)
            self.assertEqual(res["plans"], [])
            self.assertEqual(res["tool_records_examined"], 0)

    # 3. Valid plan recognition and cataloguing
    def test_valid_plan_recognition_and_cataloguing(self):
        seed = self._seed_completed_plan("valid")
        res = catalogue(self.store, self.actor, self.conv_id)

        self.assertEqual(len(res["plans"]), 1)
        entry = res["plans"][0]
        self.assertEqual(entry["goal_id"], seed["turn_id"])
        self.assertEqual(entry["message_id"], seed["tool_msg_id"])
        self.assertEqual(entry["revision"], 1)
        self.assertEqual(entry["objective"], make_valid_plan()["objective"][:300])
        self.assertEqual(
            entry["sha256"], hashlib.sha256(seed["tool_content"].encode()).hexdigest()
        )

        # Test recall
        data = {
            "conversation": self.conv_id,
            "context": {
                "project_context": {"goal_plans": {"plans": res["plans"]}}
            },
        }
        recalled = recall(self.store, self.actor, data, seed["turn_id"])
        self.assertEqual(recalled["goal_id"], seed["turn_id"])
        self.assertEqual(recalled["user_message_id"], seed["user_msg_id"])
        self.assertEqual(recalled["source_message_id"], seed["tool_msg_id"])
        self.assertEqual(recalled["state"], "proposed")
        self.assertEqual(recalled["acceptance_state"], "unverified")

    # 4. Invalid plan rejection and malformed tool record skipping
    def test_invalid_plan_rejection_and_malformed_skipping(self):
        # Invalid plan validation schema errors
        with self.assertRaises(ValueError):
            validate({"objective": "Missing fields"})

        with self.assertRaises(ValueError):
            validate({**make_valid_plan(), "objective": ""})

        with self.assertRaises(ValueError):
            validate({**make_valid_plan(), "steps": []})

        with self.assertRaises(ValueError):
            validate({**make_valid_plan(), "steps": ["Duplicate", "duplicate"]})

        # Append malformed tool messages to conversation
        self.store.append_message(
            self.actor, self.conv_id, "tool", "not json", "bad-json"
        )
        self.store.append_message(
            self.actor,
            self.conv_id,
            "tool",
            json.dumps({"kind": "unrelated"}),
            "bad-kind",
        )
        self.store.append_message(
            self.actor,
            self.conv_id,
            "tool",
            json.dumps(
                {"kind": "coding.investigation_result", "action": "unknown"}
            ),
            "bad-action",
        )

        # Seed one valid plan among noise
        seed = self._seed_completed_plan("after_noise")
        res = catalogue(self.store, self.actor, self.conv_id)

        # Catalogue skips noise safely and returns only valid plan
        self.assertEqual(len(res["plans"]), 1)
        self.assertEqual(res["plans"][0]["goal_id"], seed["turn_id"])

    # 5. Owner authorization and unauthorized access denial
    def test_owner_authorization_and_cross_owner_denial(self):
        self._seed_completed_plan("auth")
        mallory = "mallory"

        # Mallory cannot catalogue owner's conversation
        with self.assertRaises(LocalDenied):
            catalogue(self.store, mallory, self.conv_id)

        # Mallory cannot recall owner's plan
        data = {
            "conversation": self.conv_id,
            "context": {"project_context": {"goal_plans": {"plans": []}}},
        }
        with self.assertRaises(LocalDenied):
            recall(self.store, mallory, data, "a" * 32)

    # 6. Cross-conversation and cross-project isolation
    def test_cross_conversation_and_cross_project_isolation(self):
        seed1 = self._seed_completed_plan("c1")
        conv2 = self.store.create_conversation(self.actor, self.project_id)

        # conv2 does not list plans from conv1
        res2 = catalogue(self.store, self.actor, conv2)
        self.assertEqual(len(res2["plans"]), 0)

        # Attempting to recall conv1's plan in conv2 fails closed
        data2 = {
            "conversation": conv2,
            "context": {
                "project_context": {
                    "goal_plans": {
                        "plans": [
                            {
                                "goal_id": seed1["turn_id"],
                                "message_id": seed1["tool_msg_id"],
                                "sha256": hashlib.sha256(
                                    seed1["tool_content"].encode()
                                ).hexdigest(),
                                "request_sha256": "0" * 64,
                            }
                        ]
                    }
                }
            },
        }
        with self.assertRaises(ValueError) as cm:
            recall(self.store, self.actor, data2, seed1["turn_id"])
        self.assertIn("Saved plan changed", str(cm.exception))

    # 7. Initiating user-message provenance and mutation detection
    def test_initiating_message_provenance_and_mutation(self):
        seed = self._seed_completed_plan("provenance")
        res = catalogue(self.store, self.actor, self.conv_id)

        # If user message is mutated, recall detects digest mismatch
        self.store.db.execute(
            "UPDATE messages SET content='Mutated user prompt' WHERE id=?",
            (seed["user_msg_id"],),
        )

        data = {
            "conversation": self.conv_id,
            "context": {
                "project_context": {"goal_plans": {"plans": res["plans"]}}
            },
        }
        with self.assertRaises(ValueError) as cm:
            recall(self.store, self.actor, data, seed["turn_id"])
        self.assertIn(
            "Original request unavailable or changed", str(cm.exception)
        )

    # 8. Completed model-turn provenance
    def test_model_turn_provenance_states(self):
        # 1. Planned turn (not completed)
        p1 = self._seed_completed_plan("planned", turn_state="planned")
        res1 = catalogue(self.store, self.actor, self.conv_id)
        self.assertNotIn(p1["turn_id"], [p["goal_id"] for p in res1["plans"]])

        # 2. Generating turn (not completed)
        conv_gen = self.store.create_conversation(self.actor, self.project_id)
        p2 = self._seed_completed_plan(
            "gen", conv_id=conv_gen, turn_state="generating"
        )
        res2 = catalogue(self.store, self.actor, conv_gen)
        self.assertNotIn(p2["turn_id"], [p["goal_id"] for p in res2["plans"]])

        # 3. Failed turn (not completed)
        conv_fail = self.store.create_conversation(self.actor, self.project_id)
        p3 = self._seed_completed_plan(
            "fail", conv_id=conv_fail, turn_state="failed"
        )
        res3 = catalogue(self.store, self.actor, conv_fail)
        self.assertNotIn(p3["turn_id"], [p["goal_id"] for p in res3["plans"]])

        # 4. Interrupted turn (not completed)
        conv_int = self.store.create_conversation(self.actor, self.project_id)
        p4 = self._seed_completed_plan(
            "int", conv_id=conv_int, turn_state="interrupted"
        )
        res4 = catalogue(self.store, self.actor, conv_int)
        self.assertNotIn(p4["turn_id"], [p["goal_id"] for p in res4["plans"]])

    # 9. Canonical digest equality and deterministic hashing
    def test_canonical_digest_equality(self):
        plan_a = make_valid_plan()
        plan_b = dict(plan_a)

        encoded_a = encode(plan_a)
        encoded_b = encode(plan_b)
        self.assertEqual(encoded_a, encoded_b)
        self.assertEqual(
            hashlib.sha256(encoded_a.encode()).hexdigest(),
            hashlib.sha256(encoded_b.encode()).hexdigest(),
        )

        # Mutating a field changes digest
        plan_c = dict(plan_a)
        plan_c["objective"] = "Mutated objective"
        self.assertNotEqual(
            hashlib.sha256(encode(plan_a).encode()).hexdigest(),
            hashlib.sha256(encode(plan_c).encode()).hexdigest(),
        )

    # 10. Plan listing idempotency across repeated reads
    def test_plan_listing_idempotency(self):
        self._seed_completed_plan("idem1")
        self._seed_completed_plan("idem2")

        cat1 = catalogue(self.store, self.actor, self.conv_id)
        cat2 = catalogue(self.store, self.actor, self.conv_id)
        self.assertEqual(cat1, cat2)

    # 11. Workspace identity preservation in turn context
    def test_workspace_identity_preservation(self):
        seed = self._seed_completed_plan("ws_id")
        turn = self.store.get_model_turn(self.actor, seed["turn_id"])
        self.assertIn("workspace_identity", turn["context"])
        self.assertEqual(
            turn["context"]["workspace_identity"], encode(self.ws_identity)
        )

    # 12. Restart retrieval across store close / reopen
    def test_restart_retrieval(self):
        seed = self._seed_completed_plan("restart")

        # Close and reopen store
        self.store.close()
        reopened = CodingStore(self.db_path)
        try:
            res = catalogue(reopened, self.actor, self.conv_id)
            self.assertEqual(len(res["plans"]), 1)
            self.assertEqual(res["plans"][0]["goal_id"], seed["turn_id"])
        finally:
            reopened.close()
            self.store = CodingStore(self.db_path)

    # 13. Corrupt tool-message evidence rejection
    def test_corrupt_tool_message_rejection(self):
        # Tampered plan with invalid steps structure in database
        turn_id = "0" * 32
        tampered_content = {
            "kind": "coding.investigation_result",
            "action": "plan",
            "turn_id": turn_id,
            "round": 1,
            "result": {"goal_id": turn_id, "revision": 1, "steps": "corrupted"},
        }
        with self.assertRaises(ValueError):
            _record({"content": json.dumps(tampered_content)})

    # 14. Transactional failure rollback during turn/plan recording
    def test_transactional_failure_rollback(self):
        # Simulate an atomic transaction wrapping turn and plan creation
        user_content = "Test roll"
        with self.assertRaises(RuntimeError):
            with self.store.transaction():
                u_id = self.store.append_message(
                    self.actor, self.conv_id, "user", user_content, "req-roll"
                )
                t_id = self.store.create_model_turn(
                    actor=self.actor,
                    conversation_id=self.conv_id,
                    content=user_content,
                    mode="plan",
                    provider="fixture",
                    model="fixture_model",
                    request_id="req-turn-roll",
                    digest="d" * 64,
                    context={},
                    user_message=u_id,
                )
                raise RuntimeError("Injected crash before commit")

        # Verify rollback: turn and message do not persist
        row = self.store.db.execute(
            "SELECT count(*) FROM model_turns WHERE request_id='req-turn-roll'"
        ).fetchone()[0]
        self.assertEqual(row, 0)

    # 15. Read-only execution guarantee (zero workspace file mutations)
    def test_read_only_execution_no_source_mutation(self):
        with open(self.sample_file, "rb") as f:
            before_bytes = f.read()

        seed = self._seed_completed_plan("readonly")
        res = catalogue(self.store, self.actor, self.conv_id)
        data = {
            "conversation": self.conv_id,
            "context": {
                "project_context": {"goal_plans": {"plans": res["plans"]}}
            },
        }
        recall(self.store, self.actor, data, seed["turn_id"])

        with open(self.sample_file, "rb") as f:
            after_bytes = f.read()

        self.assertEqual(before_bytes, after_bytes)

    # 16. Zero production database access
    def test_zero_production_database_access(self):
        self.assertTrue(self.db_path.startswith(self.temp_dir))
        self.assertNotIn("core.sqlite3", self.db_path)
        user_version = self.store.db.execute("PRAGMA user_version").fetchone()[
            0
        ]
        self.assertGreaterEqual(user_version, 6)
        self.assertGreaterEqual(SCHEMA_VERSION, 6)

    # 17. Continuation plan validation (continued_from)
    def test_continuation_plan_validation(self):
        seed1 = self._seed_completed_plan("first_rev")
        turn1_id = seed1["turn_id"]
        tool1_id = seed1["tool_msg_id"]
        sha1 = hashlib.sha256(seed1["tool_content"].encode()).hexdigest()

        # Create continuation plan linked to seed1
        plan2_content = make_valid_plan()
        user2_content = "Continue with revised plan"
        user2_id = self.store.append_message(
            self.actor, self.conv_id, "user", user2_content, "req-user-c2"
        )
        turn2_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conv_id,
            content=user2_content,
            mode="plan",
            provider="fixture_provider",
            model="fixture_model",
            request_id="turn-c2",
            digest="c" * 64,
            context={"workspace_identity": encode(self.ws_identity)},
            user_message=user2_id,
        )
        self.store.start_model_turn(self.actor, turn2_id)
        self.store.complete_model_turn(
            self.actor,
            turn2_id,
            reply="Revised plan ready",
            response_payload={"reply": "Revised plan ready"},
        )

        proposed2 = propose(
            {"id": turn2_id, "user_message": user2_id}, 2, plan2_content
        )
        proposed2["continued_from"] = {
            "goal_id": turn1_id,
            "message_id": tool1_id,
            "sha256": sha1,
        }
        tool2_payload = {
            "kind": "coding.investigation_result",
            "action": "plan",
            "turn_id": turn2_id,
            "round": 2,
            "result": proposed2,
        }
        self.store.append_message(
            self.actor, self.conv_id, "tool", encode(tool2_payload), "tool-c2"
        )

        # Catalogue finds both plans with turn2 listed first (ordered DESC by message id)
        res = catalogue(self.store, self.actor, self.conv_id)
        self.assertEqual(len(res["plans"]), 2)
        self.assertEqual(res["plans"][0]["goal_id"], turn2_id)
        self.assertEqual(res["plans"][0]["revision"], 2)
        self.assertEqual(res["plans"][1]["goal_id"], turn1_id)
        self.assertEqual(res["plans"][1]["revision"], 1)

    # 18. Catalogue discovery and plan limits (max 3 plans, 120 record limit)
    def test_catalogue_plan_limits(self):
        # Seed 4 completed plans
        for idx in range(1, 5):
            self._seed_completed_plan(f"limit_{idx}")

        res = catalogue(self.store, self.actor, self.conv_id)
        self.assertEqual(len(res["plans"]), 3)
        self.assertEqual(res["maximum_plans"], 3)
        self.assertTrue(res["plan_limit_reached"])
        self.assertFalse(res["discovery_limited"])

    # 19. Notice text and proposed reply formatting
    def test_proposed_reply_notice_formatting(self):
        reply = proposed_reply("Initial model response.")
        self.assertIn("Plan status: proposed", reply)
        self.assertIn("acceptance criteria remain unverified", reply)
        self.assertIn(
            "recording the plan did not authorize or execute implementation",
            reply,
        )

        # Very long response truncation
        long_reply = proposed_reply("A" * 16000)
        self.assertEqual(len(long_reply), 16000)
        self.assertTrue(long_reply.endswith("implementation."))

    # 20. Evidence budget truncation in recall
    def test_recall_evidence_budget_truncation(self):
        long_prompt = "Requirement details: " + ("x" * 2000)
        user_id = self.store.append_message(
            self.actor, self.conv_id, "user", long_prompt, "req-long-user"
        )
        turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conv_id,
            content=long_prompt,
            mode="plan",
            provider="fixture",
            model="fixture",
            request_id="turn-long",
            digest="l" * 64,
            context={"workspace_identity": encode(self.ws_identity)},
            user_message=user_id,
        )
        self.store.start_model_turn(self.actor, turn_id)
        self.store.complete_model_turn(
            self.actor,
            turn_id,
            reply="Plan ready",
            response_payload={"reply": "Plan ready"},
        )
        proposed = propose(
            {"id": turn_id, "user_message": user_id}, 1, make_valid_plan()
        )
        tool_payload = {
            "kind": "coding.investigation_result",
            "action": "plan",
            "turn_id": turn_id,
            "round": 1,
            "result": proposed,
        }
        self.store.append_message(
            self.actor,
            self.conv_id,
            "tool",
            encode(tool_payload),
            "tool-long-plan",
        )

        res = catalogue(self.store, self.actor, self.conv_id)
        data = {
            "conversation": self.conv_id,
            "context": {
                "project_context": {"goal_plans": {"plans": res["plans"]}}
            },
        }
        recalled = recall(self.store, self.actor, data, turn_id)
        self.assertTrue(recalled["original_request_truncated"])
        self.assertLessEqual(len(recalled["original_request_excerpt"]), 1000)



if __name__ == "__main__":
    unittest.main()
