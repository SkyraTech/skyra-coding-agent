"""Integration tests for CodingStore Schema v9 Coding Task Queue & Worker Execution.

Work Order: SKYRA-C-04E-E
Verification Scope:
1. End-to-end task execution lifecycle with synthetic worker on non-mutating safe action.
2. Two workers racing for same lease: one wins, one rejected with Conflict.
3. Expired lease and second worker takeover: stale worker operations (heartbeat, complete, settle) rejected.
4. Concurrency test: Multi-threaded task leasing under SQLite WAL mode with deterministic race resolution.
5. Concurrency test: Multi-threaded idempotent task creation replay with identical request_id.
6. Process restart persistence: Database closed, reopened, verifying task state, evidence, and attempts intact.
7. Authorization security: Unauthorized actors, foreign projects, and cross-project isolation.
8. Lease token forgery defense: Forged tokens rejected with Conflict.
9. FastAPI TestClient integration: End-to-end HTTP API verification for task lifecycle without lease token exposure.
"""

from __future__ import annotations

import concurrent.futures
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import time
import unittest

from skyra_coding_service.canonical import canonical_checksum, canonical_encode
from skyra_coding_service.errors import Conflict, Denied
from skyra_coding_service.store.coding_store import CodingStore, SCHEMA_VERSION

try:
    from fastapi import FastAPI, HTTPException, Request, Body
    from fastapi.testclient import TestClient
    from pydantic import BaseModel, Field
    HAVE_FASTAPI = True

    class TaskCreateInput(BaseModel):
        action: str
        resource: str
        payload: dict
        request_id: str | None = None

    class TaskStartInput(BaseModel):
        lease_seconds: int = 60

    class TaskHeartbeatInput(BaseModel):
        lease_token: str

    class TaskCompleteInput(BaseModel):
        lease_token: str
        evidence: list[str]
        success: bool = True

except ImportError:
    HAVE_FASTAPI = False


