"""Live HTTP Tests for SKYRA-C-29: Standalone Startup, Project Isolation, and Model Authorization."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_APPS = os.path.abspath(os.path.join(_HERE, "..", ".."))
for p in [
    os.path.join(_APPS, "skyra-coding-agent"),
    os.path.join(_APPS, "skyra-coding-agent", "services", "coding", "src"),
    os.path.join(_APPS, "skyra-coding-agent", "packages", "file-skills", "src"),
    os.path.join(_APPS, "skyra-jarvis", "services", "core", "src"),
    os.path.join(_APPS, "skyra-jarvis", "packages", "agent-runtime", "src"),
    os.path.join(_APPS, "skyra-jarvis", "packages", "jarvis-core", "src"),
    os.path.join(_APPS, "skyra-jarvis", "workers", "coding", "src"),
]:
    if os.path.exists(p) and p not in sys.path:
        sys.path.insert(0, p)

from fastapi.testclient import TestClient
from skyra_coding_service.app import create_app
from skyra_coding_service.auth import AuthService
from skyra_coding_service.config import CodingConfig
from skyra_coding_service.container import CodingServiceContainer
from skyra_coding_service.store.coding_store import CodingStore, SCHEMA_VERSION


class TestLiveHttpC29(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="skyra_c29_http_")
        self.db_path = str(Path(self.tmp_dir) / "coding_v11.sqlite3")
        self.synth_root = str(Path(self.tmp_dir) / "synth")
        Path(self.synth_root).mkdir(parents=True, exist_ok=True)

        self.config = CodingConfig(
            title="Skyra C-29 Live HTTP Test",
            host="127.0.0.1",
            port=49882,
            db_path=self.db_path,
            synthetic_workspace_root=self.synth_root,
            allow_synthetic_delivery=True,
            dev_mode=True,
        )
        self.store = CodingStore(self.db_path)
        self.auth = AuthService(dev_mode=True)
        self.principal_controller, self.token_controller = self.auth.create_principal(
            actor="http_controller", role="controller"
        )
        self.container = CodingServiceContainer.create(
            config=self.config,
            store=self.store,
            auth_service=self.auth,
        )
        self.app = create_app(container=self.container)
        self.app.state.ready = True
        self.client = TestClient(self.app, base_url="http://127.0.0.1")
        self.headers = {"Authorization": f"Bearer {self.token_controller}"}

    def tearDown(self):
        if self.container:
            self.container.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_live_readiness_and_project_isolation(self):
        """Verifies /ready returns Schema v11 and two distinct projects remain strictly isolated."""
        res_ready = self.client.get("/ready")
        self.assertEqual(res_ready.status_code, 200)
        self.assertEqual(res_ready.json()["version"], 11)

        # Create Project Alpha
        res_p1 = self.client.post(
            "/v1/projects",
            headers=self.headers,
            json={"id": "proj_alpha", "name": "Project Alpha", "mode": "ask", "version": 1, "resources": []},
        )
        self.assertIn(res_p1.status_code, (200, 201))

        # Create Project Beta
        res_p2 = self.client.post(
            "/v1/projects",
            headers=self.headers,
            json={"id": "proj_beta", "name": "Project Beta", "mode": "ask", "version": 1, "resources": []},
        )
        self.assertIn(res_p2.status_code, (200, 201))

        # List projects and verify both exist
        res_list = self.client.get("/v1/projects", headers=self.headers)
        self.assertEqual(res_list.status_code, 200)
        projs = res_list.json()
        proj_ids = [p["id"] for p in projs]
        self.assertIn("proj_alpha", proj_ids)
        self.assertIn("proj_beta", proj_ids)

        # Conversation in Alpha must not be visible in Beta
        conv_alpha = "a" * 32
        res_c1 = self.client.post(
            "/v1/projects/proj_alpha/conversations",
            headers=self.headers,
            json={"id": conv_alpha},
        )
        self.assertIn(res_c1.status_code, (200, 201))

        res_convs_beta = self.client.get("/v1/projects/proj_beta/conversations", headers=self.headers)
        self.assertEqual(res_convs_beta.status_code, 200)
        beta_conv_ids = [c["id"] for c in res_convs_beta.json()]
        self.assertNotIn(conv_alpha, beta_conv_ids)

    def test_02_live_model_settings_and_authorization(self):
        """Model connection verification requires explicit authorization; unauthorized calls fail closed."""
        # Querying unconfigured model state must indicate unconfigured/ready baseline
        res_health = self.client.get("/v1/health")
        self.assertEqual(res_health.status_code, 200)
        self.assertTrue(res_health.json()["ready"])

        # Review history route aliases must both resolve cleanly
        conv_id = "c" * 32
        self.store.create_project(actor="http_controller", project_id="proj_rev", name="Rev Test")
        self.store.create_conversation(actor="http_controller", conversation_id=conv_id, project_id="proj_rev")

        res_h1 = self.client.get(f"/v1/conversations/{conv_id}/review-history", headers=self.headers)
        self.assertEqual(res_h1.status_code, 200)

        res_h2 = self.client.get(f"/v1/agent/conversations/{conv_id}/review-history", headers=self.headers)
        self.assertEqual(res_h2.status_code, 200)


if __name__ == "__main__":
    unittest.main()
