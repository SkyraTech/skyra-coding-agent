"""Tests for Live HTTP Review and Project Context Endpoints for SKYRA-C-28.

Validates:
1. GET /v1/projects/{pid}/workspace/tree returns scoped directory contents under Bearer auth.
2. POST /v1/agent/changesets/{cs_id}/review succeeds with 200 OK for valid controller approval.
3. POST /v1/agent/changesets/{cs_id}/review fails with 403 Forbidden for worker/automated actor.
4. POST /v1/agent/changesets/{cs_id}/rehearse executes synthetic rehearsal with 200 OK.
5. Invariant: real repository files remain strictly untouched (0 bytes modified).
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from uuid import uuid4

_HERE = os.path.dirname(os.path.abspath(__file__))
_APPS = os.path.abspath(os.path.join(_HERE, "..", ".."))
for p in [
    os.path.join(_APPS, "skyra-coding-agent", "services", "coding", "src"),
    os.path.join(_APPS, "skyra-coding-agent", "packages", "file-skills", "src"),
    os.path.join(_APPS, "skyra-jarvis", "services", "core", "src"),
    os.path.join(_APPS, "skyra-jarvis", "packages", "agent-runtime", "src"),
    os.path.join(_APPS, "skyra-jarvis", "packages", "jarvis-core", "src"),
    os.path.join(_APPS, "skyra-jarvis", "workers", "coding", "src"),
    os.path.join(_APPS, "skyra-log-hub", "services", "hub", "src"),
    os.path.join(_APPS, "skyra-log-hub", "packages", "sdk-py", "src"),
]:
    if p not in sys.path and os.path.exists(p):
        sys.path.insert(0, p)

from fastapi.testclient import TestClient

from skyra_coding_service.app import create_app
from skyra_coding_service.auth import AuthService
from skyra_coding_service.config import CodingConfig
from skyra_coding_service.container import CodingServiceContainer
from skyra_coding_service.store.coding_store import CodingStore


class TestLiveHTTPC28(unittest.TestCase):
    """Test HTTP API endpoints for C-28 review, rehearsal, and tree resolution."""

    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="skyra_c28_http_"))
        self.db_path = self.temp_dir / "coding.sqlite3"
        self.ws_dir = self.temp_dir / "analytics_repo"
        self.ws_dir.mkdir(parents=True, exist_ok=True)

        self.indexer_file = self.ws_dir / "indexer.py"
        self.initial_content = '"""Production Analytics."""\nclass EventIndexer:\n    pass\n'
        self.indexer_file.write_text(self.initial_content, encoding="utf-8")
        self.initial_sha = hashlib.sha256(self.initial_content.encode("utf-8")).hexdigest()

        self.store = CodingStore(str(self.db_path))
        self.auth_service = AuthService(dev_mode=True)
        self.controller = "ctrl_c28_http"
        self.worker = "worker_c28_http"
        _, self.ctrl_token = self.auth_service.create_principal(actor=self.controller, role="controller", token="ctrl_tok_c28")
        _, self.worker_token = self.auth_service.create_principal(actor=self.worker, role="worker", token="worker_tok_c28")

        self.cfg = CodingConfig(
            title="C28 Live HTTP Test",
            synthetic_workspace_root=str(self.temp_dir),
            allow_synthetic_delivery=True,
            dev_mode=True,
        )
        self.container = CodingServiceContainer.create(
            config=self.cfg,
            store=self.store,
            auth_service=self.auth_service,
        )

        self.proj_id = "proj_analytics"
        self.store.create_project(actor=self.controller, name="Analytics Indexer", project_id=self.proj_id)
        self.store.set_policy(actor=self.controller, project_id=self.proj_id, mode="full", resources=["indexer.py"])
        self.container.workspace_service.register_workspace(
            actor=self.controller,
            project_id=self.proj_id,
            directory=str(self.ws_dir),
        )

        self.app = create_app(container=self.container)
        self.client = TestClient(self.app)
        self.headers_controller = {"Authorization": f"Bearer {self.ctrl_token}"}
        self.headers_worker = {"Authorization": f"Bearer {self.worker_token}"}

    def tearDown(self) -> None:
        self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_01_workspace_tree_endpoint(self):
        """GET /v1/projects/{pid}/workspace/tree returns scoped files."""
        resp = self.client.get(
            f"/v1/projects/{self.proj_id}/workspace/tree?max_depth=6&max_entries=500",
            headers=self.headers_controller,
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertIn("entries", data)
        paths = [e["path"] for e in data["entries"]]
        self.assertIn("indexer.py", paths)

    def test_02_review_approval_with_valid_32hex_id(self):
        """POST /v1/agent/changesets/{cs_id}/review succeeds with 200 for controller approval."""
        conv_hex = "a0123456789abcdef0123456789abcde"
        self.store.create_conversation(actor=self.controller, project_id=self.proj_id, conversation_id=conv_hex)

        turn_id = self.store.create_model_turn(
            actor=self.controller,
            conversation_id=conv_hex,
            content="Filter query",
            mode="chat",
            provider="local_openai",
            model="mock-llama",
            request_id="req_turn_h28_01",
            digest="e" * 64,
            context={"project_id": self.proj_id},
        )
        self.store.start_model_turn(self.controller, turn_id)
        self.store.complete_model_turn(self.controller, turn_id, reply="Candidate code ready.")

        cs = self.container.agent_service.change_set_service.create_change_set(
            actor=self.controller,
            project_id=self.proj_id,
            conversation_id=conv_hex,
            turn_id=turn_id,
            request_id="req_cs_h28_01",
            candidate_proposals=[{
                "path": "indexer.py",
                "proposed_content": '"""New code."""\n',
            }],
        )

        resp = self.client.post(
            f"/v1/agent/changesets/{cs.change_set_id}/review",
            headers=self.headers_controller,
            json={
                "verdict": "approved",
                "snapshot_digest": cs.snapshot_digest,
                "feedback": "Controller approval over HTTP",
            },
        )
        self.assertEqual(resp.status_code, 200)
        review_data = resp.json()
        self.assertEqual(review_data["verdict"], "approved")

        # Now test synthetic rehearsal endpoint
        disposable_ws = self.temp_dir / "disposable_rehearsal_target"
        disposable_ws.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(self.indexer_file), str(disposable_ws / "indexer.py"))

        rehearse_resp = self.client.post(
            f"/v1/agent/changesets/{cs.change_set_id}/rehearse",
            headers=self.headers_controller,
            json={"target_workspace": str(disposable_ws)},
        )
        self.assertEqual(rehearse_resp.status_code, 200)
        journal = rehearse_resp.json()
        self.assertEqual(journal["state"], "delivered")

        # Invariant check: real repo unchanged
        self.assertEqual(self.indexer_file.read_text(encoding="utf-8"), self.initial_content)

    def test_03_review_approval_with_worker_token_returns_403(self):
        """POST /v1/agent/changesets/{cs_id}/review returns 403 Forbidden for worker actor."""
        conv_hex = "f0123456789abcdef0123456789abcde"
        self.store.create_conversation(actor=self.controller, project_id=self.proj_id, conversation_id=conv_hex)

        turn_id = self.store.create_model_turn(
            actor=self.controller,
            conversation_id=conv_hex,
            content="Worker test",
            mode="chat",
            provider="local_openai",
            model="mock-llama",
            request_id="req_turn_h28_02",
            digest="f" * 64,
            context={"project_id": self.proj_id},
        )
        self.store.start_model_turn(self.controller, turn_id)
        self.store.complete_model_turn(self.controller, turn_id, reply="Code ready.")

        cs = self.container.agent_service.change_set_service.create_change_set(
            actor=self.controller,
            project_id=self.proj_id,
            conversation_id=conv_hex,
            turn_id=turn_id,
            request_id="req_cs_h28_02",
            candidate_proposals=[{
                "path": "indexer.py",
                "proposed_content": '"""Worker proposal."""\n',
            }],
        )

        resp = self.client.post(
            f"/v1/agent/changesets/{cs.change_set_id}/review",
            headers=self.headers_worker,
            json={
                "verdict": "approved",
                "snapshot_digest": cs.snapshot_digest,
                "feedback": "Should fail",
            },
        )
        self.assertEqual(resp.status_code, 403)


if __name__ == "__main__":
    unittest.main()
