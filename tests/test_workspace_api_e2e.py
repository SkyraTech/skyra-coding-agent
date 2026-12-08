"""E2E API test suite for Workspace Management, Source Inspection & Attachments (SKYRA-C-06)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_APPS = os.path.abspath(os.path.join(_HERE, "..", ".."))
for p in [
    os.path.join(_APPS, "skyra-coding-agent", "services", "coding", "src"),
    os.path.join(_APPS, "skyra-coding-agent", "packages", "file-skills", "src"),
    os.path.join(_APPS, "skyra-jarvis", "services", "core", "src"),
    os.path.join(_APPS, "skyra-jarvis", "packages", "agent-runtime", "src"),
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


class WorkspaceApiE2ETests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.temp_root = Path(self.temp_dir.name).resolve()

        # Database
        self.db_path = self.temp_root / "test_api_ws.sqlite3"
        self.store = CodingStore(self.db_path)

        # Allowed synthetic root
        self.synth_root = self.temp_root / "synthetic_workspaces"
        self.synth_root.mkdir(parents=True, exist_ok=True)

        # Auth
        self.auth = AuthService()
        _, self.controller_tok = self.auth.create_principal("alice", "controller")
        _, self.worker_tok = self.auth.create_principal("bob_worker", "worker")
        _, self.reviewer_tok = self.auth.create_principal("charlie_rev", "human_reviewer")

        # Container & App
        self.config = CodingConfig(
            db_path=self.db_path,
            synthetic_workspace_root=self.synth_root,
        )
        self.container = CodingServiceContainer.create(
            config=self.config,
            store=self.store,
            auth_service=self.auth,
        )
        self.app = create_app(container=self.container)
        self.client = TestClient(self.app)

        # Create Project
        self.project_id = self.store.create_project("alice", "api_proj")
        self.store.set_policy("alice", self.project_id, "full", resources=[])

        # Create Conversation
        self.chat_id = self.store.create_conversation("alice", self.project_id, "e" * 32)

        # Create workspace files
        self.ws_dir = self.synth_root / "api_workspace"
        self.ws_dir.mkdir(parents=True, exist_ok=True)

        (self.ws_dir / "app.py").write_text(
            '"""Main API application."""\nfrom typing import Dict\n\ndef greet(name: str) -> str:\n    return f"Hello, {name}"\n\nclass Server:\n    def start(self):\n        pass\n',
            encoding="utf-8",
        )
        (self.ws_dir / "index.ts").write_text(
            'export interface Config { debug: boolean; }\nexport class Client {}\nexport function connect(): void {}\n',
            encoding="utf-8",
        )
        (self.ws_dir / "pyproject.toml").write_text(
            '[project]\nname = "my-api"\ndependencies = ["fastapi", "uvicorn"]\n',
            encoding="utf-8",
        )
        (self.ws_dir / "binary.dat").write_bytes(b"\x00\x01\x02\x03\x04")

    def tearDown(self):
        self.container.close()
        if hasattr(self, "store") and self.store:
            self.store.close()
        self.temp_dir.cleanup()

    def test_01_workspace_registration_and_drift_lifecycle(self):
        """Register workspace, inspect details and summary."""
        # 1. Register workspace
        reg_resp = self.client.post(
            f"/v1/projects/{self.project_id}/workspace",
            headers={"Authorization": f"Bearer {self.controller_tok}"},
            json={"directory": str(self.ws_dir)},
        )
        self.assertEqual(reg_resp.status_code, 201)
        self.assertEqual(reg_resp.json()["project"], self.project_id)

        # 2. Get workspace info
        info_resp = self.client.get(
            f"/v1/projects/{self.project_id}/workspace",
            headers={"Authorization": f"Bearer {self.controller_tok}"},
        )
        self.assertEqual(info_resp.status_code, 200)
        self.assertFalse(info_resp.json()["drifted"])

        # 3. Get summary
        sum_resp = self.client.get(
            f"/v1/projects/{self.project_id}/workspace/summary",
            headers={"Authorization": f"Bearer {self.controller_tok}"},
        )
        self.assertEqual(sum_resp.status_code, 200)
        sum_data = sum_resp.json()
        self.assertEqual(sum_data["project_id"], self.project_id)
        self.assertGreaterEqual(sum_data["total_files"], 3)
        self.assertIn("pyproject.toml", sum_data["manifests_detected"])

    def test_02_file_tree_source_reading_and_search(self):
        """Browse tree, read source file lines, and search content."""
        # Register first
        self.client.post(
            f"/v1/projects/{self.project_id}/workspace",
            headers={"Authorization": f"Bearer {self.controller_tok}"},
            json={"directory": str(self.ws_dir)},
        )

        # 1. File tree
        tree_resp = self.client.get(
            f"/v1/projects/{self.project_id}/workspace/tree",
            headers={"Authorization": f"Bearer {self.controller_tok}"},
        )
        self.assertEqual(tree_resp.status_code, 200)
        entries = [e["path"] for e in tree_resp.json()["entries"]]
        self.assertIn("app.py", entries)
        self.assertIn("index.ts", entries)

        # 2. Read source file
        file_resp = self.client.get(
            f"/v1/projects/{self.project_id}/workspace/file",
            headers={"Authorization": f"Bearer {self.controller_tok}"},
            params={"path": "app.py", "start_line": 1, "max_lines": 50},
        )
        self.assertEqual(file_resp.status_code, 200)
        file_data = file_resp.json()
        self.assertEqual(file_data["path"], "app.py")
        self.assertEqual(file_data["language"], "Python")
        self.assertIn("def greet", file_data["content"])

        # 3. Search workspace
        search_resp = self.client.get(
            f"/v1/projects/{self.project_id}/workspace/search",
            headers={"Authorization": f"Bearer {self.controller_tok}"},
            params={"query": "Server"},
        )
        self.assertEqual(search_resp.status_code, 200)
        matches = search_resp.json()["content_matches"]
        self.assertIn("app.py", [m["path"] for m in matches])

    def test_03_source_intelligence_languages_symbols_and_deps(self):
        """Inspect language breakdown, file symbols, and dependency manifests."""
        self.client.post(
            f"/v1/projects/{self.project_id}/workspace",
            headers={"Authorization": f"Bearer {self.controller_tok}"},
            json={"directory": str(self.ws_dir)},
        )

        # 1. Languages
        lang_resp = self.client.get(
            f"/v1/projects/{self.project_id}/workspace/languages",
            headers={"Authorization": f"Bearer {self.controller_tok}"},
        )
        self.assertEqual(lang_resp.status_code, 200)
        langs = {l["language"]: l for l in lang_resp.json()["languages"]}
        self.assertIn("Python", langs)
        self.assertIn("TypeScript", langs)

        # 2. Symbols from app.py (AST)
        sym_resp = self.client.get(
            f"/v1/projects/{self.project_id}/workspace/symbols",
            headers={"Authorization": f"Bearer {self.controller_tok}"},
            params={"path": "app.py"},
        )
        self.assertEqual(sym_resp.status_code, 200)
        sym_data = sym_resp.json()
        self.assertEqual(sym_data["scanner"], "python_ast")
        class_names = [c["name"] for c in sym_data["classes"]]
        self.assertIn("Server", class_names)
        func_names = [f["name"] for f in sym_data["functions"]]
        self.assertIn("greet", func_names)

        # 3. Dependencies
        dep_resp = self.client.get(
            f"/v1/projects/{self.project_id}/workspace/dependencies",
            headers={"Authorization": f"Bearer {self.controller_tok}"},
        )
        self.assertEqual(dep_resp.status_code, 200)
        manifests = dep_resp.json()["manifests"]
        self.assertIn("pyproject.toml", manifests)

    def test_04_attachments_and_model_turn_context(self):
        """Link workspace file as attachment, check freshness, and retrieve project context."""
        self.client.post(
            f"/v1/projects/{self.project_id}/workspace",
            headers={"Authorization": f"Bearer {self.controller_tok}"},
            json={"directory": str(self.ws_dir)},
        )

        # 1. Link attachment
        link_resp = self.client.post(
            f"/v1/conversations/{self.chat_id}/workspace-attachments",
            headers={"Authorization": f"Bearer {self.controller_tok}"},
            json={"path": "app.py"},
        )
        self.assertEqual(link_resp.status_code, 201)
        att_data = link_resp.json()
        att_id = att_data["attachment_id"]
        self.assertEqual(att_data["original_name"], "app.py")
        self.assertEqual(att_data["state"], "ready")

        # 2. Check freshness
        fresh_resp = self.client.get(
            f"/v1/conversations/{self.chat_id}/workspace-attachments/{att_id}/freshness",
            headers={"Authorization": f"Bearer {self.controller_tok}"},
        )
        self.assertEqual(fresh_resp.status_code, 200)
        self.assertEqual(fresh_resp.json()["status"], "fresh")

        # 3. Get model turn project context
        ctx_resp = self.client.get(
            f"/v1/conversations/{self.chat_id}/project-context",
            headers={"Authorization": f"Bearer {self.controller_tok}"},
        )
        self.assertEqual(ctx_resp.status_code, 200)
        proj_ctx = ctx_resp.json()["project_context"]
        self.assertEqual(proj_ctx["project_id"], self.project_id)
        self.assertEqual(len(proj_ctx["attachments"]), 1)
        self.assertEqual(proj_ctx["attachments"][0]["id"], att_id)

    def test_05_negative_security_gates(self):
        """Verify strict authorization, path validation, and binary rejection."""
        # 1. Unauthenticated -> 401
        unauth_resp = self.client.get(f"/v1/projects/{self.project_id}/workspace")
        self.assertEqual(unauth_resp.status_code, 401)

        # 2. Worker attempting to register workspace -> 403
        worker_resp = self.client.post(
            f"/v1/projects/{self.project_id}/workspace",
            headers={"Authorization": f"Bearer {self.worker_tok}"},
            json={"directory": str(self.ws_dir)},
        )
        self.assertEqual(worker_resp.status_code, 403)

        # 3. Directory outside synthetic root -> 403
        outside_dir = self.temp_root / "forbidden_outside"
        outside_dir.mkdir()
        outside_resp = self.client.post(
            f"/v1/projects/{self.project_id}/workspace",
            headers={"Authorization": f"Bearer {self.controller_tok}"},
            json={"directory": str(outside_dir)},
        )
        self.assertEqual(outside_resp.status_code, 403)

        # Register valid workspace for file checks
        self.client.post(
            f"/v1/projects/{self.project_id}/workspace",
            headers={"Authorization": f"Bearer {self.controller_tok}"},
            json={"directory": str(self.ws_dir)},
        )

        # 4. Path traversal attempt -> 400
        traversal_resp = self.client.get(
            f"/v1/projects/{self.project_id}/workspace/file",
            headers={"Authorization": f"Bearer {self.controller_tok}"},
            params={"path": "../secret.txt"},
        )
        self.assertEqual(traversal_resp.status_code, 400)

        # 5. Binary file read attempt -> 400
        bin_resp = self.client.get(
            f"/v1/projects/{self.project_id}/workspace/file",
            headers={"Authorization": f"Bearer {self.controller_tok}"},
            params={"path": "binary.dat"},
        )
        self.assertEqual(bin_resp.status_code, 400)


if __name__ == "__main__":
    unittest.main()
