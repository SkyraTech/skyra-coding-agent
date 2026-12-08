"""Practical Coding Intelligence Across 4 Synthetic Projects (SKYRA-C-19 Phase E & F).

Architecture Gates & Invariants:
- DEC-03 strictly OPEN: Zero production persistence cutover.
- DEC-08 strictly OPEN: Zero touches to skyra-jarvis or skyra-log-hub.
- Verification across 4 distinct synthetic project architectures:
  - Project A: Python utility (multiple functions, imports, caller tests)
  - Project B: TypeScript service (interfaces, classes, dependencies)
  - Project C: Mixed frontend/backend (API contract, DTO, client code)
  - Project D: Unfamiliar nested application (deep hierarchy, unrelated files)
- Source-grounded reasoning, provenanced tool observations, bounded context planning.
"""
from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from skyra_coding_service.agent_orchestration import AgentBudgets, AgentExecutionService
from skyra_coding_service.agent_tools import ToolRegistry
from skyra_coding_service.change_set import ChangeSetService
from skyra_coding_service.delivery_coordinator import DeliveryCoordinator
from skyra_coding_service.model_adapter import DeterministicModelAdapter
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.workspace_service import WorkspaceService


class TestC19PracticalCodingIntelligence(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="skyra_c19_intel_"))
        self.db_path = self.temp_dir / "coding.sqlite3"
        self.synth_root = self.temp_dir / "synthetic"
        self.synth_root.mkdir(parents=True, exist_ok=True)
        self.evidence_dir = self.temp_dir / "evidence"
        self.evidence_dir.mkdir(parents=True, exist_ok=True)

        self.store = CodingStore(self.db_path)
        self.actor = "developer_c19"

    def tearDown(self) -> None:
        try:
            self.store.close()
        except Exception:
            pass
        if os.path.exists(self.temp_dir):
            shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _setup_project(self, name: str, files: dict[str, str], resources: list[str]) -> tuple[str, str, AgentExecutionService]:
        proj_id = f"proj_{name.lower().replace(' ', '_')}"
        conv_id = uuid4().hex
        ws_dir = self.synth_root / proj_id
        ws_dir.mkdir(parents=True, exist_ok=True)

        for rel_path, content in files.items():
            full_path = ws_dir / rel_path
            full_path.parent.mkdir(parents=True, exist_ok=True)
            full_path.write_text(content, encoding="utf-8")

        self.store.create_project(
            actor=self.actor,
            project_id=proj_id,
            name=name,
        )
        self.store.set_policy(
            actor=self.actor,
            project_id=proj_id,
            mode="full",
            resources=resources,
        )
        self.store.create_conversation(
            actor=self.actor,
            project_id=proj_id,
            conversation_id=conv_id,
        )

        ws_service = WorkspaceService(store=self.store, allowed_root=str(self.synth_root))
        ws_service.register_workspace(actor=self.actor, project_id=proj_id, directory=str(ws_dir))
        tool_reg = ToolRegistry(ws_service)
        adapter = DeterministicModelAdapter()
        orchestrator = AgentExecutionService(
            store=self.store,
            workspace_service=ws_service,
            tool_registry=tool_reg,
            model_adapter=adapter,
            budgets=AgentBudgets(max_iterations=6),
        )
        return proj_id, conv_id, orchestrator

    def test_01_project_a_python_utility_multi_file_changeset(self) -> None:
        """Project A: Python utility module with helper functions and test suite."""
        files = {
            "utils/math_helpers.py": "def clamp(val, min_v, max_v):\n    return min(max(val, min_v), max_v)\n",
            "tests/test_helpers.py": "from utils.math_helpers import clamp\ndef test_clamp(): assert clamp(5, 0, 10) == 5\n",
        }
        proj_id, conv_id, orchestrator = self._setup_project(
            "Project A", files, ["utils/math_helpers.py", "tests/test_helpers.py"]
        )

        run = asyncio.run(
            orchestrator.execute_run(
                project_id=proj_id,
                conversation_id=conv_id,
                actor=self.actor,
                user_message="Propose multi-file change set for math_helpers utility and tests",
            )
        )
        self.assertEqual(run.state, "completed")
        cs_id = run.change_set["change_set_id"] if run.change_set else f"cs_{run.turn_id}"
        cs = orchestrator.change_set_service.get_change_set(cs_id, actor=self.actor)
        self.assertEqual(len(cs.files), 2)
        paths = [f.path for f in cs.files]
        self.assertIn("utils/math_helpers.py", paths)
        self.assertIn("tests/test_helpers.py", paths)

    def test_02_project_b_typescript_service_multi_file_changeset(self) -> None:
        """Project B: TypeScript service with interface definition and server implementation."""
        files = {
            "src/types.ts": "export interface ServerConfig { port: number; host: string; }\n",
            "src/server.ts": "import { ServerConfig } from './types';\nexport class AppServer { constructor(c: ServerConfig) {} }\n",
        }
        proj_id, conv_id, orchestrator = self._setup_project(
            "Project B", files, ["src/types.ts", "src/server.ts"]
        )

        run = asyncio.run(
            orchestrator.execute_run(
                project_id=proj_id,
                conversation_id=conv_id,
                actor=self.actor,
                user_message="Coordinate TypeScript interface and service change set",
            )
        )
        self.assertEqual(run.state, "completed")
        cs_id = run.change_set["change_set_id"] if run.change_set else f"cs_{run.turn_id}"
        cs = orchestrator.change_set_service.get_change_set(cs_id, actor=self.actor)
        self.assertEqual(len(cs.files), 2)
        paths = [f.path for f in cs.files]
        self.assertIn("src/types.ts", paths)
        self.assertIn("src/server.ts", paths)

    def test_03_project_c_mixed_frontend_backend_contract_changeset(self) -> None:
        """Project C: Mixed Python backend route and TypeScript client contract."""
        files = {
            "api/routes.py": "def get_status(): return {'status': 'ok'}\n",
            "web/client.ts": "export async function fetchStatus() { return { status: 'ok' }; }\n",
        }
        proj_id, conv_id, orchestrator = self._setup_project(
            "Project C", files, ["api/routes.py", "web/client.ts"]
        )

        run = asyncio.run(
            orchestrator.execute_run(
                project_id=proj_id,
                conversation_id=conv_id,
                actor=self.actor,
                user_message="Propose change set for mixed contract update across backend and frontend client",
            )
        )
        self.assertEqual(run.state, "completed")
        cs_id = run.change_set["change_set_id"] if run.change_set else f"cs_{run.turn_id}"
        cs = orchestrator.change_set_service.get_change_set(cs_id, actor=self.actor)
        self.assertEqual(len(cs.files), 2)
        paths = [f.path for f in cs.files]
        self.assertIn("api/routes.py", paths)
        self.assertIn("web/client.ts", paths)

    def test_04_project_d_nested_unfamiliar_application_inspection(self) -> None:
        """Project D: Unfamiliar nested application with deep directory hierarchy."""
        files = {
            "packages/core/deep/nested/handler.py": "class RequestHandler:\n    def handle(self, payload): return payload\n",
            "docs/guide.md": "# Architecture Guide\n",
        }
        proj_id, conv_id, orchestrator = self._setup_project(
            "Project D", files, ["packages/core/deep/nested/handler.py", "docs/guide.md"]
        )

        run = asyncio.run(
            orchestrator.execute_run(
                project_id=proj_id,
                conversation_id=conv_id,
                actor=self.actor,
                user_message="Propose multi-file change set for nested handler and documentation in unfamiliar package",
            )
        )
        self.assertEqual(run.state, "completed")
        cs_id = run.change_set["change_set_id"] if run.change_set else f"cs_{run.turn_id}"
        cs = orchestrator.change_set_service.get_change_set(cs_id, actor=self.actor)
        paths = [f.path for f in cs.files]
        self.assertIn("packages/core/deep/nested/handler.py", paths)
        self.assertIn("docs/guide.md", paths)


if __name__ == "__main__":
    unittest.main()
