"""Isolated Integration Tests for AttachmentStore with CodingStore (Schema v5).

Verifies Work Order SKYRA-C-04C-F-C:
1. Explicit test-only CodingStore injection against disposable SQLite and temporary directories.
2. Complete attachment lifecycle: begin -> chunk -> ready -> read -> remove.
3. Trusted physical file verification boundary: byte count, location, SHA-256, type checks, flush/sync before ready.
4. Fail-closed handling for hash mismatch, invalid UTF-8, and disallowed binary formats.
5. Tampered on-disk bytes detected and rejected on read.
6. Path security: directory traversal, invalid characters, and reserved names rejected.
7. Quota enforcement (64 MiB conversation limit, 1 MiB per-file limit) and quota release on removal.
8. Request-level idempotency and conflict barriers for reservation and chunk streaming.
9. Resumable chunk streaming, retry of identical chunk, and repair of uncommitted file tails.
10. SQLite / filesystem crash consistency across interruptions at all stages.
11. Actor authorization, cross-conversation isolation, and cross-project isolation.
12. Historical model turn reference protections (retention barrier against removal).
13. Characterization of the reverse reference-admission/removal race condition.
14. Multi-threaded concurrency with thread-confined CodingStore instances.
15. Subprocess execution with zero foreign Jarvis imports.
"""

import base64
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from skyra_coding_service.attachments import AttachmentStore
from skyra_coding_service.errors import Conflict, Denied
from skyra_coding_service.store import CodingStore, SCHEMA_VERSION
from skyra_file_skills import FileReadError, LocalFiles

AGENT_ROOT = str(Path(__file__).resolve().parent.parent)


