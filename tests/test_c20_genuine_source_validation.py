"""Test genuine source validation, AST parsing, syntax diagnostics, and real test execution audit for C-20."""

import ast
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

_APPS = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
for p in [
    os.path.join(_APPS, "skyra-coding-agent", "services", "coding", "src"),
    os.path.join(_APPS, "skyra-coding-agent", "packages", "file-skills", "src"),
]:
    if p not in sys.path and os.path.exists(p):
        sys.path.insert(0, p)

from skyra_coding_service.change_set import ChangeSet, ProposedFileChange
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.verification_sandbox import (
    DisposableCandidateWorkspace,
    VerificationEngine,
)
from skyra_coding_service.workspace_service import WorkspaceService


class TestC20GenuineSourceValidation(unittest.TestCase):
    """Verifies genuine source code static validation, AST parsing, and the real-test execution audit."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.mkdtemp(prefix="skyra_c20_val_")
        self.db_path = os.path.join(self.temp_dir, "coding_test.db")
        self.store = CodingStore(self.db_path)

        self.projects_dir = os.path.join(self.temp_dir, "projects")
        os.makedirs(self.projects_dir, exist_ok=True)
        self.workspace_svc = WorkspaceService(
            store=self.store,
            allowed_root=self.projects_dir,
        )

        self.project_id = "f" * 32
        self.proj_root = os.path.join(self.projects_dir, self.project_id)
        os.makedirs(self.proj_root, exist_ok=True)

        self.store.create_project(
            actor="controller",
            name="Validation Test Project",
            project_id=self.project_id,
        )
        self.workspace_svc.register_workspace(
            actor="controller",
            project_id=self.project_id,
            directory=self.proj_root,
        )

        self.engine = VerificationEngine(workspace_service=self.workspace_svc)

    def tearDown(self) -> None:
        self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_01_python_ast_compilation_success(self) -> None:
        """Verify valid Python source compiles to AST and passes syntax checks."""
        source = '"""Valid module."""\ndef calculate(a: int, b: int) -> int:\n    return a + b\n'
        parsed = ast.parse(source, filename="calculate.py")
        self.assertIsInstance(parsed, ast.Module)

        # Baseline file on disk
        target_path = os.path.join(self.proj_root, "calculate.py")
        with open(target_path, "w", encoding="utf-8") as f:
            f.write(source)

        cs = ChangeSet(
            change_set_id="cs_valid_py",
            project_id=self.project_id,
            conversation_id="conv_1",
            turn_id="turn_1",
            request_id="req_1",
            files=[
                ProposedFileChange(
                    path="calculate.py",
                    proposal_id="p1",
                    source_sha256="abc",
                    proposed_sha256="def",
                    before=source,
                    after=source + "\ndef subtract(a: int, b: int) -> int:\n    return a - b\n",
                    summary="Add subtract function",
                    status="proposed",
                )
            ],
            summary="Valid Python change set",
            created_at=time.time(),
        )

        with DisposableCandidateWorkspace(self.proj_root, cs) as ws:
            res = self.engine.verify_syntax(ws, ["calculate.py"])
            self.assertEqual(res.status, "passed")

    def test_02_python_syntax_error_diagnostics(self) -> None:
        """Verify invalid Python syntax produces explicit diagnostic details."""
        broken_source = 'def broken_func(\n    return "unclosed paren"'

        cs = ChangeSet(
            change_set_id="cs_broken_py",
            project_id=self.project_id,
            conversation_id="conv_1",
            turn_id="turn_1",
            request_id="req_1",
            files=[
                ProposedFileChange(
                    path="broken.py",
                    proposal_id="p2",
                    source_sha256="absent",
                    proposed_sha256="broken_hash",
                    before="",
                    after=broken_source,
                    summary="Add broken python file",
                    status="proposed",
                )
            ],
            summary="Broken Python change set",
            created_at=time.time(),
        )

        with DisposableCandidateWorkspace(self.proj_root, cs) as ws:
            res = self.engine.verify_syntax(ws, ["broken.py"])
            self.assertEqual(res.status, "failed")
            self.assertIn("broken.py", res.error_details)
            self.assertIn("line 1", res.error_details)

    def test_03_json_validation(self) -> None:
        """Verify JSON syntax validation succeeds on valid JSON and fails on malformed JSON."""
        # Valid JSON
        valid_json = '{\n  "version": "1.0.0",\n  "enabled": true\n}'
        # Broken JSON
        broken_json = '{\n  "version": "1.0.0",\n  "enabled":\n'

        cs = ChangeSet(
            change_set_id="cs_json_test",
            project_id=self.project_id,
            conversation_id="conv_1",
            turn_id="turn_1",
            request_id="req_1",
            files=[
                ProposedFileChange(
                    path="valid.json",
                    proposal_id="p3",
                    source_sha256="absent",
                    proposed_sha256="h1",
                    before="",
                    after=valid_json,
                    summary="Add valid json",
                    status="proposed",
                ),
                ProposedFileChange(
                    path="broken.json",
                    proposal_id="p4",
                    source_sha256="absent",
                    proposed_sha256="h2",
                    before="",
                    after=broken_json,
                    summary="Add broken json",
                    status="proposed",
                ),
            ],
            summary="JSON test change set",
            created_at=time.time(),
        )

        with DisposableCandidateWorkspace(self.proj_root, cs) as ws:
            res_valid = self.engine.verify_syntax(ws, ["valid.json"])
            self.assertEqual(res_valid.status, "passed")

            res_broken = self.engine.verify_syntax(ws, ["broken.json"])
            self.assertEqual(res_broken.status, "failed")
            self.assertIn("broken.json", res_broken.error_details)
            self.assertIn("line 4", res_broken.error_details)

    def test_04_typescript_structural_validation(self) -> None:
        """Verify TypeScript structural balance checks (braces, quotes)."""
        valid_ts = 'export function add(a: number, b: number): number {\n  return a + b;\n}\n'
        unbalanced_ts = 'export function broken(a: number) {\n  if (a > 0) {\n    return a;\n}\n'

        cs = ChangeSet(
            change_set_id="cs_ts_test",
            project_id=self.project_id,
            conversation_id="conv_1",
            turn_id="turn_1",
            request_id="req_1",
            files=[
                ProposedFileChange(
                    path="valid.ts",
                    proposal_id="p5",
                    source_sha256="absent",
                    proposed_sha256="h3",
                    before="",
                    after=valid_ts,
                    summary="Add valid TS",
                    status="proposed",
                ),
                ProposedFileChange(
                    path="broken.ts",
                    proposal_id="p6",
                    source_sha256="absent",
                    proposed_sha256="h4",
                    before="",
                    after=unbalanced_ts,
                    summary="Add broken TS",
                    status="proposed",
                ),
            ],
            summary="TS test change set",
            created_at=time.time(),
        )

        with DisposableCandidateWorkspace(self.proj_root, cs) as ws:
            res_valid = self.engine.verify_syntax(ws, ["valid.ts"])
            self.assertEqual(res_valid.status, "passed")

            res_broken = self.engine.verify_syntax(ws, ["broken.ts"])
            self.assertEqual(res_broken.status, "failed")

    def test_05_assess_real_test_execution_feasibility(self) -> None:
        """Verify the 6 security prerequisites and audit verdict for isolated test execution."""
        audit = self.engine.assess_real_test_execution_feasibility()

        self.assertIn("checks", audit)
        checks = audit["checks"]
        # Must check the 6 core security invariants
        self.assertIn("process_isolation", checks)
        self.assertIn("filesystem_confinement", checks)
        self.assertIn("network_denial", checks)
        self.assertIn("resource_limits", checks)
        self.assertIn("secret_filtering", checks)
        self.assertIn("child_process_cleanup", checks)

        # Host-level execution must be truthfully reported as BLOCKED under DEC-03 and DEC-08
        self.assertEqual(audit["overall_status"], "BLOCKED")
        self.assertIn("DEC-03", audit["architecture_gates"])
        self.assertIn("DEC-08", audit["architecture_gates"])
        self.assertIn("BLOCKED", audit["recommendation"])


if __name__ == "__main__":
    unittest.main()