class TestCodingTaskStoreIntegration(unittest.TestCase):
    """Integration test suite for coding task queue, leasing, and worker coordination."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp(prefix="skyra_test_task_int_")
        self.db_path = os.path.join(self.temp_dir, "task_integration.sqlite3")
        self.actor = "alice"
        self.store = CodingStore(self.db_path)
        self.project_id = self.store.create_project(self.actor, "IntegrationTaskProject")
        self.store.set_policy(self.actor, self.project_id, "full", ["src/main.py", "fixtures/test_data.json"])
        self.conv_id = self.store.create_conversation(self.actor, self.project_id)

    def tearDown(self) -> None:
        if hasattr(self, "store") and not getattr(self.store, "_closed", False):
            self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    # -------------------------------------------------------------------------
    # 1. End-to-End Task Execution Lifecycle
    # -------------------------------------------------------------------------

    def test_01_e2e_synthetic_worker_execution_lifecycle(self):
        """Demonstrate complete end-to-end task execution with synthetic non-mutating worker."""
        # 1. Create a safe non-mutating test fixture in temp_dir
        fixture_path = os.path.join(self.temp_dir, "test_data.json")
        fixture_content = {"status": "ready", "items": [1, 2, 3]}
        with open(fixture_path, "w", encoding="utf-8") as f:
            json.dump(fixture_content, f)

        # 2. Submit coding task (action='read')
        task_payload = {"target": "fixtures/test_data.json", "operation": "verify_json"}
        task_id = self.store.create_coding_task(
            actor=self.actor,
            project_id=self.project_id,
            action="read",
            resource="fixtures/test_data.json",
            payload=task_payload,
            request_id="req-worker-01",
            conversation_id=self.conv_id,
        )
        self.assertTrue(task_id)
        self.assertEqual(self.store.get_coding_task(self.actor, task_id)["state"], "queued")

        # 3. Worker leases task
        claim = self.store.start_coding_task(self.actor, task_id, lease_seconds=60)
        lease_token = claim["lease_token"]
        self.assertEqual(claim["state"], "running")

        # 4. Worker records execution dispatch attempt
        intent = self.store.begin_task_execution(self.actor, task_id, lease_token)
        self.assertEqual(intent["id"], task_id)

        # 5. Worker executes deterministic non-mutating action on fixture
        with open(fixture_path, "r", encoding="utf-8") as f:
            observed = json.load(f)
        self.assertEqual(observed["status"], "ready")
        obs_sha256 = canonical_checksum(observed)

        # 6. Worker records evidence and completes task
        evidence = [
            f"sha256:{obs_sha256}",
            "worker:synthetic_executor_v1",
            "check:verified_ready",
        ]
        self.store.complete_coding_task(self.actor, task_id, lease_token, evidence, success=True)

        # 7. Verify final task state in store
        task = self.store.get_coding_task(self.actor, task_id)
        self.assertEqual(task["state"], "succeeded")
        self.assertEqual(task["evidence"], evidence)
        self.assertIsNone(task["lease_until"])

    # -------------------------------------------------------------------------
    # 2. Worker Lease Racing & Mutual Exclusion
    # -------------------------------------------------------------------------

    def test_02_two_workers_racing_for_same_lease(self):
        """Verify that when two workers race to claim the same queued task, exactly one wins."""
        task_id = self.store.create_coding_task(
            self.actor, self.project_id, "read", "src/main.py", {"check": "race"}
        )

        # Worker 1 claims task
        worker1_claim = self.store.start_coding_task(self.actor, task_id, lease_seconds=60)
        self.assertEqual(worker1_claim["state"], "running")
        self.assertTrue(worker1_claim["lease_token"])

        # Worker 2 attempts to claim the same task -> Conflict
        with self.assertRaises(Conflict) as cm:
            self.store.start_coding_task(self.actor, task_id, lease_seconds=60)
        self.assertIn("Task cannot start in its current state", str(cm.exception))

    # -------------------------------------------------------------------------
    # 3. Expired Lease & Stale Worker Rejection
    # -------------------------------------------------------------------------

    def test_03_expired_lease_recovery_and_stale_worker_rejection(self):
        """Verify that after lease expiration and reassignment, original worker operations fail closed."""
        task_id = self.store.create_coding_task(
            self.actor, self.project_id, "read", "src/main.py", {"check": "lease_expiry"}
        )

        # Worker 1 leases task
        w1_claim = self.store.start_coding_task(self.actor, task_id, lease_seconds=1)
        w1_token = w1_claim["lease_token"]

        # Simulate expiration
        past = time.time() - 30.0
        self.store.db.execute("UPDATE coding_tasks SET lease_until = ? WHERE id = ?", (past, task_id))

        # Recovery supervisor recovers expired task
        recovered = self.store.recover_expired_tasks(self.actor, self.project_id)
        self.assertEqual(recovered, 1)
        self.assertEqual(self.store._task(self.actor, task_id)["state"], "interrupted")

        # Reconcile task for retry
        self.store.reconcile_coding_task(self.actor, task_id, "retry", ["supervisor:retry_cleared"])
        self.assertEqual(self.store._task(self.actor, task_id)["state"], "queued")

        # Worker 2 acquires the new lease
        w2_claim = self.store.start_coding_task(self.actor, task_id, lease_seconds=60)
        w2_token = w2_claim["lease_token"]
        self.assertNotEqual(w1_token, w2_token)

        # Stale Worker 1 attempts heartbeat -> Rejected with Conflict
        with self.assertRaises(Conflict) as cm_hb:
            self.store.heartbeat_coding_task(self.actor, task_id, w1_token)
        self.assertIn("Lease expired or ownership lost", str(cm_hb.exception))

        # Stale Worker 1 attempts completion -> Rejected with Conflict
        with self.assertRaises(Conflict) as cm_comp:
            self.store.complete_coding_task(self.actor, task_id, w1_token, ["stale:evidence"])
        self.assertIn("Lease expired or ownership lost", str(cm_comp.exception))

        # Stale Worker 1 attempts settle_execution -> Rejected with Conflict
        with self.assertRaises(Conflict) as cm_settle:
            self.store.settle_task_execution(
                self.actor, task_id, w1_token, ["stale:evidence"], passed=True, cleanup_confirmed=True
            )
        self.assertIn("Execution ownership lost", str(cm_settle.exception))

        # Authorized Worker 2 completes task successfully
        self.store.complete_coding_task(self.actor, task_id, w2_token, ["valid:evidence"], success=True)
        self.assertEqual(self.store.get_coding_task(self.actor, task_id)["state"], "succeeded")

    # -------------------------------------------------------------------------
    # 4. Multi-Threaded Task Leasing Under SQLite WAL Mode
    # -------------------------------------------------------------------------

    def test_04_concurrent_multi_threaded_task_claims(self):
        """Verify that 10 concurrent threads racing for the same task resolve deterministically with 1 winner."""
        task_id = self.store.create_coding_task(
            self.actor, self.project_id, "read", "src/main.py", {"job": "parallel_claim"}
        )

        winners: list[str] = []
        conflicts: list[str] = []

        def worker_claim(thread_id: int):
            with CodingStore(self.db_path) as thread_store:
                try:
                    res = thread_store.start_coding_task(self.actor, task_id, lease_seconds=60)
                    winners.append(res["lease_token"])
                except Conflict:
                    conflicts.append(f"thread_{thread_id}")

        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
            futures = [executor.submit(worker_claim, i) for i in range(10)]
            concurrent.futures.wait(futures)

        self.assertEqual(len(winners), 1, f"Expected exactly 1 winner, got {len(winners)}")
        self.assertEqual(len(conflicts), 9, f"Expected 9 conflicts, got {len(conflicts)}")

    # -------------------------------------------------------------------------
    # 5. Multi-Threaded Idempotent Task Creation Replay
    # -------------------------------------------------------------------------

    def test_05_concurrent_idempotent_task_creation(self):
        """Verify that 10 concurrent threads submitting identical task requests return the exact same task ID."""
        task_results: list[str] = []
        payload = {"command": "reproducible_task"}

        def submit_task():
            with CodingStore(self.db_path) as thread_store:
                tid = thread_store.create_coding_task(
                    self.actor, self.project_id, "read", "src/main.py", payload, request_id="req-concurrent-idem"
                )
                task_results.append(tid)

        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
            futures = [executor.submit(submit_task) for _ in range(10)]
            concurrent.futures.wait(futures)

        self.assertEqual(len(task_results), 10)
        self.assertEqual(len(set(task_results)), 1, "All threads must receive the identical task ID")

        # Database must have exactly 1 record in coding_tasks
        tasks = self.store.list_coding_tasks(self.actor, self.project_id)
        self.assertEqual(len(tasks), 1)

    # -------------------------------------------------------------------------
    # 6. Process Restart Persistence
    # -------------------------------------------------------------------------

    def test_06_process_restart_persistence(self):
        """Verify that closing store and reopening from file preserves task queue, lease, and history intact."""
        task_id = self.store.create_coding_task(
            self.actor, self.project_id, "read", "src/main.py", {"meta": "restart_test"}
        )
        claim = self.store.start_coding_task(self.actor, task_id, lease_seconds=180)
        token = claim["lease_token"]
        self.store.begin_task_execution(self.actor, task_id, token)

        # Close current store instance
        self.store.close()

        # Reopen with fresh CodingStore pointing to the same file
        with CodingStore(self.db_path) as reopened:
            task = reopened.get_coding_task(self.actor, task_id)
            self.assertEqual(task["state"], "running")
            self.assertEqual(task["project"], self.project_id)
            self.assertIsNotNone(task["lease_until"])

            # Verify attempt survived
            raw = reopened._task(self.actor, task_id)
            self.assertEqual(raw["lease_token"], token)
            att = reopened.db.execute(
                "SELECT * FROM coding_execution_attempts WHERE task = ? AND token = ?", (task_id, token)
            ).fetchone()
            self.assertIsNotNone(att)

            # Reopened store can complete the task using the valid lease token
            reopened.complete_coding_task(self.actor, task_id, token, ["ev:reopened_success"], success=True)
            self.assertEqual(reopened.get_coding_task(self.actor, task_id)["state"], "succeeded")

    # -------------------------------------------------------------------------
    # 7. Authorization & Security Checks
    # -------------------------------------------------------------------------

    def test_07_authorization_security_boundaries(self):
        """Verify strict authorization boundaries on task lifecycle."""
        task_id = self.store.create_coding_task(self.actor, self.project_id, "read", "src/main.py", {})

        # Foreign actor cannot view or lease
        with self.assertRaises(Denied):
            self.store.get_coding_task("mallory", task_id)
        with self.assertRaises(Denied):
            self.store.start_coding_task("mallory", task_id)

        # Forged lease token rejected
        self.store.start_coding_task(self.actor, task_id)
        with self.assertRaises(Conflict):
            self.store.complete_coding_task(self.actor, task_id, "forged_token_xyz", ["ev"])

        # Mutating action rejected on read_only project
        p_ro = self.store.create_project(self.actor, "RO_Project")
        self.store.set_policy(self.actor, p_ro, "read_only", ["src/main.py"])
        t_ro = self.store.create_coding_task(self.actor, p_ro, "write", "src/main.py", {})
        with self.assertRaises(Denied):
            self.store.start_coding_task(self.actor, t_ro)

    # -------------------------------------------------------------------------
    # 8. FastAPI TestClient API Verification
    # -------------------------------------------------------------------------

    def test_08_fastapi_testclient_task_lifecycle(self):
        """Verify task lifecycle through FastAPI HTTP endpoints without exposing lease token."""
        if not HAVE_FASTAPI:
            self.skipTest("FastAPI not installed in test environment")

        app = FastAPI()
        db_path = self.db_path

        @app.post("/v1/projects/{project}/tasks", status_code=201)
        def api_create_task(project: str, body: TaskCreateInput, request: Request):
            actor = request.headers.get("x-actor", "alice")
            store = CodingStore(db_path)
            try:
                task_id = store.create_coding_task(
                    actor=actor,
                    project_id=project,
                    action=body.action,
                    resource=body.resource,
                    payload=body.payload,
                    request_id=body.request_id,
                )
                return {"task_id": task_id}
            except Conflict as e:
                raise HTTPException(status_code=409, detail=str(e))
            except Denied as e:
                raise HTTPException(status_code=403, detail=str(e))
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
            finally:
                store.close()

        @app.get("/v1/tasks/{task_id}")
        def api_get_task(task_id: str, request: Request):
            actor = request.headers.get("x-actor", "alice")
            store = CodingStore(db_path)
            try:
                task = store.get_coding_task(actor=actor, task_id=task_id)
                # Verify lease_token is NEVER exposed in status endpoint
                return task
            except Denied as e:
                raise HTTPException(status_code=403, detail=str(e))
            finally:
                store.close()

        @app.post("/v1/tasks/{task_id}/start")
        def api_start_task(task_id: str, body: TaskStartInput, request: Request):
            actor = request.headers.get("x-actor", "alice")
            store = CodingStore(db_path)
            try:
                res = store.start_coding_task(actor, task_id, lease_seconds=body.lease_seconds)
                return res
            except Conflict as e:
                raise HTTPException(status_code=409, detail=str(e))
            except Denied as e:
                raise HTTPException(status_code=403, detail=str(e))
            finally:
                store.close()

        @app.post("/v1/tasks/{task_id}/heartbeat")
        def api_heartbeat_task(task_id: str, body: TaskHeartbeatInput, request: Request):
            actor = request.headers.get("x-actor", "alice")
            store = CodingStore(db_path)
            try:
                store.heartbeat_coding_task(actor, task_id, body.lease_token)
                return {"renewed": True}
            except Conflict as e:
                raise HTTPException(status_code=409, detail=str(e))
            except Denied as e:
                raise HTTPException(status_code=403, detail=str(e))
            finally:
                store.close()

        @app.post("/v1/tasks/{task_id}/complete")
        def api_complete_task(task_id: str, body: TaskCompleteInput, request: Request):
            actor = request.headers.get("x-actor", "alice")
            store = CodingStore(db_path)
            try:
                store.complete_coding_task(actor, task_id, body.lease_token, body.evidence, body.success)
                return {"completed": True}
            except Conflict as e:
                raise HTTPException(status_code=409, detail=str(e))
            except Denied as e:
                raise HTTPException(status_code=403, detail=str(e))
            finally:
                store.close()

        client = TestClient(app)

        # 1. Create task via API
        resp1 = client.post(
            f"/v1/projects/{self.project_id}/tasks",
            json={"action": "read", "resource": "src/main.py", "payload": {"mode": "api_test"}, "request_id": "api-req-1"},
            headers={"x-actor": self.actor},
        )
        self.assertEqual(resp1.status_code, 201)
        task_id = resp1.json()["task_id"]

        # 2. Get task status via API: ensure lease_token is NOT exposed
        resp2 = client.get(f"/v1/tasks/{task_id}", headers={"x-actor": self.actor})
        self.assertEqual(resp2.status_code, 200)
        task_data = resp2.json()
        self.assertEqual(task_data["state"], "queued")
        self.assertNotIn("lease_token", task_data)

        # 3. Worker claims lease via API
        resp3 = client.post(f"/v1/tasks/{task_id}/start", json={"lease_seconds": 60}, headers={"x-actor": self.actor})
        self.assertEqual(resp3.status_code, 200)
        token = resp3.json()["lease_token"]
        self.assertTrue(token)

        # 4. Worker renews lease via API
        resp4 = client.post(f"/v1/tasks/{task_id}/heartbeat", json={"lease_token": token}, headers={"x-actor": self.actor})
        self.assertEqual(resp4.status_code, 200)
        self.assertTrue(resp4.json()["renewed"])

        # 5. Worker completes task via API
        resp5 = client.post(
            f"/v1/tasks/{task_id}/complete",
            json={"lease_token": token, "evidence": ["api:verified"], "success": True},
            headers={"x-actor": self.actor},
        )
        self.assertEqual(resp5.status_code, 200)

        # 6. Verify final task state via API
        resp6 = client.get(f"/v1/tasks/{task_id}", headers={"x-actor": self.actor})
        self.assertEqual(resp6.status_code, 200)
        final_task = resp6.json()
        self.assertEqual(final_task["state"], "succeeded")
        self.assertEqual(final_task["evidence"], ["api:verified"])
        self.assertNotIn("lease_token", final_task)

        # 7. Foreign actor rejected with 403
        resp7 = client.get(f"/v1/tasks/{task_id}", headers={"x-actor": "mallory"})
        self.assertEqual(resp7.status_code, 403)


if __name__ == "__main__":
    unittest.main()
