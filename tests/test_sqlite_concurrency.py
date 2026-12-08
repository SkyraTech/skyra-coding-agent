"""Tests verifying SQLite thread safety and concurrency serialization in CodingStore."""
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services/coding/src"))

from skyra_coding_service.store.coding_store import CodingStore, Conflict


class SQLiteConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "concurrency_test.sqlite3"
        self.store = CodingStore(self.db_path)
        self.project_id = self.store.create_project("test_owner", "test_proj")
        all_resources = [f"file_{t}_{i}.py" for t in range(10) for i in range(10)] + [f"read_write_{i}.txt" for i in range(20)]
        self.store.set_policy("test_owner", self.project_id, "full", resources=all_resources)

    def tearDown(self):
        if hasattr(self, "store") and self.store:
            self.store.close()
        self.temp_dir.cleanup()

    def test_concurrent_task_creation_and_updates(self):
        """Verify multiple threads can concurrently create and update tasks without sqlite locking errors."""
        num_threads = 6
        tasks_per_thread = 4
        errors = []

        def worker(thread_idx):
            try:
                for i in range(tasks_per_thread):
                    task_id = self.store.create_coding_task(
                        actor="test_owner",
                        project_id=self.project_id,
                        action="write",
                        resource=f"file_{thread_idx}_{i}.py",
                        payload={"content": "abc"},
                    )
                    # Lease task
                    lease = self.store.start_coding_task(
                        actor="test_owner",
                        task_id=task_id,
                        lease_seconds=30.0,
                    )
                    # Heartbeat
                    self.store.heartbeat_coding_task(
                        actor="test_owner",
                        task_id=task_id,
                        lease_token=lease["lease_token"],
                        extension_seconds=60.0,
                    )
                    # Complete
                    self.store.complete_coding_task(
                        actor="test_owner",
                        task_id=task_id,
                        lease_token=lease["lease_token"],
                        evidence=["evidence_digest"],
                    )
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=worker, args=(t,)) for t in range(num_threads)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(errors, [], f"Encountered concurrency errors: {errors}")
        tasks = self.store.list_coding_tasks("test_owner", self.project_id)
        self.assertEqual(len(tasks), num_threads * tasks_per_thread)
        for task in tasks:
            self.assertEqual(task["state"], "succeeded")

    def test_concurrent_reads_during_writes(self):
        """Verify reads do not corrupt or crash while concurrent writes are executing."""
        stop_event = threading.Event()
        read_errors = []
        read_count = [0]

        def reader():
            while not stop_event.is_set():
                try:
                    tasks = self.store.list_coding_tasks("test_owner", self.project_id)
                    read_count[0] += 1
                except Exception as e:
                    read_errors.append(e)
                time.sleep(0.001)

        def writer():
            for i in range(12):
                self.store.create_coding_task(
                    actor="test_owner",
                    project_id=self.project_id,
                    action="write",
                    resource=f"read_write_{i}.txt",
                    payload={"index": i},
                )
                time.sleep(0.002)

        reader_thread = threading.Thread(target=reader)
        writer_thread = threading.Thread(target=writer)
        reader_thread.start()
        writer_thread.start()

        writer_thread.join()
        stop_event.set()
        reader_thread.join()

        self.assertEqual(read_errors, [])
        self.assertGreater(read_count[0], 0)

    def test_rollback_isolation_between_threads(self):
        """Verify rolling back a transaction on one thread does not affect committed writes of another."""
        barrier = threading.Barrier(2)
        errors = []
        committed_id = []

        def thread_1_rollback():
            try:
                with self.store.transaction():
                    p_id = self.store.create_project("owner1", "proj_rollback")
                    barrier.wait(timeout=5.0)
                    raise RuntimeError("Forced rollback in Thread 1")
            except RuntimeError:
                pass
            except Exception as e:
                errors.append(e)

        def thread_2_commit():
            try:
                barrier.wait(timeout=5.0)
                time.sleep(0.01)
                with self.store.transaction():
                    p_id = self.store.create_project("owner2", "proj_commit")
                    committed_id.append(p_id)
            except Exception as e:
                errors.append(e)

        t1 = threading.Thread(target=thread_1_rollback)
        t2 = threading.Thread(target=thread_2_commit)
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        self.assertEqual(errors, [])
        self.assertEqual(len(committed_id), 1)
        row_commit = self.store.db.execute("SELECT name FROM projects WHERE name = ?", ("proj_commit",)).fetchone()
        row_rollback = self.store.db.execute("SELECT name FROM projects WHERE name = ?", ("proj_rollback",)).fetchone()
        self.assertIsNotNone(row_commit)
        self.assertIsNone(row_rollback)

    def test_nested_savepoint_under_lock(self):
        """Verify reentrant transactions (savepoints) work properly under the locked connection."""
        with self.store.transaction():
            p_parent = self.store.create_project("owner1", "parent_proj")
            try:
                with self.store.transaction():
                    self.store.create_project("owner1", "nested_proj")
                    raise ValueError("Nested failure")
            except ValueError:
                pass

            p_nested_ok = self.store.create_project("owner1", "nested_success")

        parent = self.store.db.execute("SELECT name FROM projects WHERE name = ?", ("parent_proj",)).fetchone()
        nested_fail = self.store.db.execute("SELECT name FROM projects WHERE name = ?", ("nested_proj",)).fetchone()
        nested_ok = self.store.db.execute("SELECT name FROM projects WHERE name = ?", ("nested_success",)).fetchone()
        self.assertIsNotNone(parent)
        self.assertIsNone(nested_fail)
        self.assertIsNotNone(nested_ok)


if __name__ == "__main__":
    unittest.main()