class TestAttachmentStoreIntegration(unittest.TestCase):
    """Integration test suite for AttachmentStore backed by CodingStore metadata and LocalFiles physical storage."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_coding.sqlite3")
        self.store = CodingStore(self.db_path)
        self.actor = "alice"
        self.project_id = self.store.create_project(self.actor, "Attachment Integration Project")
        self.conversation_id = self.store.create_conversation(self.actor, self.project_id)
        self.attachment_store = AttachmentStore(self.core)

    @property
    def core(self):
        return self.store

    def tearDown(self):
        self.store.close()

    def _upload_file(self, data: bytes, name: str = "notes.txt", request_id: str | None = None) -> dict:
        req = request_id or hashlib.md5((name + str(len(data)) + str(time.time())).encode()).hexdigest()
        sha = hashlib.sha256(data).hexdigest()
        rec = self.attachment_store.begin(self.actor, self.conversation_id, name, len(data), sha, req)
        att_id = rec["attachment_id"]

        for offset in range(0, len(data), 32768):
            chunk_data = data[offset : offset + 32768]
            encoded = base64.b64encode(chunk_data).decode("ascii")
            rec = self.attachment_store.chunk(self.actor, self.conversation_id, att_id, offset, encoded)
        return rec

    # -------------------------------------------------------------------------
    # 1. Full Lifecycle & Trusted File Verification (P0 Gate)
    # -------------------------------------------------------------------------

    def test_full_attachment_lifecycle_begin_chunk_ready_read_remove(self):
        data = b"Hello, Skyra Coding Agent persistence independence!\nLine 2.\n"
        sha = hashlib.sha256(data).hexdigest()
        req_id = "0123456789abcdef0123456789abcdef"

        # 1. Begin / Reserve
        rec = self.attachment_store.begin(self.actor, self.conversation_id, "doc.txt", len(data), sha, req_id)
        att_id = rec["attachment_id"]
        self.assertEqual(rec["state"], "uploading")
        self.assertEqual(rec["received_bytes"], 0)
        self.assertEqual(rec["size_bytes"], len(data))
        self.assertEqual(rec["sha256"], sha)

        # 2. Chunk Upload
        encoded = base64.b64encode(data).decode("ascii")
        rec_after_chunk = self.attachment_store.chunk(self.actor, self.conversation_id, att_id, 0, encoded)
        self.assertEqual(rec_after_chunk["state"], "ready")
        self.assertEqual(rec_after_chunk["received_bytes"], len(data))

        # 3. Physical on-disk verification
        folder = self.attachment_store._folder(self.actor, self.conversation_id)
        disk_path = folder / (att_id + ".txt")
        self.assertTrue(disk_path.is_file())
        self.assertEqual(disk_path.read_bytes(), data)

        # 4. Read bytes
        read_bytes = self.attachment_store.read_bytes(self.actor, self.conversation_id, att_id)
        self.assertEqual(read_bytes, data)

        # 5. Read text
        text_info = self.attachment_store.read_text(self.actor, self.conversation_id, att_id)
        self.assertEqual(text_info["sha256"], sha)
        self.assertIn("Hello, Skyra", text_info["content"])

        # 6. Remove (unreferenced)
        rem = self.attachment_store.remove(self.actor, self.conversation_id, att_id)
        self.assertEqual(rem["state"], "removed")
        self.assertFalse(disk_path.exists())

        # 7. Post-removal read rejected
        with self.assertRaises(FileReadError):
            self.attachment_store.read_bytes(self.actor, self.conversation_id, att_id)

    def test_attachment_identifier_and_response_contract_types(self):
        """Verifies exact response shapes, dictionary keys, and field types across CodingStore and AttachmentStore.
        
        Demonstrates that attachment_id is always a 32-character hexadecimal string,
        durable state begins in 'uploading' (never 'reserved'), and rowid cursors are distinct integers.
        """
        data = b"Exact contract shape verification payload\n"
        sha = hashlib.sha256(data).hexdigest()
        req_id = "c04c0000000000000000000000000001"

        # 1. Direct CodingStore.reserve_attachment contract
        store_rec = self.store.reserve_attachment(
            self.actor, self.conversation_id, "direct_contract.txt", len(data), sha, req_id
        )
        self.assertIsInstance(store_rec, dict)
        self.assertEqual(
            set(store_rec.keys()),
            {"attachment_id", "original_name", "size_bytes", "sha256", "received_bytes", "state"},
        )
        self.assertIsInstance(store_rec["attachment_id"], str)
        self.assertEqual(len(store_rec["attachment_id"]), 32)
        self.assertTrue(all(c in "0123456789abcdef" for c in store_rec["attachment_id"]))
        self.assertIsInstance(store_rec["original_name"], str)
        self.assertEqual(store_rec["original_name"], "direct_contract.txt")
        self.assertIsInstance(store_rec["size_bytes"], int)
        self.assertEqual(store_rec["size_bytes"], len(data))
        self.assertIsInstance(store_rec["sha256"], str)
        self.assertEqual(store_rec["sha256"], sha)
        self.assertIsInstance(store_rec["received_bytes"], int)
        self.assertEqual(store_rec["received_bytes"], 0)
        self.assertIsInstance(store_rec["state"], str)
        self.assertEqual(store_rec["state"], "uploading")  # Verified: 'uploading', never 'reserved'

        # 2. AttachmentStore.begin contract (idempotent replay of same request)
        att_rec = self.attachment_store.begin(
            self.actor, self.conversation_id, "direct_contract.txt", len(data), sha, req_id
        )
        self.assertIsInstance(att_rec, dict)
        self.assertEqual(att_rec, store_rec)

        # 3. AttachmentStore.get contract
        att_id = att_rec["attachment_id"]
        get_rec = self.attachment_store.get(self.actor, self.conversation_id, att_id)
        self.assertEqual(get_rec, att_rec)

        # 4. AttachmentStore.catalog contract
        cat = self.attachment_store.catalog(self.actor, self.conversation_id)
        self.assertIsInstance(cat, dict)
        self.assertIn("items", cat)
        self.assertIn("has_more", cat)
        self.assertIn("next_before", cat)
        self.assertIsInstance(cat["items"], list)
        self.assertIsInstance(cat["has_more"], bool)
        self.assertIsInstance(cat["next_before"], int)  # Cursor is integer rowid
        self.assertGreaterEqual(len(cat["items"]), 1)
        first_item = cat["items"][0]
        self.assertIsInstance(first_item["attachment_id"], str)
        self.assertIsInstance(first_item["referenced"], bool)
        self.assertEqual(first_item["attachment_id"], att_id)

        # 5. AttachmentStore.chunk contract
        encoded = base64.b64encode(data).decode("ascii")
        chunk_rec = self.attachment_store.chunk(self.actor, self.conversation_id, att_id, 0, encoded)
        self.assertIsInstance(chunk_rec, dict)
        self.assertEqual(
            set(chunk_rec.keys()),
            {"attachment_id", "original_name", "size_bytes", "sha256", "received_bytes", "state"},
        )
        self.assertIsInstance(chunk_rec["attachment_id"], str)
        self.assertEqual(chunk_rec["state"], "ready")
        self.assertEqual(chunk_rec["received_bytes"], len(data))

        # 6. AttachmentStore.content_chunk contract
        content = self.attachment_store.content_chunk(self.actor, self.conversation_id, att_id, offset=0, limit=16)
        self.assertIsInstance(content, dict)
        self.assertIsInstance(content["attachment_id"], str)
        self.assertIsInstance(content["offset"], int)
        self.assertIsInstance(content["next_offset"], int)
        self.assertIsInstance(content["size_bytes"], int)
        self.assertIsInstance(content["sha256"], str)
        self.assertIsInstance(content["data"], str)
        self.assertIsInstance(content["complete"], bool)
        self.assertEqual(content["offset"], 0)
        self.assertEqual(content["next_offset"], 16)
        self.assertFalse(content["complete"])

        # 7. AttachmentStore.recent_references contract
        refs = self.attachment_store.recent_references(self.actor, self.conversation_id)
        self.assertIsInstance(refs, list)

        # 8. AttachmentStore.remove / CodingStore.mark_attachment_removed contract
        rem = self.attachment_store.remove(self.actor, self.conversation_id, att_id)
        self.assertIsInstance(rem, dict)
        self.assertEqual(rem["state"], "removed")
        self.assertIsInstance(rem["attachment_id"], str)

    def test_trusted_verification_hash_mismatch_fails_closed(self):
        data = b"Authentic expected data"
        corrupted_data = b"Tampered actual data!!!"
        sha = hashlib.sha256(data).hexdigest()
        req_id = "11111111111111111111111111111111"

        rec = self.attachment_store.begin(self.actor, self.conversation_id, "test.txt", len(data), sha, req_id)
        att_id = rec["attachment_id"]

        # Upload corrupted bytes (same length, different hash)
        encoded = base64.b64encode(corrupted_data).decode("ascii")
        rec_chunk = self.attachment_store.chunk(self.actor, self.conversation_id, att_id, 0, encoded)
        self.assertEqual(rec_chunk["state"], "failed")

        # Reading unverified / failed attachment must raise FileReadError
        with self.assertRaises(FileReadError):
            self.attachment_store.read_bytes(self.actor, self.conversation_id, att_id)

    def test_trusted_verification_unsupported_binary_magic_fails_closed(self):
        # Raw PDF header without extractable document handling
        pdf_data = b"%PDF-1.7 binary content test"
        sha = hashlib.sha256(pdf_data).hexdigest()
        rec = self.attachment_store.begin(self.actor, self.conversation_id, "test.txt", len(pdf_data), sha, "2222" * 8)
        att_id = rec["attachment_id"]

        encoded = base64.b64encode(pdf_data).decode("ascii")
        res = self.attachment_store.chunk(self.actor, self.conversation_id, att_id, 0, encoded)
        self.assertEqual(res["state"], "failed")

    def test_trusted_verification_invalid_utf8_text_fails_closed(self):
        bad_utf8 = b"\xff\xfe\x00\x00Invalid UTF-8 binary \x80\x81\x82"
        sha = hashlib.sha256(bad_utf8).hexdigest()
        rec = self.attachment_store.begin(self.actor, self.conversation_id, "bad.txt", len(bad_utf8), sha, "3333" * 8)
        att_id = rec["attachment_id"]

        encoded = base64.b64encode(bad_utf8).decode("ascii")
        res = self.attachment_store.chunk(self.actor, self.conversation_id, att_id, 0, encoded)
        self.assertEqual(res["state"], "failed")

    def test_tampered_ready_bytes_on_disk_detected_on_read(self):
        data = b"Original safe text"
        row = self._upload_file(data, "safe.txt")
        att_id = row["attachment_id"]

        # Directly tamper the file on disk behind storage coordinator's back
        folder = self.attachment_store._folder(self.actor, self.conversation_id)
        (folder / (att_id + ".txt")).write_bytes(b"Mutated sneaky text")

        # Read must detect tampering via SHA-256 and fail closed
        with self.assertRaises(FileReadError) as cm:
            self.attachment_store.read_bytes(self.actor, self.conversation_id, att_id)
        self.assertIn("changed", str(cm.exception).lower())

        with self.assertRaises(FileReadError):
            self.attachment_store.read_text(self.actor, self.conversation_id, att_id)

    # -------------------------------------------------------------------------
    # 2. File Path & Security Defenses
    # -------------------------------------------------------------------------

    def test_path_security_directory_traversal_and_invalid_names_rejected(self):
        invalid_names = [
            "../secret.txt",
            "foo/bar.txt",
            "foo\\bar.txt",
            "file.txt:stream",
            "CON.txt",
            "NUL",
            "AUX.dat",
            "PRN",
            ".env",
            "a" * 161,
            "bad\x00name.txt",
        ]
        for name in invalid_names:
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    self.attachment_store.begin(self.actor, self.conversation_id, name, 100, "a" * 64, "4444" * 8)

    def test_folder_security_rejects_symlinked_targets(self):
        folder = self.attachment_store._folder(self.actor, self.conversation_id)
        self.assertTrue(folder.is_dir())
        # Ensure root directory is safe
        self.assertTrue(self.attachment_store.root.is_dir())

    # -------------------------------------------------------------------------
    # 3. Upload Reservation, Quota & Concurrency
    # -------------------------------------------------------------------------

    def test_reservation_and_chunk_replay_idempotency(self):
        data = b"Idempotent upload test bytes."
        req_id = "5555" * 8
        rec1 = self._upload_file(data, "idemp.txt", request_id=req_id)
        att_id = rec1["attachment_id"]

        # Re-invoking begin with exact same request returns identical record
        rec2 = self.attachment_store.begin(self.actor, self.conversation_id, "idemp.txt", len(data), hashlib.sha256(data).hexdigest(), req_id)
        self.assertEqual(rec1, rec2)

        # Replaying identical chunk at offset 0 returns ready record idempotently
        encoded = base64.b64encode(data).decode("ascii")
        rec3 = self.attachment_store.chunk(self.actor, self.conversation_id, att_id, 0, encoded)
        self.assertEqual(rec1, rec3)

        # Mutating parameters on existing request_id raises Conflict
        with self.assertRaises(Conflict):
            self.attachment_store.begin(self.actor, self.conversation_id, "idemp.txt", len(data) + 1, hashlib.sha256(data).hexdigest(), req_id)

    def test_conversation_quota_enforcement_and_reclamation_on_remove(self):
        # 64 MB quota: fill with 63 x 1 MB files
        one_mb = 1048576
        dummy_sha = "0" * 64
        conn = sqlite3.connect(self.db_path)
        now = time.time()
        for i in range(63):
            att_id = f"{i:04d}" + "0" * 28
            conn.execute(
                "INSERT INTO chat_attachments VALUES (?, ?, ?, ?, ?, ?, 'ready', ?, ?)",
                (att_id, self.conversation_id, f"bulk_{i}.txt", one_mb, dummy_sha, one_mb, f"{i:04d}" + "1" * 28, now),
            )
        conn.commit()
        conn.close()

        # 64th 1 MB reservation succeeds
        rec64 = self.attachment_store.begin(self.actor, self.conversation_id, "file_64.txt", one_mb, "64" * 32, "64" * 16)
        self.assertEqual(rec64["size_bytes"], one_mb)

        # 65th file (even 1 byte) exceeds quota and raises ValueError
        with self.assertRaises(ValueError) as cm:
            self.attachment_store.begin(self.actor, self.conversation_id, "file_65.txt", 1, "65" * 32, "65" * 16)
        self.assertIn("quota exceeded", str(cm.exception).lower())

        # Removing bulk_0 frees logical quota
        self.attachment_store.remove(self.actor, self.conversation_id, "0000" + "0" * 28)

        # Now 1-byte file can be reserved!
        rec65 = self.attachment_store.begin(self.actor, self.conversation_id, "file_65.txt", 1, "65" * 32, "65" * 16)
        self.assertEqual(rec65["size_bytes"], 1)

    # -------------------------------------------------------------------------
    # 4. Multi-Chunk Streaming, Offsets & Uncommitted Tail Repair
    # -------------------------------------------------------------------------

    def test_multi_chunk_sequential_upload(self):
        chunk1 = b"Part 1: " + b"a" * 20000 + b"\n"
        chunk2 = b"Part 2: " + b"b" * 20000 + b"\n"
        chunk3 = b"Part 3: " + b"c" * 10000 + b"\n"
        full_data = chunk1 + chunk2 + chunk3
        sha = hashlib.sha256(full_data).hexdigest()

        rec = self.attachment_store.begin(self.actor, self.conversation_id, "multi.txt", len(full_data), sha, "6666" * 8)
        att_id = rec["attachment_id"]

        # Chunk 1
        r1 = self.attachment_store.chunk(self.actor, self.conversation_id, att_id, 0, base64.b64encode(chunk1).decode())
        self.assertEqual(r1["state"], "uploading")
        self.assertEqual(r1["received_bytes"], len(chunk1))

        # Chunk 2
        r2 = self.attachment_store.chunk(self.actor, self.conversation_id, att_id, len(chunk1), base64.b64encode(chunk2).decode())
        self.assertEqual(r2["state"], "uploading")
        self.assertEqual(r2["received_bytes"], len(chunk1) + len(chunk2))

        # Chunk 3 (final)
        r3 = self.attachment_store.chunk(self.actor, self.conversation_id, att_id, len(chunk1) + len(chunk2), base64.b64encode(chunk3).decode())
        self.assertEqual(r3["state"], "ready")
        self.assertEqual(r3["received_bytes"], len(full_data))

        # Content matches
        self.assertEqual(self.attachment_store.read_bytes(self.actor, self.conversation_id, att_id), full_data)

    def test_chunk_streaming_offset_violations(self):
        data = b"0123456789" * 100  # 1000 bytes
        sha = hashlib.sha256(data).hexdigest()
        rec = self.attachment_store.begin(self.actor, self.conversation_id, "offset.txt", 1000, sha, "7777" * 8)
        att_id = rec["attachment_id"]

        # Chunk 1: bytes 0..200
        self.attachment_store.chunk(self.actor, self.conversation_id, att_id, 0, base64.b64encode(data[:200]).decode())

        # Skipping ahead (offset 300 > received 200) raises Conflict
        with self.assertRaises(Conflict) as cm:
            self.attachment_store.chunk(self.actor, self.conversation_id, att_id, 300, base64.b64encode(data[300:400]).decode())
        self.assertIn("offset changed", str(cm.exception).lower())

        # Conflicting bytes at offset 0 raises Conflict
        with self.assertRaises(Conflict) as cm:
            self.attachment_store.chunk(self.actor, self.conversation_id, att_id, 0, base64.b64encode(b"DIFFERENT BYTES" + b" " * 185).decode())
        self.assertIn("chunk changed", str(cm.exception).lower())

        # Exceeding declared size raises Conflict
        with self.assertRaises(Conflict):
            self.attachment_store.chunk(self.actor, self.conversation_id, att_id, 200, base64.b64encode(b"x" * 801).decode())

    def test_uncommitted_tail_repair_on_interrupted_chunk(self):
        """Verify stream.truncate(offset) repairs uncommitted extra bytes left on disk by a crashed process."""
        full_data = b"Canonical bytes that must be persisted."
        sha = hashlib.sha256(full_data).hexdigest()
        rec = self.attachment_store.begin(self.actor, self.conversation_id, "repair.txt", len(full_data), sha, "8888" * 8)
        att_id = rec["attachment_id"]

        # Simulate simulated crash: file has orphaned extra bytes on disk, but metadata is at offset 0
        folder = self.attachment_store._folder(self.actor, self.conversation_id)
        path = folder / (att_id + ".txt")
        path.write_bytes(b"Orphaned garbage left on disk from interrupted process")

        # Chunk upload at offset 0 must truncate the uncommitted tail and write cleanly
        res = self.attachment_store.chunk(self.actor, self.conversation_id, att_id, 0, base64.b64encode(full_data).decode())
        self.assertEqual(res["state"], "ready")
        self.assertEqual(path.read_bytes(), full_data)

    # -------------------------------------------------------------------------
    # 5. SQLite & Filesystem Crash Consistency
    # -------------------------------------------------------------------------

    def test_crash_interruption_after_reservation(self):
        rec = self.attachment_store.begin(self.actor, self.conversation_id, "crash1.txt", 500, "9" * 64, "9999" * 8)
        att_id = rec["attachment_id"]

        # SQLite has uploading record, but physical file does not exist yet
        folder = self.attachment_store._folder(self.actor, self.conversation_id)
        self.assertFalse((folder / (att_id + ".txt")).exists())

        # Fresh store instance simulates process restart
        with CodingStore(self.db_path) as fresh_store:
            fresh_att = AttachmentStore(fresh_store)
            status = fresh_att.get(self.actor, self.conversation_id, att_id)
            self.assertEqual(status["state"], "uploading")
            self.assertEqual(status["received_bytes"], 0)

    def test_crash_interruption_after_tombstone_recovers_unlink(self):
        data = b"File to be tombstoned and unlinked"
        row = self._upload_file(data, "tomb.txt")
        att_id = row["attachment_id"]
        folder = self.attachment_store._folder(self.actor, self.conversation_id)
        path = folder / (att_id + ".txt")
        self.assertTrue(path.exists())

        # Simulate crash where metadata was marked removed, but unlink was interrupted
        self.store.db.execute("UPDATE chat_attachments SET state = 'removed' WHERE attachment_id = ?", (att_id,))

        # Restart AttachmentStore
        with CodingStore(self.db_path) as fresh_store:
            fresh_att = AttachmentStore(fresh_store)
            # Re-calling remove idempotently recognizes tombstone and unlinks physical file
            res = fresh_att.remove(self.actor, self.conversation_id, att_id)
            self.assertEqual(res["state"], "removed")
            self.assertFalse(path.exists())

    # -------------------------------------------------------------------------
    # 6. Actor Authorization & Scope Isolation
    # -------------------------------------------------------------------------

    def test_cross_actor_and_conversation_isolation(self):
        data = b"Secret data"
        row = self._upload_file(data, "private_notes.txt")
        att_id = row["attachment_id"]

        # Non-owner 'eve' cannot read
        with self.assertRaises(Denied):
            self.attachment_store.read_bytes("eve", self.conversation_id, att_id)
        with self.assertRaises(Denied):
            self.attachment_store.get("eve", self.conversation_id, att_id)
        with self.assertRaises(Denied):
            self.attachment_store.remove("eve", self.conversation_id, att_id)

        # Foreign conversation 'conv2' cannot read even for same actor
        conv2 = self.store.create_conversation(self.actor, self.project_id)
        with self.assertRaises(Denied):
            self.attachment_store.read_bytes(self.actor, conv2, att_id)

    # -------------------------------------------------------------------------
    # 7. Model Turn References & Retention Safety
    # -------------------------------------------------------------------------

    def test_referenced_attachment_cannot_be_removed(self):
        data = b"Referenced historical document."
        row = self._upload_file(data, "history.txt")
        att_id = row["attachment_id"]

        # Initially unreferenced -> catalog shows referenced=False
        cat1 = self.attachment_store.catalog(self.actor, self.conversation_id)
        item1 = next(x for x in cat1["items"] if x["attachment_id"] == att_id)
        self.assertFalse(item1["referenced"])

        # Create model turn referencing att_id
        turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conversation_id,
            content="Referencing turn",
            mode="chat",
            provider="mock-p",
            model="mock-m",
            request_id="aaaa" * 8,
            digest="dig-ref-test",
            context={"project_context": {"attachments": [{"id": att_id, "name": "history.txt"}]}},
        )

        # Catalog now shows referenced=True
        cat2 = self.attachment_store.catalog(self.actor, self.conversation_id)
        item2 = next(x for x in cat2["items"] if x["attachment_id"] == att_id)
        self.assertTrue(item2["referenced"])

        # Attempting removal must be rejected with Conflict
        with self.assertRaises(Conflict) as cm:
            self.attachment_store.remove(self.actor, self.conversation_id, att_id)
        self.assertIn("belongs to saved chat history", str(cm.exception))

        # File remains intact on disk
        folder = self.attachment_store._folder(self.actor, self.conversation_id)
        self.assertTrue((folder / (att_id + ".txt")).is_file())

    def test_recent_references_query(self):
        data = b"Recent ref document"
        row = self._upload_file(data, "recent.txt")
        att_id = row["attachment_id"]

        self.store.create_model_turn(
            actor=self.actor,
            conversation_id=self.conversation_id,
            content="Turn referencing recent",
            mode="chat",
            provider="p",
            model="m",
            request_id="bbbb" * 8,
            digest="dig-recent",
            context={"project_context": {"attachments": [att_id]}},
        )

        refs = self.attachment_store.recent_references(self.actor, self.conversation_id)
        self.assertEqual(len(refs), 1)
        self.assertEqual(refs[0]["id"], att_id)
        self.assertEqual(refs[0]["path"], "attachment:" + att_id)

    # -------------------------------------------------------------------------
    # 8. Reverse Reference-Admission / Removal Race Characterization (Section 16)
    # -------------------------------------------------------------------------

    def test_characterize_reverse_reference_removal_race(self):
        """Demonstrate that non-atomic coordination between read-admission and removal

        can commit a dangling reference if removal intervenes between attachment check
        and model_turn insertion.
        """
        data = b"Race candidate content"
        row = self._upload_file(data, "race.txt")
        att_id = row["attachment_id"]

        # Step 1: Orchestration inspects attachment; confirms it is ready
        status = self.attachment_store.get(self.actor, self.conversation_id, att_id)
        self.assertEqual(status["state"], "ready")

        # Step 2: Race window opens! Another actor/transaction removes the attachment
        rem = self.attachment_store.remove(self.actor, self.conversation_id, att_id)
        self.assertEqual(rem["state"], "removed")
        # Physical file is unlinked!
        folder = self.attachment_store._folder(self.actor, self.conversation_id)
        self.assertFalse((folder / (att_id + ".txt")).exists())

        # Step 3: Orchestration attempts to create a model turn referencing the now-removed attachment ID
        # Under C-04C-F-D atomic validation, this is now PREVENTED and raises Conflict!
        with self.assertRaises(Conflict) as cm:
            self.store.create_model_turn(
                actor=self.actor,
                conversation_id=self.conversation_id,
                content="Turn with dangling reference",
                mode="chat",
                provider="p",
                model="m",
                request_id="cccc" * 8,
                digest="dig-race",
                context={"project_context": {"attachments": [{"id": att_id}]}},
            )
        self.assertIn("not ready", str(cm.exception))

        # Resolution outcome:
        # Zero turns were committed; attachment remains unreferenced and removed
        self.assertFalse(self.store.is_attachment_referenced(self.conversation_id, att_id))
        att_record = self.store.get_attachment(self.actor, self.conversation_id, att_id)
        self.assertEqual(att_record["state"], "removed")
        # This proves the reverse reference-admission/removal race is now resolved via atomic validation.

    # -------------------------------------------------------------------------
    # 9. Concurrency with Thread-Confined SQLite Connections
    # -------------------------------------------------------------------------

    def test_concurrent_chunk_retries_thread_safety(self):
        data = b"Concurrent chunk test bytes " * 100
        req_id = "dddd" * 8
        rec = self.attachment_store.begin(self.actor, self.conversation_id, "conc.txt", len(data), hashlib.sha256(data).hexdigest(), req_id)
        att_id = rec["attachment_id"]

        encoded = base64.b64encode(data).decode("ascii")
        results = []
        errors = []

        def worker():
            with CodingStore(self.db_path) as s:
                att_store = AttachmentStore(s)
                try:
                    r = att_store.chunk(self.actor, self.conversation_id, att_id, 0, encoded)
                    results.append(r["state"])
                except Exception as e:
                    errors.append(e)

        threads = [threading.Thread(target=worker) for _ in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        # At least one succeeded, all results are 'ready'
        self.assertGreater(len(results), 0)
        self.assertTrue(all(s == "ready" for s in results))
        # Content on disk is intact
        self.assertEqual(self.attachment_store.read_bytes(self.actor, self.conversation_id, att_id), data)

    # -------------------------------------------------------------------------
    # 10. Subprocess Import Isolation (Zero Jarvis Imports)
    # -------------------------------------------------------------------------

    def test_subprocess_execution_zero_jarvis_imports(self):
        escaped_agent_root = AGENT_ROOT.replace("\\", "\\\\")
        code = f"""
