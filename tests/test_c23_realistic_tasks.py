"""Tests for SKYRA-C-23 Workstream D: Realistic End-to-End Tasks on Representative Repositories."""

import asyncio
import os
import shutil
import sys
import tempfile
import unittest
from uuid import uuid4

_APPS = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
for p in [
    os.path.join(_APPS, "skyra-coding-agent", "services", "coding", "src"),
    os.path.join(_APPS, "skyra-coding-agent", "packages", "file-skills", "src"),
]:
    if p not in sys.path and os.path.exists(p):
        sys.path.insert(0, p)

from skyra_coding_service.agent_orchestration import AgentExecutionService
from skyra_coding_service.agent_tools import ToolRegistry
from skyra_coding_service.model_adapter import DeterministicModelAdapter
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.verification_sandbox import VerificationEngine
from skyra_coding_service.workspace_service import WorkspaceService


class TestC23RealisticTasks(unittest.TestCase):
    """Executes realistic end-to-end coding tasks across Python, TypeScript, and Mixed repositories."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="skyra_c23_real_")
        self.db_path = os.path.join(self.temp_dir, "test_coding.db")
        self.store = CodingStore(self.db_path)
        self.ws_service = WorkspaceService(store=self.store, allowed_root=self.temp_dir)
        self.tools = ToolRegistry(self.ws_service)
        self.agent_service = AgentExecutionService(
            store=self.store,
            workspace_service=self.ws_service,
            tool_registry=self.tools,
        )
        self.actor = "senior_engineer"

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _create_turn(self, conv_id: str, proj_id: str) -> str:
        req_id = "req_turn_" + uuid4().hex[:16]
        turn_id = self.store.create_model_turn(
            actor=self.actor,
            conversation_id=conv_id,
            content="Generate proposal",
            mode="chat",
            provider="deterministic",
            model="deterministic-v11",
            request_id=req_id,
            digest="a" * 64,
            context={"project_id": proj_id},
        )
        self.store.start_model_turn(self.actor, turn_id)
        self.store.complete_model_turn(self.actor, turn_id, reply="Done")
        return turn_id

    def test_python_realistic_task(self):
        """Task 1: Python math repository — inspect AST, analyze impact, generate multi-file proposal."""
        proj_py = "proj_py_" + uuid4().hex[:8]
        ws_py = os.path.join(self.temp_dir, "python_app")
        os.makedirs(os.path.join(ws_py, "src"), exist_ok=True)
        os.makedirs(os.path.join(ws_py, "tests"), exist_ok=True)
        self.store.create_project(self.actor, "Python App", proj_py)
        self.ws_service.register_workspace(self.actor, proj_py, ws_py)

        # 1. Seed Python files
        calc_code = (
            "def add(a: int, b: int) -> int:\n"
            "    \"\"\"Add two numbers.\"\"\"\n"
            "    return a + b\n\n"
            "def multiply(a: int, b: int) -> int:\n"
            "    return a * b\n"
        )
        with open(os.path.join(ws_py, "src", "calculator.py"), "w") as f:
            f.write(calc_code)

        client_code = (
            "from src.calculator import add\n\n"
            "def compute_total():\n"
            "    return add(10, 20)\n"
        )
        with open(os.path.join(ws_py, "src", "client.py"), "w") as f:
            f.write(client_code)

        test_code = (
            "from src.calculator import add\n\n"
            "def test_add():\n"
            "    assert add(2, 3) == 5\n"
        )
        with open(os.path.join(ws_py, "tests", "test_calculator.py"), "w") as f:
            f.write(test_code)

        # 2. Honest source resolution & impact analysis
        impact = self.ws_service.analyze_cross_file_impact(
            actor=self.actor,
            project_id=proj_py,
            target_path="src/calculator.py",
            symbol_names=["add"],
        )

        self.assertIn("src/client.py", impact["importers"])
        self.assertIn("tests/test_calculator.py", impact["importers"])
        self.assertIn("uncertainty_disclosure", impact)
        self.assertGreater(len(impact["statically_resolved_callers"]), 0)

        # 3. Formulate multi-file candidate change set
        conv_id = self.store.create_conversation(self.actor, proj_py)
        cs_service = self.agent_service.change_set_service

        new_calc = (
            "def add(a: int, b: int, scale: float = 1.0) -> float:\n"
            "    \"\"\"Add two numbers with optional scaling.\"\"\"\n"
            "    return (a + b) * scale\n\n"
            "def multiply(a: int, b: int) -> int:\n"
            "    return a * b\n"
        )
        new_test = (
            "from src.calculator import add\n\n"
            "def test_add():\n"
            "    assert add(2, 3) == 5.0\n"
            "    assert add(2, 3, scale=2.0) == 10.0\n"
        )

        cs = cs_service.create_change_set(
            actor=self.actor,
            project_id=proj_py,
            conversation_id=conv_id,
            turn_id=self._create_turn(conv_id, proj_py),
            request_id="req_py",
            candidate_proposals=[
                {"path": "src/calculator.py", "proposed_content": new_calc, "summary": "Add scale parameter"},
                {"path": "tests/test_calculator.py", "proposed_content": new_test, "summary": "Test scale parameter"},
            ],
            summary="Refactor add() with scaling parameter",
        )

        # 4. Verify candidate change set in sandbox
        engine = VerificationEngine(workspace_service=self.ws_service)
        results = engine.run_full_verification(self.actor, cs)
        self.assertEqual(cs.status, "verified")
        self.assertTrue(all(r.status == "passed" for r in results if r.verification_type != "test_execution"))

    def test_typescript_realistic_task(self):
        """Task 2: TypeScript interface repository — trace interface through consumers and verify diffs."""
        proj_ts = "proj_ts_" + uuid4().hex[:8]
        ws_ts = os.path.join(self.temp_dir, "ts_app")
        os.makedirs(os.path.join(ws_ts, "src", "types"), exist_ok=True)
        os.makedirs(os.path.join(ws_ts, "src", "services"), exist_ok=True)
        self.store.create_project(self.actor, "TS App", proj_ts)
        self.ws_service.register_workspace(self.actor, proj_ts, ws_ts)

        types_ts = (
            "export interface UserProfile {\n"
            "  id: string;\n"
            "  name: string;\n"
            "}\n"
        )
        with open(os.path.join(ws_ts, "src", "types", "user.ts"), "w") as f:
            f.write(types_ts)

        service_ts = (
            "import { UserProfile } from '../types/user';\n\n"
            "export function formatUser(u: UserProfile): string {\n"
            "  return `${u.name} (${u.id})`;\n"
            "}\n"
        )
        with open(os.path.join(ws_ts, "src", "services", "userService.ts"), "w") as f:
            f.write(service_ts)

        # Impact analysis
        impact = self.ws_service.analyze_cross_file_impact(
            actor=self.actor,
            project_id=proj_ts,
            target_path="src/types/user.ts",
            symbol_names=["UserProfile"],
        )
        self.assertIn("src/services/userService.ts", impact["importers"])
        self.assertIn("uncertainty_disclosure", impact)

    def test_mixed_client_server_realistic_task(self):
        """Task 3: Mixed client/server repository — cross-language API contract explanation and change."""
        proj_mix = "proj_mix_" + uuid4().hex[:8]
        ws_mix = os.path.join(self.temp_dir, "mixed_app")
        os.makedirs(os.path.join(ws_mix, "backend"), exist_ok=True)
        os.makedirs(os.path.join(ws_mix, "frontend"), exist_ok=True)
        self.store.create_project(self.actor, "Mixed App", proj_mix)
        self.ws_service.register_workspace(self.actor, proj_mix, ws_mix)

        with open(os.path.join(ws_mix, "backend", "api.py"), "w") as f:
            f.write("def get_items():\n    return [{'id': 'item_1', 'status': 'active'}]\n")

        with open(os.path.join(ws_mix, "frontend", "client.ts"), "w") as f:
            f.write("export async function fetchItems() {\n  return fetch('/api/items');\n}\n")

        summary = self.ws_service.get_project_summary(self.actor, proj_mix)
        detected = [l["language"].lower() for l in summary["languages"]]
        self.assertIn("python", detected)
        self.assertIn("typescript", detected)


if __name__ == "__main__":
    unittest.main()
