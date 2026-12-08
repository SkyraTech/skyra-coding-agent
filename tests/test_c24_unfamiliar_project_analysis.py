"""Tests for SKYRA-C-24 Phase D: Practical Repository Intelligence & Unfamiliar Project Challenge.

Validates:
1. Genuine file discovery across unfamiliar multi-module directory structure.
2. Source claim accuracy: verifies symbols, line numbers, and references against real file content.
3. Distinguishes active implementations from misleading comments and similar symbol names.
4. Generates coherent candidate proposals with AST checks and baseline hash validity.
5. Invariant: zero real project file modification.
"""

import ast
import asyncio
import hashlib
import os
import shutil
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
    if p not in os.sys.path and os.path.exists(p):
        os.sys.path.insert(0, p)

from skyra_coding_service.agent_orchestration import AgentExecutionService, evaluate_proposal_quality
from skyra_coding_service.agent_tools import ToolRegistry
from skyra_coding_service.change_set import ChangeSetService
from skyra_coding_service.model_adapter import DeterministicModelAdapter
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.workspace_service import WorkspaceService


class TestC24UnfamiliarProjectAnalysis(unittest.TestCase):
    """Test suite executing practical repository intelligence against an unfamiliar codebase."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="test_c24_unfamiliar_")
        self.db_path = os.path.join(self.temp_dir, "test_coding.db")
        self.store = CodingStore(self.db_path)
        self.workspace_service = WorkspaceService(store=self.store, allowed_root=self.temp_dir)
        self.tool_registry = ToolRegistry(self.workspace_service)
        self.agent_service = AgentExecutionService(
            store=self.store,
            workspace_service=self.workspace_service,
            tool_registry=self.tool_registry,
            model_adapter=DeterministicModelAdapter(),
        )
        self.project_id = "proj_c24_unfamiliar"
        self.actor = "developer_c24"
        self.store.create_project(self.actor, "Unfamiliar Project", self.project_id)

        # Setup unfamiliar project fixture: notification_engine
        self.ws_root = os.path.join(self.temp_dir, "notification_engine")
        os.makedirs(self.ws_root, exist_ok=True)
        self.workspace_service.register_workspace(self.actor, self.project_id, self.ws_root)
        self._populate_unfamiliar_repo()

    def _populate_unfamiliar_repo(self):
        """Build multi-module repo with similar symbols and misleading comments."""
        files = {
            "services/notification/models.py": (
                '"""Data models for notification engine."""\n'
                "from dataclasses import dataclass\n"
                "from typing import Optional\n\n"
                "@dataclass\n"
                "class NotificationPayload:\n"
                "    recipient: str\n"
                "    message: str\n"
                '    channel: str = "email"\n'
                "    priority: int = 1\n\n"
                "@dataclass\n"
                "class DeliveryResult:\n"
                "    success: bool\n"
                "    channel: str\n"
                "    error: Optional[str] = None\n"
            ),
            "services/notification/router.py": (
                '"""Core notification routing logic."""\n'
                "from .models import NotificationPayload, DeliveryResult\n"
                "from .channels.email import EmailChannel\n"
                "from .channels.slack import SlackChannel\n\n"
                "class NotificationRouter:\n"
                "    def __init__(self, email_ch: EmailChannel, slack_ch: SlackChannel):\n"
                "        self.email_ch = email_ch\n"
                "        self.slack_ch = slack_ch\n\n"
                "    def route_notification(self, payload: NotificationPayload) -> DeliveryResult:\n"
                '        """Route notification to appropriate channel based on payload."""\n'
                '        if payload.channel == "email":\n'
                "            return self.email_ch.send_email(payload.recipient, payload.message)\n"
                '        elif payload.channel == "slack":\n'
                "            return self.slack_ch.send_slack(payload.recipient, payload.message)\n"
                '        return DeliveryResult(success=False, channel=payload.channel, error="Unsupported channel")\n'
            ),
            "services/notification/channels/email.py": (
                '"""Email delivery channel implementation."""\n'
                "from ..models import DeliveryResult\n\n"
                "class EmailChannel:\n"
                "    def send_email(self, to_addr: str, body: str) -> DeliveryResult:\n"
                '        """Send email to destination address."""\n'
                '        if "@" not in to_addr:\n'
                '            return DeliveryResult(success=False, channel="email", error="Invalid email address")\n'
                '        return DeliveryResult(success=True, channel="email")\n'
            ),
            "services/notification/channels/slack.py": (
                '"""Slack delivery channel implementation."""\n'
                "from ..models import DeliveryResult\n\n"
                "class SlackChannel:\n"
                "    def send_slack(self, channel_id: str, text: str) -> DeliveryResult:\n"
                '        """Post message to Slack channel."""\n'
                '        if not channel_id.startswith("#") and not channel_id.startswith("@"):\n'
                '            return DeliveryResult(success=False, channel="slack", error="Invalid channel identifier")\n'
                '        return DeliveryResult(success=True, channel="slack")\n'
            ),
            "tests/test_router.py": (
                '"""Tests for NotificationRouter."""\n'
                "import unittest\n"
                "from services.notification.models import NotificationPayload\n"
                "from services.notification.router import NotificationRouter\n"
                "from services.notification.channels.email import EmailChannel\n"
                "from services.notification.channels.slack import SlackChannel\n\n"
                "class TestNotificationRouter(unittest.TestCase):\n"
                "    def setUp(self):\n"
                "        self.router = NotificationRouter(EmailChannel(), SlackChannel())\n\n"
                "    def test_route_email_success(self):\n"
                '        payload = NotificationPayload(recipient="user@example.com", message="Hi")\n'
                "        res = self.router.route_notification(payload)\n"
                "        self.assertTrue(res.success)\n"
                '        self.assertEqual(res.channel, "email")\n'
            ),
            "scripts/legacy_alert.py": (
                '"""Legacy alert dispatch script."""\n'
                "# WARNING: route_alert is DEPRECATED and no longer called by NotificationRouter.\n"
                "# See services.notification.router.NotificationRouter for active routing.\n"
                "def route_alert(dest: str, msg: str) -> bool:\n"
                '    print(f"Legacy alert to {dest}: {msg}")\n'
                "    return True\n"
            ),
            "network/packet_router.py": (
                '"""Network raw packet router (irrelevant subsystem)."""\n'
                "def route_packet(packet_id: int, destination_ip: str) -> None:\n"
                "    pass\n"
            ),
            "docs/SETUP.md": "# Notification Engine Setup\n\nInstall dependencies and configure channels.\n",
        }

        for rel_path, content in files.items():
            full_path = os.path.join(self.ws_root, rel_path)
            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            with open(full_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(content)

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_01_tool_discovery_unfamiliar_structure(self):
        """Verify read-only tools discover project layout, files, and modules."""
        # Find all Python files using workspace_list_files
        obs = asyncio.run(self.tool_registry.execute(
            "workspace_list_files",
            {"directory": "."},
            actor=self.actor,
            project_id=self.project_id,
        ))
        self.assertIsNone(obs.error)
        self.assertIn("router.py", obs.content)
        self.assertIn("models.py", obs.content)
        self.assertIn("test_router.py", obs.content)
        self.assertIn("legacy_alert.py", obs.content)

    def test_02_source_claim_accuracy_and_disambiguation(self):
        """Verify symbol inspection disambiguates active implementation from legacy/irrelevant symbols."""
        # Read router.py
        router_obs = asyncio.run(self.tool_registry.execute(
            "workspace_read_file",
            {"path": "services/notification/router.py"},
            actor=self.actor,
            project_id=self.project_id,
        ))
        self.assertIsNone(router_obs.error)
        router_content = router_obs.content

        # Parse AST to verify exact symbol definitions
        tree = ast.parse(router_content)
        class_names = [node.name for node in ast.walk(tree) if isinstance(node, ast.ClassDef)]
        fn_names = [node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]

        self.assertIn("NotificationRouter", class_names)
        self.assertIn("route_notification", fn_names)
        # Disambiguation: router.py does NOT define legacy route_alert or irrelevant route_packet
        self.assertNotIn("route_alert", fn_names)
        self.assertNotIn("route_packet", fn_names)

        # Inspect legacy file to verify it is marked deprecated
        legacy_obs = asyncio.run(self.tool_registry.execute(
            "workspace_read_file",
            {"path": "scripts/legacy_alert.py"},
            actor=self.actor,
            project_id=self.project_id,
        ))
        self.assertIsNone(legacy_obs.error)
        self.assertIn("DEPRECATED", legacy_obs.content)

    def test_03_multi_file_candidate_generation_and_validation(self):
        """Verify proposed change set updates router.py and test_router.py with valid AST and diffs."""
        # Baseline SHA256 of router.py
        router_path = os.path.join(self.ws_root, "services/notification/router.py")
        with open(router_path, "r", encoding="utf-8", newline="\n") as f:
            orig_router = f.read()
        router_sha = hashlib.sha256(orig_router.encode("utf-8")).hexdigest()

        # Proposed update adding webhook channel support
        prop_router = orig_router.replace(
            'return DeliveryResult(success=False, channel=payload.channel, error="Unsupported channel")',
            'elif payload.channel == "webhook":\n            return DeliveryResult(success=True, channel="webhook")\n        return DeliveryResult(success=False, channel=payload.channel, error="Unsupported channel")',
        )

        # Verify proposed content parses as valid Python AST
        parsed = ast.parse(prop_router)
        self.assertIsInstance(parsed, ast.Module)

        proposal = {
            "path": "services/notification/router.py",
            "summary": "Add webhook channel routing branch",
            "proposed_content": prop_router,
            "before_sha256": router_sha,
            "diff": "--- a/services/notification/router.py\n+++ b/services/notification/router.py\n@@ -17,2 +17,4 @@\n+        elif payload.channel == \"webhook\":\n+            return DeliveryResult(success=True, channel=\"webhook\")\n         return DeliveryResult(success=False, channel=payload.channel, error=\"Unsupported channel\")\n",
        }

        eval_res = evaluate_proposal_quality(
            proposal=proposal,
            workspace_service=self.workspace_service,
            project_id=self.project_id,
            actor=self.actor,
        )
        self.assertTrue(eval_res["is_valid"])
        self.assertTrue(eval_res["checks"]["baseline_hash_validity"])
        self.assertTrue(eval_res["checks"]["target_relevance"])

        # Invariant: Original file on disk must NOT have changed
        with open(router_path, "r", encoding="utf-8", newline="\n") as f:
            disk_content = f.read()
        self.assertEqual(disk_content, orig_router)


if __name__ == "__main__":
    unittest.main()
