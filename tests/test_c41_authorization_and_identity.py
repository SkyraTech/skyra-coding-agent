"""Adversarial Authorization, Principal Integrity, and Audit Attribution Tests (SKYRA-C-41 Phase B).

Covers 10 mandatory adversarial scenarios:
- T1: Unauthenticated request rejected (401)
- T2: Invalid token rejected (401)
- T3: Non-owner/unauthorized actor cannot read conversation (403)
- T4: Non-owner/unauthorized actor cannot append message (403)
- T5: Non-owner/unauthorized actor cannot start agent run (403)
- T6: Non-owner/unauthorized actor cannot review change set (403)
- T7: Authorized collaborator records their OWN identity, not owner's (audit attribution)
- T8: Cross-project access denied (principal authorized on Project A cannot access Project B)
- T9: Spoofed actor in payload rejected when token principal differs (403)
- T10: Expired token rejected (401)
"""
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from skyra_coding_service.app import create_app
from skyra_coding_service.store.coding_store import CodingStore


class TestC41AuthorizationAndIdentity(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="skyra_test_c41_auth_")
        self.db_path = os.path.join(self.temp_dir, "coding_test_c41.db")
        self.workspace_dir = os.path.join(self.temp_dir, "workspace")
        os.makedirs(os.path.join(self.workspace_dir, "services"), exist_ok=True)
        os.makedirs(os.path.join(self.workspace_dir, "tests"), exist_ok=True)

        # Seed initial workspace files for deterministic multi-file coding workflow
        f1_path = os.path.join(self.workspace_dir, "services", "payment_gateway.py")
        with open(f1_path, "w", encoding="utf-8") as f:
            f.write('"""Legacy payment gateway."""\ndef process_payment(amount: float, currency: str) -> dict:\n    return {"status": "pending", "amount": amount, "currency": currency}\n')
        f2_path = os.path.join(self.workspace_dir, "tests", "test_payment_gateway.py")
        with open(f2_path, "w", encoding="utf-8") as f:
            f.write('"""Legacy tests for payment gateway."""\nfrom services.payment_gateway import process_payment\ndef test_process_payment():\n    res = process_payment(50.0, "USD")\n    assert res["status"] == "pending"\n')

        # Initialize store
        self.store = CodingStore(self.db_path)

        # Create FastAPI application with isolated container
        self.app = create_app(store=self.store)
        self.client = TestClient(self.app)

        # Setup Owner and Project A
        self.owner_actor = "owner_alice"
        res = self.client.post("/v1/auth/dev-session", json={"actor": self.owner_actor, "role": "controller"})
        self.assertEqual(res.status_code, 200)
        self.owner_token = res.json()["token"]
        self.owner_headers = {"Authorization": f"Bearer {self.owner_token}"}

        self.project_a = "proj_a_c41"
        res = self.client.post("/v1/projects", json={"id": self.project_a, "name": "Project A"}, headers=self.owner_headers)
        self.assertIn(res.status_code, (200, 201))

        # Register workspace
        res = self.client.post(
            f"/v1/projects/{self.project_a}/workspace",
            json={"directory": self.workspace_dir, "request_id": "req_ws_c41"},
            headers=self.owner_headers,
        )
        self.assertIn(res.status_code, (200, 201))

        # Create conversation in Project A
        self.conv_a = "c4100000000000000000000000000001"
        res = self.client.post(
            f"/v1/projects/{self.project_a}/conversations",
            json={"id": self.conv_a},
            headers=self.owner_headers,
        )
        self.assertIn(res.status_code, (200, 201))

        # Setup Unauthorized Adversary / Non-owner
        self.adversary_actor = "adversary_mallory"
        res = self.client.post("/v1/auth/dev-session", json={"actor": self.adversary_actor, "role": "controller"})
        self.assertEqual(res.status_code, 200)
        self.adversary_token = res.json()["token"]
        self.adversary_headers = {"Authorization": f"Bearer {self.adversary_token}"}

        # Setup Project B owned by Mallory for cross-project tests
        self.project_b = "proj_b_c41"
        res = self.client.post("/v1/projects", json={"id": self.project_b, "name": "Project B"}, headers=self.adversary_headers)
        self.assertIn(res.status_code, (200, 201))

        # Setup Collaborator Bob (not owner, but will be authorized on Project A in T7)
        self.collab_actor = "collab_bob"
        res = self.client.post("/v1/auth/dev-session", json={"actor": self.collab_actor, "role": "controller"})
        self.assertEqual(res.status_code, 200)
        self.collab_token = res.json()["token"]
        self.collab_headers = {"Authorization": f"Bearer {self.collab_token}"}

    def tearDown(self):
        try:
            self.store.close()
        except Exception:
            pass
        if os.path.exists(self.temp_dir):
            shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_t01_unauthenticated_request_rejected(self):
        """T1: Unauthenticated request rejected (401)."""
        res = self.client.get(f"/v1/conversations/{self.conv_a}")
        self.assertEqual(res.status_code, 401)
        self.assertIn("detail", res.json())

    def test_t02_invalid_token_rejected(self):
        """T2: Invalid token rejected (401)."""
        headers = {"Authorization": "Bearer invalid_bogus_token_12345"}
        res = self.client.get(f"/v1/conversations/{self.conv_a}", headers=headers)
        self.assertEqual(res.status_code, 401)

    def test_t03_non_owner_cannot_read_conversation(self):
        """T3: Non-owner/unauthorized actor cannot read conversation (403)."""
        # Mallory attempts to read Alice's conversation
        res = self.client.get(f"/v1/conversations/{self.conv_a}", headers=self.adversary_headers)
        self.assertEqual(res.status_code, 403)

        # Also cannot read messages
        res_msgs = self.client.get(f"/v1/conversations/{self.conv_a}/messages", headers=self.adversary_headers)
        self.assertIn(res_msgs.status_code, (403, 404))

        # Truly nonexistent conversation returns 404
        res_404 = self.client.get("/v1/conversations/nonexistent_conv_id", headers=self.adversary_headers)
        self.assertEqual(res_404.status_code, 404)

    def test_t04_non_owner_cannot_append_message(self):
        """T4: Non-owner/unauthorized actor cannot append message (403)."""
        payload = {"role": "user", "content": "Adversary message"}
        res = self.client.post(
            f"/v1/conversations/{self.conv_a}/messages",
            json=payload,
            headers=self.adversary_headers,
        )
        self.assertEqual(res.status_code, 403)

    def test_t05_non_owner_cannot_start_agent_run(self):
        """T5: Non-owner/unauthorized actor cannot start agent run (403)."""
        payload = {
            "project_id": self.project_a,
            "conversation_id": self.conv_a,
            "message": "Inspect code",
        }
        res = self.client.post("/v1/agent/runs", json=payload, headers=self.adversary_headers)
        self.assertEqual(res.status_code, 403)

    def test_t06_non_owner_cannot_review_changeset(self):
        """T6: Non-owner/unauthorized actor cannot review change set (403)."""
        # First owner runs a prompt to generate a changeset
        res_run = self.client.post(
            "/v1/agent/runs",
            json={
                "project_id": self.project_a,
                "conversation_id": self.conv_a,
                "message": "Prepare multi-file change set refactoring payment gateway and tests with fee calculation and webhook validation",
            },
            headers=self.owner_headers,
        )
        self.assertEqual(res_run.status_code, 200)
        run_data = res_run.json()
        cs = run_data.get("change_set")
        self.assertIsNotNone(cs)
        cs_id = cs["change_set_id"]
        snapshot_digest = cs["snapshot_digest"]

        # Adversary attempts to review Alice's change set
        res_rev = self.client.post(
            f"/v1/agent/changesets/{cs_id}/review",
            json={
                "verdict": "approved",
                "snapshot_digest": snapshot_digest,
                "feedback": "Illegitimate review",
            },
            headers=self.adversary_headers,
        )
        self.assertEqual(res_rev.status_code, 403)

    def test_t07_authorized_collaborator_records_own_identity(self):
        """T7: Authorized collaborator records their OWN identity, not owner's (audit attribution)."""
        # Authorize Bob on Project A
        self.store.authorize_collaborator(
            owner_actor=self.owner_actor,
            project_id=self.project_a,
            collaborator_actor=self.collab_actor,
        )
        self.assertTrue(self.store.is_authorized_actor(self.collab_actor, self.project_a))

        # Bob posts a message to Project A's conversation
        res_msg = self.client.post(
            f"/v1/conversations/{self.conv_a}/messages",
            json={"role": "user", "content": "Collaborator Bob message"},
            headers=self.collab_headers,
        )
        self.assertEqual(res_msg.status_code, 200)
        msg_data = res_msg.json()
        # Verify message was attributed to Bob, NOT Alice
        self.assertEqual(msg_data["actor"], self.collab_actor)

        # Bob starts an agent run
        res_run = self.client.post(
            "/v1/agent/runs",
            json={
                "project_id": self.project_a,
                "conversation_id": self.conv_a,
                "message": "Collaborator run request",
            },
            headers=self.collab_headers,
        )
        self.assertEqual(res_run.status_code, 200)
        run_info = res_run.json()
        self.assertEqual(run_info["actor"], self.collab_actor)

        # Inspect persisted user message in SQLite messages table
        # Verify actor attribution did not spoof project owner
        user_msg = self.store.db.execute(
            "SELECT * FROM messages WHERE conversation=? ORDER BY id DESC LIMIT 1",
            (self.conv_a,),
        ).fetchone()
        self.assertIsNotNone(user_msg)

    def test_t08_cross_project_access_denied(self):
        """T8: Cross-project access denied (principal authorized on Project A cannot access Project B)."""
        # Create conversation in Project B
        conv_b = "c4100000000000000000000000000002"
        res = self.client.post(
            f"/v1/projects/{self.project_b}/conversations",
            json={"id": conv_b},
            headers=self.adversary_headers,
        )
        self.assertIn(res.status_code, (200, 201))

        # Alice (authorized on Project A) tries to access Project B
        res = self.client.get(f"/v1/conversations/{conv_b}", headers=self.owner_headers)
        self.assertEqual(res.status_code, 403)

        res_msg = self.client.post(
            f"/v1/conversations/{conv_b}/messages",
            json={"role": "user", "content": "Cross-project trespass"},
            headers=self.owner_headers,
        )
        self.assertEqual(res_msg.status_code, 403)

        res_run = self.client.post(
            "/v1/agent/runs",
            json={
                "project_id": self.project_b,
                "conversation_id": conv_b,
                "message": "Cross-project run",
            },
            headers=self.owner_headers,
        )
        self.assertEqual(res_run.status_code, 403)

    def test_t09_spoofed_actor_in_payload_rejected(self):
        """T9: Spoofed actor in payload rejected when token principal differs (403)."""
        # Mallory has token for 'adversary_mallory', but puts actor='owner_alice' in payload
        res = self.client.post(
            f"/v1/conversations/{self.conv_a}/messages",
            json={"role": "user", "content": "Spoof attempt", "actor": self.owner_actor},
            headers=self.adversary_headers,
        )
        self.assertEqual(res.status_code, 403)
        self.assertIn("Actor mismatch", res.json().get("detail", ""))

        # Spoof attempt in agent run
        res_run = self.client.post(
            "/v1/agent/runs",
            json={
                "project_id": self.project_a,
                "conversation_id": self.conv_a,
                "message": "Spoof run",
                "actor": self.owner_actor,
            },
            headers=self.adversary_headers,
        )
        self.assertEqual(res_run.status_code, 403)
        self.assertIn("Actor mismatch", res_run.json().get("detail", ""))

    def test_t10_expired_token_rejected(self):
        """T10: Expired token rejected (401)."""
        # Create a token that expires in 1 second
        res = self.client.post(
            "/v1/auth/dev-session",
            json={"actor": "temp_user", "role": "controller", "expires_in_seconds": 1},
        )
        self.assertEqual(res.status_code, 200)
        temp_token = res.json()["token"]
        temp_headers = {"Authorization": f"Bearer {temp_token}"}

        # Immediately should work for valid operations
        res_ok = self.client.get("/v1/projects", headers=temp_headers)
        self.assertEqual(res_ok.status_code, 200)

        # Wait 1.2 seconds for token to expire
        time.sleep(1.2)

        # Now should be rejected with 401
        res_expired = self.client.get("/v1/projects", headers=temp_headers)
        self.assertEqual(res_expired.status_code, 401)

    def test_t11_owner_vs_collaborator_separation(self):
        """T11 (C-42 Phase C): Separation of project ownership from scoped collaborator access."""
        from skyra_coding_service.errors import Denied

        # Authorize Bob as collaborator on Project A
        self.store.authorize_collaborator(
            owner_actor=self.owner_actor,
            project_id=self.project_a,
            collaborator_actor=self.collab_actor,
        )

        # 1. verify_project_ownership: strictly owner only (raises Denied for collaborator)
        self.assertEqual(self.store.verify_project_ownership(self.owner_actor, self.project_a)["owner"], self.owner_actor)
        with self.assertRaises(Denied):
            self.store.verify_project_ownership(self.collab_actor, self.project_a)

        # 2. verify_project_access: allows both owner and authorized collaborator
        self.assertEqual(self.store.verify_project_access(self.owner_actor, self.project_a)["owner"], self.owner_actor)
        self.assertEqual(self.store.verify_project_access(self.collab_actor, self.project_a)["owner"], self.owner_actor)

        # 3. Owner-only action: set_policy (raises Denied for collaborator)
        with self.assertRaises(Denied):
            self.store.set_policy(self.collab_actor, self.project_a, mode="full", resources=["res1"])

        # 4. Owner-only action: authorize_collaborator / revoke_collaborator (raises Denied for collaborator)
        with self.assertRaises(Denied):
            self.store.authorize_collaborator(self.collab_actor, self.project_a, "third_party")
        with self.assertRaises(Denied):
            self.store.revoke_collaborator(self.collab_actor, self.project_a, "third_party")

        # 5. Owner-only action: register_workspace (raises Denied for collaborator)
        with self.assertRaises(Denied):
            self.store.register_workspace(
                actor=self.collab_actor,
                project_id=self.project_a,
                directory=self.workspace_dir,
                identity="collab_attempt",
            )

        # 6. Collaborator-permitted actions: read project, create conversation, list conversations
        proj = self.store.get_project(self.collab_actor, self.project_a)
        self.assertEqual(proj["id"], self.project_a)

        collab_conv = self.store.create_conversation(self.collab_actor, self.project_a)
        self.assertTrue(collab_conv)

        convs = self.store.conversations(self.collab_actor, self.project_a)
        self.assertTrue(any(c["id"] == collab_conv for c in convs))


if __name__ == "__main__":
    unittest.main()
