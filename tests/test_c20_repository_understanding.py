"""Test repository understanding, structure discovery, and cross-file impact analysis for C-20."""

import asyncio
import os
import shutil
import sys
import tempfile
import unittest

_APPS = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
for p in [
    os.path.join(_APPS, "skyra-coding-agent", "services", "coding", "src"),
    os.path.join(_APPS, "skyra-coding-agent", "packages", "file-skills", "src"),
]:
    if p not in sys.path and os.path.exists(p):
        sys.path.insert(0, p)

from skyra_coding_service.agent_tools import ToolRegistry
from skyra_coding_service.errors import Denied
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.workspace_service import WorkspaceService


class TestC20RepositoryUnderstanding(unittest.TestCase):
    """Verifies repository structure discovery, cross-file impact analysis, and context retrieval."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp(prefix="skyra_c20_repo_")
        self.db_path = os.path.join(self.temp_dir, "coding_test.db")
        self.store = CodingStore(self.db_path)

        self.projects_dir = os.path.join(self.temp_dir, "projects")
        os.makedirs(self.projects_dir, exist_ok=True)
        self.workspace_svc = WorkspaceService(
            store=self.store,
            allowed_root=self.projects_dir,
        )

        # Create a synthetic project in the store and disk
        self.project_id = "a" * 32
        self.proj_root = os.path.join(self.projects_dir, self.project_id)
        os.makedirs(self.proj_root, exist_ok=True)

        self.store.create_project(
            actor="controller",
            name="Analytics Engine",
            project_id=self.project_id,
        )
        self.workspace_svc.register_workspace(
            actor="controller",
            project_id=self.project_id,
            directory=self.proj_root,
        )

        # Build realistic multi-module file tree
        # 1. Manifest
        with open(os.path.join(self.proj_root, "pyproject.toml"), "w", encoding="utf-8") as f:
            f.write('[project]\nname = "analytics-engine"\nversion = "0.2.0"\n')

        # 2. Main entry point
        with open(os.path.join(self.proj_root, "main.py"), "w", encoding="utf-8") as f:
            f.write('from engine.processor import DataProcessor\n\ndef run():\n    proc = DataProcessor()\n    return proc.process([1, 2, 3])\n')

        # 3. Source module
        engine_dir = os.path.join(self.proj_root, "engine")
        os.makedirs(engine_dir, exist_ok=True)
        with open(os.path.join(engine_dir, "processor.py"), "w", encoding="utf-8") as f:
            f.write('from engine.validator import validate_series\n\nclass DataProcessor:\n    def process(self, items):\n        validate_series(items)\n        return sum(items)\n')

        with open(os.path.join(engine_dir, "validator.py"), "w", encoding="utf-8") as f:
            f.write('def validate_series(items):\n    if not items:\n        raise ValueError("Empty items")\n')

        # 4. Tests
        tests_dir = os.path.join(self.proj_root, "tests")
        os.makedirs(tests_dir, exist_ok=True)
        with open(os.path.join(tests_dir, "test_processor.py"), "w", encoding="utf-8") as f:
            f.write('import unittest\nfrom engine.processor import DataProcessor\n\nclass TestProcessor(unittest.TestCase):\n    def test_process(self):\n        proc = DataProcessor()\n        self.assertEqual(proc.process([10, 20]), 30)\n')

        with open(os.path.join(tests_dir, "test_validator.py"), "w", encoding="utf-8") as f:
            f.write('import unittest\nfrom engine.validator import validate_series\n\nclass TestValidator(unittest.TestCase):\n    def test_empty(self):\n        with self.assertRaises(ValueError):\n            validate_series([])\n')

    def tearDown(self) -> None:
        self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_01_discover_repository_structure(self) -> None:
        """Verify discover_repository_structure detects entry points, manifests, tests, and source modules."""
        struct = self.workspace_svc.discover_repository_structure(
            actor="controller",
            project_id=self.project_id,
        )

        self.assertIn("entry_points", struct)
        self.assertIn("main.py", struct["entry_points"])

        self.assertIn("manifests", struct)
        self.assertIn("pyproject.toml", struct["manifests"])

        self.assertIn("test_files", struct)
        self.assertTrue(any("test_processor.py" in p for p in struct["test_files"]))
        self.assertTrue(any("test_validator.py" in p for p in struct["test_files"]))

        self.assertIn("modules", struct)
        self.assertGreaterEqual(struct["total_files"], 5)
        self.assertTrue(any("processor.py" in p for p in struct["source_files"]))

    def test_02_discover_structure_unauthorized_actor(self) -> None:
        """Verify unauthorized actor cannot discover repository structure."""
        with self.assertRaises(Denied):
            self.workspace_svc.discover_repository_structure(
                actor="untrusted_guest",
                project_id=self.project_id,
            )

    def test_03_analyze_cross_file_impact(self) -> None:
        """Verify analyze_cross_file_impact identifies direct importers and dependent test suites."""
        impact = self.workspace_svc.analyze_cross_file_impact(
            actor="controller",
            project_id=self.project_id,
            target_path="engine/processor.py",
            symbol_names=["DataProcessor"],
        )

        self.assertEqual(impact["target_path"], "engine/processor.py")
        self.assertIn("main.py", impact["importers"])
        self.assertTrue(any("test_processor.py" in p for p in impact["related_tests"]))
        self.assertIn("impact_summary", impact)

    def test_04_analyze_impact_deep_dependency(self) -> None:
        """Verify validator impact analysis connects to processor and test_validator."""
        impact = self.workspace_svc.analyze_cross_file_impact(
            actor="controller",
            project_id=self.project_id,
            target_path="engine/validator.py",
            symbol_names=["validate_series"],
        )
        self.assertTrue(any("processor.py" in p for p in impact["importers"]))
        self.assertTrue(any("test_validator.py" in p for p in impact["related_tests"]))

    def test_05_retrieve_task_context(self) -> None:
        """Verify retrieve_task_context returns line-numbered content with SHA-256 digest."""
        ctx = self.workspace_svc.retrieve_task_context(
            actor="controller",
            project_id=self.project_id,
            user_request="Update processor.py to support negative numbers",
        )

        self.assertIn("inspected_files", ctx)
        self.assertTrue(len(ctx["inspected_files"]) > 0)
        first_file = ctx["inspected_files"][0]
        self.assertIn("path", first_file)
        self.assertIn("sha256", first_file)
        self.assertIn("line_count", first_file)
        self.assertIn("preview", first_file)
        self.assertIn("processor.py", first_file["path"])

    def test_06_tool_registry_invocation(self) -> None:
        """Verify ToolRegistry routes workspace_discover_structure and workspace_analyze_impact tools."""
        registry = ToolRegistry(workspace_service=self.workspace_svc)
        self.assertTrue(registry.is_registered("workspace_discover_structure"))
        self.assertTrue(registry.is_registered("workspace_analyze_impact"))

        obs1 = asyncio.run(registry.execute(
            tool_name="workspace_discover_structure",
            arguments={},
            actor="controller",
            project_id=self.project_id,
        ))
        self.assertIsNone(obs1.error)
        self.assertIn("Project Structure Discovery", obs1.content)

        obs2 = asyncio.run(registry.execute(
            tool_name="workspace_analyze_impact",
            arguments={
                "target_path": "engine/processor.py",
                "symbol_names": ["DataProcessor"],
            },
            actor="controller",
            project_id=self.project_id,
        ))
        self.assertIsNone(obs2.error)
        self.assertIn("Impact Analysis", obs2.content)


if __name__ == "__main__":
    unittest.main()
