"""Live HTTP Integration and Protocol Verification Test Suite for SKYRA-C-20.

Exercises complete 19-step HTTP lifecycle:
1. Health check (GET /healthz)
2. Tool registry query (GET /v1/agent/tools) - verifies tools #10 and #11
3. Model adapter config query (GET /v1/agent/model/config)
4. Model adapter config update (POST /v1/agent/model/config)
5. Project E setup with payment gateway & webhook files
6. Conversation initialization (POST /v1/projects/{project_id}/conversations)
7. Workspace tree query (GET /v1/projects/{project_id}/workspace/tree)
8. Workspace symbols inspection (GET /v1/projects/{project_id}/workspace/symbols)
9. Agent run 1 on Project E (POST /v1/agent/runs)
10. Change set verification in sandbox (POST /v1/agent/changesets/{cs_id}/verify)
11. Review package inspection (GET /v1/agent/changesets/{cs_id}/review-package)
12. Unapproved delivery rehearsal rejected (403 CodingDenied)
13. Human reviewer requests revision (POST /v1/agent/changesets/{cs_id}/review)
14. Conversation review history inspection (GET /v1/conversations/{conv_id}/review-history)
15. Agent run 2 producing revised CS2 (POST /v1/agent/runs)
16. Change set lineage inspection (GET /v1/agent/changesets/{cs_id}/history)
17. Rehearsal on superseded change set blocked (403 / 409)
18. Authoritative approval of CS2 (POST /v1/agent/changesets/{cs_id}/review)
19. Synthetic delivery rehearsal execution for approved CS2 (POST /v1/agent/changesets/{cs_id}/rehearse)
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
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


class TestLiveHTTPC20(unittest.TestCase):
    """Complete 19-step HTTP lifecycle integration tests for SKYRA-C-20."""

    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="skyra_c20_http_"))
        self.db_path = self.temp_dir / "coding.sqlite3"
        self.synth_root = self.temp_dir / "synthetic"
        self.synth_root.mkdir(parents=True, exist_ok=True)
        self.ws_dir = self.synth_root / "workspace"
        self.ws_dir.mkdir(parents=True, exist_ok=True)

        self.actor = "skyra_c20_dev"
        self.project_id = "e" * 32
        self.conv_id = uuid4().hex

        # Setup Project E source files
        svc_dir = self.ws_dir / "services"
        svc_dir.mkdir(parents=True, exist_ok=True)
        self.initial_svc = svc_dir / "payment_gateway.py"
        self.initial_svc.write_text('"""Payment gateway service stub."""\n\ndef process_payment(amount: float, currency: str) -> dict:\n    return {"status": "unprocessed"}\n\ndef validate_webhook(payload: dict, signature: str) -> bool:\n    return bool(signature)\n', encoding="utf-8")

        test_dir = self.ws_dir / "tests"
        test_dir.mkdir(parents=True, exist_ok=True)
        self.initial_test = test_dir / "test_payment_gateway.py"
        self.initial_test.write_text('"""Payment gateway test stub."""\nfrom services.payment_gateway import process_payment, validate_webhook\n\ndef test_stub():\n    assert process_payment(10.0, "USD")["status"] == "unprocessed"\n', encoding="utf-8")

        self.store = CodingStore(self.db_path)
        self.auth_service = AuthService(dev_mode=True)
        _, self.dev_token = self.auth_service.create_principal(actor=self.actor, role="controller", token="dev_token_c20")
        _, self.reviewer_token = self.auth_service.create_principal(actor=self.actor, role="controller", token="dev_token_rev_c20")

        self.dev_headers = {"Authorization": f"Bearer {self.dev_token}"}

        self.config = CodingConfig(
            title="Skyra C-20 Live Test",
            synthetic_workspace_root=str(self.synth_root),
            allow_synthetic_delivery=True,
            dev_mode=True,
        )
        self.container = CodingServiceContainer.create(
            config=self.config,
            store=self.store,
            auth_service=self.auth_service,
        )
        self.app = create_app(container=self.container)
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        try:
            self.container.close()
        except Exception:
            pass
        if os.path.exists(self.temp_dir):
            shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_complete_c20_19step_http_lifecycle(self) -> None:
        """Run through all 19 C-20 HTTP lifecycle steps sequentially."""
        # Step 1: Health check
        r = self.client.get("/healthz")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "ok")

        # Step 2: Tool registry listing
        r = self.client.get("/v1/agent/tools", headers=self.dev_headers)
        self.assertEqual(r.status_code, 200)
        tools = r.json()
        tool_names = [t["name"] for t in tools]
        self.assertIn("workspace_discover_structure", tool_names)
        self.assertIn("workspace_analyze_impact", tool_names)

        # Step 3: Model config query
        r = self.client.get("/v1/agent/model/config", headers=self.dev_headers)
        self.assertEqual(r.status_code, 200)
        cfg = r.json()
        self.assertIn("mode", cfg)
        self.assertEqual(cfg["mode"], "deterministic")

        # Step 4: Model config update (loopback local mock)
        r = self.client.post(
            "/v1/agent/model/config",
            headers=self.dev_headers,
            json={
                "mode": "deterministic",
                "model_id": "deterministic-v11",
                "enabled": True,
            },
        )
        self.assertEqual(r.status_code, 200)

        # Step 5: Project E setup & workspace registration
        self.store.create_project(actor=self.actor, name="Project E - Payment Gateway", project_id=self.project_id)
        self.store.set_policy(
            actor=self.actor,
            project_id=self.project_id,
            mode="full",
            resources=["services/payment_gateway.py", "tests/test_payment_gateway.py"],
        )
        self.container.workspace_service.register_workspace(
            actor=self.actor,
            project_id=self.project_id,
            directory=str(self.ws_dir),
        )

        # Step 6: Create conversation
        r = self.client.post(
            f"/v1/projects/{self.project_id}/conversations",
            headers=self.dev_headers,
            json={"id": self.conv_id},
        )
        self.assertEqual(r.status_code, 201)

        # Step 7: Workspace tree query
        r = self.client.get(f"/v1/projects/{self.project_id}/workspace/tree", headers=self.dev_headers)
        self.assertEqual(r.status_code, 200)
        tree = r.json()
        tree_paths = [e["path"] for e in tree.get("entries", [])]
        self.assertTrue(any("payment_gateway.py" in p for p in tree_paths))

        # Step 8: Workspace symbols query
        r = self.client.get(
            f"/v1/projects/{self.project_id}/workspace/symbols?path=services/payment_gateway.py",
            headers=self.dev_headers,
        )
        self.assertEqual(r.status_code, 200)
        syms = r.json()
        fn_names = [f["name"] for f in syms.get("functions", [])]
        self.assertIn("process_payment", fn_names)

        # Step 9: Agent run 1 on Project E
        r = self.client.post(
            "/v1/agent/runs",
            headers=self.dev_headers,
            json={
                "project_id": self.project_id,
                "conversation_id": self.conv_id,
                "message": "Create multi-file proposal change set for payment gateway and webhook test suite",
                "request_id": "c20_run_step9",
            },
        )
        self.assertEqual(r.status_code, 200)
        run1 = r.json()
        self.assertEqual(run1["state"], "completed")
        cs1_id = f"cs_{run1['turn_id']}"

        # Step 10: Verify CS1 in sandbox
        r = self.client.post(f"/v1/agent/changesets/{cs1_id}/verify", headers=self.dev_headers)
        self.assertEqual(r.status_code, 200)
        v1 = r.json()
        self.assertEqual(v1["status"], "verified")

        # Step 11: Get review package for CS1
        r = self.client.get(f"/v1/agent/changesets/{cs1_id}/review-package", headers=self.dev_headers)
        self.assertEqual(r.status_code, 200)
        pkg1 = r.json()
        cs1_digest = pkg1["snapshot_digest"]
        self.assertEqual(len(cs1_digest), 64)

        # Step 12: Premature delivery rehearsal rejected (403 CodingDenied)
        r = self.client.post(
            f"/v1/agent/changesets/{cs1_id}/rehearse",
            headers=self.dev_headers,
            json={"target_workspace": str(self.ws_dir)},
        )
        self.assertEqual(r.status_code, 403)
        self.assertIn("approved", r.json()["detail"].lower())

        # Step 13: Human reviewer requests revision
        r = self.client.post(
            f"/v1/agent/changesets/{cs1_id}/review",
            headers=self.dev_headers,
            json={
                "verdict": "revision_requested",
                "snapshot_digest": cs1_digest,
                "feedback": "Please add fee calculation and fee rate parameter to process_payment.",
                "reviewer_role": "controller",
            },
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["verdict"], "revision_requested")

        # Step 14: Inspect review history
        r = self.client.get(f"/v1/conversations/{self.conv_id}/review-history", headers=self.dev_headers)
        self.assertEqual(r.status_code, 200)
        revs = r.json()
        self.assertGreater(len(revs), 0)
        self.assertEqual(revs[-1]["verdict"], "revision_requested")

        # Step 15: Agent run 2 producing revised CS2
        r = self.client.post(
            "/v1/agent/runs",
            headers=self.dev_headers,
            json={
                "project_id": self.project_id,
                "conversation_id": self.conv_id,
                "message": "Revised multi-file proposal change set for payment gateway with fee calculation",
                "request_id": "c20_run_step15",
            },
        )
        self.assertEqual(r.status_code, 200)
        run2 = r.json()
        self.assertEqual(run2["state"], "completed")
        cs2_id = f"cs_{run2['turn_id']}"

        # Step 16: Inspect change set lineage
        r = self.client.get(f"/v1/agent/changesets/{cs2_id}/history", headers=self.dev_headers)
        self.assertEqual(r.status_code, 200)
        hist2 = r.json()
        self.assertEqual(hist2["revision_index"], 2)
        self.assertEqual(hist2["supersedes_change_set_id"], cs1_id)

        # Step 17: Rehearsal of superseded CS1 strictly blocked
        r = self.client.post(
            f"/v1/agent/changesets/{cs1_id}/rehearse",
            headers=self.dev_headers,
            json={"target_workspace": str(self.ws_dir)},
        )
        self.assertIn(r.status_code, (403, 409))

        # Step 18: Authoritative review approval of CS2
        r = self.client.get(f"/v1/agent/changesets/{cs2_id}/review-package", headers=self.dev_headers)
        self.assertEqual(r.status_code, 200)
        cs2_digest = r.json()["snapshot_digest"]

        r = self.client.post(
            f"/v1/agent/changesets/{cs2_id}/review",
            headers=self.dev_headers,
            json={
                "verdict": "approved",
                "snapshot_digest": cs2_digest,
                "feedback": "Fee calculation is properly tested.",
                "reviewer_role": "controller",
            },
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["verdict"], "approved")

        # Step 19: Synthetic delivery rehearsal execution for approved CS2
        synth_target = self.synth_root / "synth_rehearsal_run"
        synth_target.mkdir(parents=True, exist_ok=True)
        (synth_target / "services").mkdir(parents=True, exist_ok=True)
        (synth_target / "tests").mkdir(parents=True, exist_ok=True)
        shutil.copy(self.initial_svc, synth_target / "services" / "payment_gateway.py")
        shutil.copy(self.initial_test, synth_target / "tests" / "test_payment_gateway.py")

        r = self.client.post(
            f"/v1/agent/changesets/{cs2_id}/rehearse",
            headers=self.dev_headers,
            json={"target_workspace": str(synth_target)},
        )
        self.assertEqual(r.status_code, 200)
        reh = r.json()
        self.assertEqual(reh["state"], "delivered")
        self.assertTrue(reh["verified"])

        # Final verification: real workspace file on disk was NOT modified
        self.assertIn('"unprocessed"', self.initial_svc.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
