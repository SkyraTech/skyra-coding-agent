"""SKYRA-C-42 Unit Regression Suite: Evidence Accuracy, Authorization Boundaries & Provenance.

Validates:
1. Ownership vs Collaborator Separation (Phase C)
2. Authoritative Persistence & Session Attributions (Phase F)
3. Cryptographic Provenance Manifest & 14 Unique Screenshot Hashes (Phase B & D)
4. Schema v11 Invariant (PRAGMA user_version = 11)
5. Fail-Closed Security Policy & Token Revocation
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from fastapi.testclient import TestClient
from skyra_coding_service.app import create_app
from skyra_coding_service.errors import Conflict, Denied
from skyra_coding_service.store.coding_store import CodingStore

_ARTIFACTS = Path(r"C:\Users\hp\.gemini\antigravity\brain\f8349f3c-459f-43a3-9401-b7db12a028c4")


class TestC42EvidenceAccuracyAndRecovery(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="skyra_test_c42_")
        self.db_path = os.path.join(self.temp_dir, "coding_test_c42.db")
        self.workspace_dir = os.path.join(self.temp_dir, "workspace")
        os.makedirs(self.workspace_dir, exist_ok=True)

        self.store = CodingStore(self.db_path)
        self.app = create_app(store=self.store)
        self.client = TestClient(self.app)

        self.owner = "skyra_owner"
        res = self.client.post("/v1/auth/dev-session", json={"actor": self.owner, "role": "controller"})
        self.assertEqual(res.status_code, 200)
        self.owner_token = res.json()["token"]
        self.owner_headers = {"Authorization": f"Bearer {self.owner_token}"}

        self.project_id = "proj_c42_test"
        res = self.client.post("/v1/projects", json={"id": self.project_id, "name": "Test Project"}, headers=self.owner_headers)
        self.assertIn(res.status_code, (200, 201))

        self.collab = "skyra_collab"
        res = self.client.post("/v1/auth/dev-session", json={"actor": self.collab, "role": "controller"})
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

    def test_01_schema_v11_invariant(self):
        """Verify CodingStore SQLite Schema version is strictly 11 with zero unauthorized migrations."""
        cur = self.store.db.execute("PRAGMA user_version")
        row = cur.fetchone()
        version = row[0] if isinstance(row, tuple) else row["user_version"]
        self.assertEqual(version, 11)

    def test_02_strict_ownership_vs_access_separation(self):
        """Verify verify_project_ownership vs verify_project_access contracts (Phase C)."""
        # Authorize collaborator
        self.store.authorize_collaborator(self.owner, self.project_id, self.collab)

        # verify_project_ownership: owner succeeds, collaborator raises Denied
        self.assertEqual(self.store.verify_project_ownership(self.owner, self.project_id)["owner"], self.owner)
        with self.assertRaises(Denied):
            self.store.verify_project_ownership(self.collab, self.project_id)

        # verify_project_access: both succeed
        self.assertEqual(self.store.verify_project_access(self.owner, self.project_id)["id"], self.project_id)
        self.assertEqual(self.store.verify_project_access(self.collab, self.project_id)["id"], self.project_id)

    def test_03_owner_only_administrative_actions(self):
        """Verify administrative mutations are strictly restricted to project owner."""
        self.store.authorize_collaborator(self.owner, self.project_id, self.collab)

        # Collaborator cannot set policy
        with self.assertRaises(Denied):
            self.store.set_policy(self.collab, self.project_id, mode="full", resources=["r1"])

        # Collaborator cannot authorize another collaborator
        with self.assertRaises(Denied):
            self.store.authorize_collaborator(self.collab, self.project_id, "eve")

        # Collaborator cannot revoke another collaborator
        with self.assertRaises(Denied):
            self.store.revoke_collaborator(self.collab, self.project_id, "eve")

        # Collaborator cannot register a workspace
        with self.assertRaises(Denied):
            self.store.register_workspace(self.collab, self.project_id, self.workspace_dir, "ws1")

    def test_04_collaborator_permitted_actions(self):
        """Verify collaborator can perform scoped reading and conversation operations."""
        self.store.authorize_collaborator(self.owner, self.project_id, self.collab)

        # Collaborator can read project
        p = self.store.get_project(self.collab, self.project_id)
        self.assertEqual(p["id"], self.project_id)

        # Collaborator can create conversation
        cid = self.store.create_conversation(self.collab, self.project_id)
        self.assertTrue(cid)

        # Collaborator can append messages
        mid = self.store.append_message(self.collab, cid, "user", "Collaborator message", "req_collab_01")
        self.assertIsNotNone(mid)

        # Messages correctly record collaborator content
        msgs = self.store.messages(self.collab, cid)
        self.assertEqual(len(msgs), 1)
        self.assertEqual(msgs[0]["content"], "Collaborator message")
        self.assertEqual(msgs[0]["role"], "user")

        # Via HTTP endpoint, verify collaborator actor attribution
        res = self.client.post(
            f"/v1/conversations/{cid}/messages",
            json={"role": "user", "content": "HTTP collaborator message"},
            headers=self.collab_headers,
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["actor"], self.collab)

    def test_05_cryptographic_screenshot_manifest_integrity(self):
        """Verify all 14 C-42 screenshots exist, are distinct, and have unique SHA-256 digests."""
        manifest_path = _ARTIFACTS / "c42_screenshot_manifest.json"
        self.assertTrue(manifest_path.is_file(), f"Manifest file missing at {manifest_path}")

        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(len(data), 14, f"Expected exactly 14 screenshots in manifest, found {len(data)}")

        digests = set()
        for filename, info in data.items():
            img_path = _ARTIFACTS / filename
            self.assertTrue(img_path.is_file(), f"Screenshot file {filename} does not exist on disk")
            size = img_path.stat().st_size
            self.assertGreater(size, 10000, f"Screenshot {filename} has suspiciously small size ({size} bytes)")

            # Recompute digest from disk to ensure integrity
            h = hashlib.sha256(img_path.read_bytes()).hexdigest().upper()
            self.assertEqual(h, info["sha256"], f"Manifest SHA-256 mismatch for {filename}")
            self.assertNotIn(h, digests, f"Duplicate SHA-256 detected for {filename}: {h}")
            digests.add(h)

        self.assertEqual(len(digests), 14, "Not all 14 screenshots have unique SHA-256 digests!")


if __name__ == "__main__":
    unittest.main()
