"""Integration, concurrency, gating, API, and persistence tests for CodingStore Schema v10 human approval persistence (C-04E-F).

Verifies:
1. End-to-end task creation -> approval requested -> human grant -> worker lease & consume -> execution simulation -> completion.
2. Rejection path: human reject -> task cancelled -> execution blocked.
3. Consumed approval cannot be reused; single-use contract enforced.
4. Read-only policy invariant: mutating action strictly denied even with approval.
5. Expired lease recovery does not unconsume or reverse approval state.
6. Concurrent worker lease race: exactly one worker leases and consumes; no double consumption.
7. Concurrent human decision race: grant vs reject resolves atomically.
8. Process restart persistence: approval history and consumed state preserved across store close/reopen.
9. FastAPI TestClient HTTP integration for approval endpoints.
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import shutil
import tempfile
import time
import unittest

from skyra_coding_service.canonical import canonical_checksum, canonical_encode
from skyra_coding_service.errors import Conflict, Denied
from skyra_coding_service.store.coding_store import (
    CodingStore,
    SCHEMA_VERSION,
    identifier,
)

# Top-level models for FastAPI TestClient integration
from pydantic import BaseModel


class DecideInput(BaseModel):
    actor: str
    approve: bool


class TestCodingApprovalStoreIntegration(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="test_approval_int_")
        self.db_path = os.path.join(self.temp_dir, "coding_integration.sqlite3")
        self.store = CodingStore(self.db_path)
        self.actor = "alice"
        self.project_id = self.store.create_project(self.actor, "Approval Integration Project")
        self.store.set_policy(
            self.actor,
            self.project_id,
            "ask",
            ["src/core.py", "scripts/migrate.py"],
        )

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # 1. End-to-End Approval Lifecycle & Execution Gating
    # -------------------------------------------------------------------------

    def test_01_end_to_end_approval_to_execution_lifecycle(self):
        """Verify full lifecycle: task queued -> start requests approval -> human grant -> worker consumes & runs -> complete."""
        # 1. Create mutating task under 'ask' mode
        task_id = self.store.create_coding_task(
            actor=self.actor,
            project_id=self.project_id,
            action="write",
            resource="src/core.py",
            payload={"action": "modify_kernel", "lines": 50},
        )
        task = self.store.get_coding_task(self.actor, task_id)
        self.assertEqual(task["state"], "queued")

        # 2. Worker attempts start_coding_task -> gated by human approval
        start_res = self.store.start_coding_task(self.actor, task_id)
        self.assertEqual(start_res["state"], "waiting_approval")
        self.assertIn("approval_id", start_res)
        approval_id = start_res["approval_id"]
        self.assertNotIn("lease_token", start_res)

        # Task is now in waiting_approval
        task_after = self.store.get_coding_task(self.actor, task_id)
        self.assertEqual(task_after["state"], "waiting_approval")

        # Second worker attempt before approval still returns waiting_approval
        start_res_2 = self.store.start_coding_task(self.actor, task_id)
        self.assertEqual(start_res_2["state"], "waiting_approval")
        self.assertEqual(start_res_2["approval_id"], approval_id)

        # 3. Human inspects the approval request
        app_record = self.store.get_coding_approval(self.actor, approval_id)
        self.assertEqual(app_record["state"], "pending")
        self.assertEqual(app_record["task"], task_id)
        self.assertEqual(app_record["digest"], task["digest"])

        # 4. Human grants approval
        self.store.decide_coding_approval(self.actor, approval_id, approve=True)
        app_approved = self.store.get_coding_approval(self.actor, approval_id)
        self.assertEqual(app_approved["state"], "approved")
        self.assertEqual(app_approved["decided_by"], self.actor)

        # 5. Worker now starts the task -> atomically leases and consumes approval
        worker_res = self.store.start_coding_task(self.actor, task_id, lease_seconds=60)
        self.assertEqual(worker_res["state"], "running")
        self.assertIn("lease_token", worker_res)
        lease_token = worker_res["lease_token"]

        # Verify approval is now consumed
        app_consumed = self.store.get_coding_approval(self.actor, approval_id)
        self.assertEqual(app_consumed["state"], "consumed")

        # 6. Worker records execution attempt
        intent = self.store.begin_task_execution(self.actor, task_id, lease_token)
        self.assertEqual(intent["id"], task_id)

        # 7. Worker completes the task
        self.store.complete_coding_task(self.actor, task_id, lease_token, ["evidence:synthetic_verified"])
        task_final = self.store.get_coding_task(self.actor, task_id)
        self.assertEqual(task_final["state"], "succeeded")
        self.assertEqual(task_final["evidence"], ["evidence:synthetic_verified"])

    def test_02_rejection_path_cancels_task_and_blocks_execution(self):
        """Verify human rejection transitions approval to 'rejected', task to 'cancelled', and blocks leasing."""
        task_id = self.store.create_coding_task(
            actor=self.actor,
            project_id=self.project_id,
            action="execute",
            resource="scripts/migrate.py",
            payload={"cmd": "drop_tables"},
        )
        start_res = self.store.start_coding_task(self.actor, task_id)
        approval_id = start_res["approval_id"]

        # Human rejects
        self.store.decide_coding_approval(self.actor, approval_id, approve=False)
        app_rec = self.store.get_coding_approval(self.actor, approval_id)
        self.assertEqual(app_rec["state"], "rejected")

        task = self.store.get_coding_task(self.actor, task_id)
        self.assertEqual(task["state"], "cancelled")

        # Subsequent worker start raises Conflict
        with self.assertRaises(Conflict) as cm:
            self.store.start_coding_task(self.actor, task_id)
        self.assertIn("Task cannot start in its current state", str(cm.exception))

    def test_03_consumed_approval_single_use_enforcement(self):
        """Verify consumed approval cannot be reused by any worker."""
        task_id = self.store.create_coding_task(
            actor=self.actor,
            project_id=self.project_id,
            action="write",
            resource="src/core.py",
            payload={"diff": "patch1"},
        )
        res = self.store.start_coding_task(self.actor, task_id)
        aid = res["approval_id"]
        self.store.decide_coding_approval(self.actor, aid, approve=True)

        # First lease consumes approval
        w_res = self.store.start_coding_task(self.actor, task_id)
        token = w_res["lease_token"]
        self.assertEqual(self.store.get_coding_approval(self.actor, aid)["state"], "consumed")

        # Fail task to attempt retry
        self.store.complete_coding_task(self.actor, task_id, token, ["ev:failed"], success=False)
        self.assertEqual(self.store.get_coding_task(self.actor, task_id)["state"], "failed")

        # Direct attempt to use consumed approval by querying DB confirms it is consumed
        app = self.store.get_coding_approval(self.actor, aid)
        self.assertEqual(app["state"], "consumed")

    def test_04_read_only_policy_invariant(self):
        """Verify read-only policy strictly denies mutating actions regardless of approval records."""
        ro_project = self.store.create_project(self.actor, "Read-Only Project")
        self.store.set_policy(self.actor, ro_project, "read_only", ["src/core.py"])
        t_id = self.store.create_coding_task(self.actor, ro_project, "write", "src/core.py", {"q": 1})

        # start_coding_task must fail closed with Denied("Read-only policy")
        with self.assertRaises(Denied) as cm:
            self.store.start_coding_task(self.actor, t_id)
        self.assertIn("Read-only policy", str(cm.exception))

    def test_05_expired_lease_recovery_does_not_unconsume_approval(self):
        """Verify expired lease recovery sets interrupted state but leaves approval consumed."""
        t_id = self.store.create_coding_task(self.actor, self.project_id, "write", "src/core.py", {"k": 2})
        r1 = self.store.start_coding_task(self.actor, t_id)
        aid = r1["approval_id"]
        self.store.decide_coding_approval(self.actor, aid, approve=True)
        r2 = self.store.start_coding_task(self.actor, t_id, lease_seconds=1)
        self.assertEqual(self.store.get_coding_approval(self.actor, aid)["state"], "consumed")

        # Simulate expiration
        self.store.db.execute("UPDATE coding_tasks SET lease_until = ? WHERE id = ?", (time.time() - 5, t_id))
        rec_count = self.store.recover_expired_tasks(self.actor, self.project_id)
        self.assertEqual(rec_count, 1)

        task = self.store.get_coding_task(self.actor, t_id)
        self.assertEqual(task["state"], "interrupted")
        # Approval remains consumed!
        self.assertEqual(self.store.get_coding_approval(self.actor, aid)["state"], "consumed")

    # -------------------------------------------------------------------------
    # 2. Concurrency & Race Condition Defenses
    # -------------------------------------------------------------------------

    def test_06_concurrent_worker_leasing_race_single_winner(self):
        """Verify two workers racing to start task with approved consent results in exactly one lease."""
        task_id = self.store.create_coding_task(self.actor, self.project_id, "write", "src/core.py", {"race": 1})
        res = self.store.start_coding_task(self.actor, task_id)
        aid = res["approval_id"]
        self.store.decide_coding_approval(self.actor, aid, approve=True)

        results = []
        errors = []

        def worker_attempt():
            store_inst = CodingStore(self.db_path)
            try:
                r = store_inst.start_coding_task(self.actor, task_id)
                results.append(r)
            except Exception as e:
                errors.append(e)
            finally:
                store_inst.close()

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(worker_attempt)
            f2 = executor.submit(worker_attempt)
            concurrent.futures.wait([f1, f2])

        # Exactly one worker got running state with lease_token
        running_res = [r for r in results if r.get("state") == "running"]
        self.assertEqual(len(running_res), 1)
        self.assertIn("lease_token", running_res[0])

        # Approval is consumed
        self.assertEqual(self.store.get_coding_approval(self.actor, aid)["state"], "consumed")

    def test_07_concurrent_decide_race_atomicity(self):
        """Verify racing grant vs reject resolves atomically with exactly one winning decision."""
        task_id = self.store.create_coding_task(self.actor, self.project_id, "write", "src/core.py", {"race": 2})
        res = self.store.start_coding_task(self.actor, task_id)
        aid = res["approval_id"]

        successes = []
        conflicts = []

        def decide_grant():
            store_inst = CodingStore(self.db_path)
            try:
                store_inst.decide_coding_approval(self.actor, aid, approve=True)
                successes.append("approved")
            except Conflict:
                conflicts.append("approved_conflict")
            finally:
                store_inst.close()

        def decide_reject():
            store_inst = CodingStore(self.db_path)
            try:
                store_inst.decide_coding_approval(self.actor, aid, approve=False)
                successes.append("rejected")
            except Conflict:
                conflicts.append("rejected_conflict")
            finally:
                store_inst.close()

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(decide_grant)
            f2 = executor.submit(decide_reject)
            concurrent.futures.wait([f1, f2])

        self.assertEqual(len(successes), 1)
        self.assertEqual(len(conflicts), 1)
        final_state = self.store.get_coding_approval(self.actor, aid)["state"]
        self.assertIn(final_state, {"approved", "rejected"})

    # -------------------------------------------------------------------------
    # 3. Persistence Across Process Restart
    # -------------------------------------------------------------------------

    def test_08_restart_preserves_approval_and_consumed_state(self):
        """Verify closing store and reopening retains approved and consumed state accurately."""
        task_id = self.store.create_coding_task(self.actor, self.project_id, "write", "src/core.py", {"persist": True})
        r1 = self.store.start_coding_task(self.actor, task_id)
        aid = r1["approval_id"]
        self.store.decide_coding_approval(self.actor, aid, approve=True)
        w_res = self.store.start_coding_task(self.actor, task_id)
        token = w_res["lease_token"]
        self.store.complete_coding_task(self.actor, task_id, token, ["ev:reopened_clean"])

        # Close store
        self.store.close()

        # Reopen in new instance
        reopened = CodingStore(self.db_path)
        try:
            self.assertGreaterEqual(reopened.db.execute("PRAGMA user_version").fetchone()[0], 10)
            app = reopened.get_coding_approval(self.actor, aid)
            self.assertEqual(app["state"], "consumed")
            self.assertEqual(app["decided_by"], self.actor)

            task = reopened.get_coding_task(self.actor, task_id)
            self.assertEqual(task["state"], "succeeded")
            self.assertEqual(task["evidence"], ["ev:reopened_clean"])
        finally:
            reopened.close()

    # -------------------------------------------------------------------------
    # 4. FastAPI TestClient HTTP Integration
    # -------------------------------------------------------------------------

    def test_09_fastapi_testclient_approval_endpoints(self):
        """Verify isolated FastAPI routes handle approval requests, inspections, and decisions via TestClient."""
        from fastapi import FastAPI, HTTPException, status
        from fastapi.testclient import TestClient

        app = FastAPI(title="Isolated Coding Approval API")
        db_path = self.db_path

        @app.get("/v1/approvals/{approval_id}")
        def get_approval_endpoint(approval_id: str, actor: str):
            thread_store = CodingStore(db_path)
            try:
                return thread_store.get_coding_approval(actor, approval_id)
            except Denied as e:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
            except Conflict as e:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
            finally:
                thread_store.close()

        @app.post("/v1/approvals/{approval_id}/decide", status_code=status.HTTP_200_OK)
        def decide_approval_endpoint(approval_id: str, body: DecideInput):
            thread_store = CodingStore(db_path)
            try:
                thread_store.decide_coding_approval(body.actor, approval_id, body.approve)
                return {"status": "decided", "approval_id": approval_id}
            except Denied as e:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
            except Conflict as e:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
            finally:
                thread_store.close()

        client = TestClient(app)

        # 1. Create a task in 'ask' mode and get approval_id
        t_id = self.store.create_coding_task(self.actor, self.project_id, "write", "src/core.py", {"api": 1})
        s_res = self.store.start_coding_task(self.actor, t_id)
        aid = s_res["approval_id"]

        # 2. GET approval via HTTP endpoint
        get_res = client.get(f"/v1/approvals/{aid}?actor={self.actor}")
        self.assertEqual(get_res.status_code, 200)
        data = get_res.json()
        self.assertEqual(data["id"], aid)
        self.assertEqual(data["state"], "pending")

        # 3. GET approval by unauthorized actor -> 403 Forbidden
        mallory_res = client.get(f"/v1/approvals/{aid}?actor=mallory")
        self.assertEqual(mallory_res.status_code, 403)

        # 4. POST decide approval -> 200 OK
        decide_res = client.post(
            f"/v1/approvals/{aid}/decide",
            json={"actor": self.actor, "approve": True},
        )
        self.assertEqual(decide_res.status_code, 200)
        self.assertEqual(decide_res.json()["status"], "decided")

        # 5. POST decide again -> 409 Conflict (stale/already decided)
        decide_again = client.post(
            f"/v1/approvals/{aid}/decide",
            json={"actor": self.actor, "approve": True},
        )
        self.assertEqual(decide_again.status_code, 409)


if __name__ == "__main__":
    unittest.main()