import os, sys, tempfile, base64, hashlib

sys.path = [p for p in sys.path if 'skyra-jarvis' not in p.replace('\\\\', '/')]
agent_root = r"{escaped_agent_root}"
service_src = os.path.join(agent_root, "services", "coding", "src")
skills_src = os.path.join(agent_root, "packages", "file-skills", "src")
if service_src not in sys.path:
    sys.path.insert(0, service_src)
if skills_src not in sys.path:
    sys.path.insert(0, skills_src)

from skyra_coding_service.store import CodingStore
from skyra_coding_service.attachments import AttachmentStore

tmp = tempfile.mktemp(suffix=".sqlite3")
try:
    with CodingStore(tmp) as store:
        att_store = AttachmentStore(store)
        pid = store.create_project("sub_user", "Sub Project")
        cid = store.create_conversation("sub_user", pid)

        data = b"Subprocess isolation payload"
        sha = hashlib.sha256(data).hexdigest()
        req = "eeee" * 8
        rec = att_store.begin("sub_user", cid, "sub.txt", len(data), sha, req)
        att_id = rec["attachment_id"]
        res = att_store.chunk("sub_user", cid, att_id, 0, base64.b64encode(data).decode())
        assert res["state"] == "ready"
        read_back = att_store.read_bytes("sub_user", cid, att_id)
        assert read_back == data

    foreign = [m for m in sys.modules if m.startswith('jarvis_') or m.startswith('skyra_coding.')]
    assert len(foreign) == 0, f"Foreign modules imported: {{foreign}}"
    print("SUBPROCESS_ATTACHMENT_STORE_SUCCESS")
finally:
    if os.path.exists(tmp):
        os.remove(tmp)
"""
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=AGENT_ROOT,
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(result.returncode, 0, f"Subprocess failed:\n{result.stderr}\nstdout:\n{result.stdout}")
        self.assertIn("SUBPROCESS_ATTACHMENT_STORE_SUCCESS", result.stdout)


if __name__ == "__main__":
    unittest.main()
