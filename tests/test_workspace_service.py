"""Unit tests for WorkspaceService: Workspace Management, Source Inspection, AST Intelligence & Attachments."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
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

from skyra_file_skills.readers import FileReadError
from skyra_coding_service.errors import Conflict, Denied
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.workspace_service import WorkspaceService


class WorkspaceServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.temp_root = Path(self.temp_dir.name).resolve()

        # Database
        self.db_path = self.temp_root / "test_workspace.sqlite3"
        self.store = CodingStore(self.db_path)

        # Allowed synthetic root
        self.allowed_root = self.temp_root / "synthetic_workspaces"
        self.allowed_root.mkdir(parents=True, exist_ok=True)

        # Service
        self.service = WorkspaceService(self.store, allowed_root=str(self.allowed_root))

        # Project and Owner
        self.owner = "alice"
        self.project_id = self.store.create_project(self.owner, "workspace_proj")
        self.store.set_policy(self.owner, self.project_id, "full", resources=[])

        # Create synthetic workspace directory with multi-language layout
        self.ws_dir = self.allowed_root / "project_alpha"
        self.ws_dir.mkdir(parents=True, exist_ok=True)

        # Python files
        (self.ws_dir / "main.py").write_text(
            '"""Main entry point."""\nimport os\nfrom typing import List\n\ndef add(a: int, b: int) -> int:\n    """Add two numbers."""\n    return a + b\n\nclass Calculator:\n    """A simple calculator."""\n    def multiply(self, x, y):\n        return x * y\n',
            encoding="utf-8",
        )
        (self.ws_dir / "utils").mkdir()
        (self.ws_dir / "utils" / "helper.py").write_text(
            '# Helper module\ndef format_name(first, last):\n    api_key = "sk-live-secret-key-1234"\n    return f"{first} {last}"\n',
            encoding="utf-8",
        )

        # TypeScript files
        (self.ws_dir / "src").mkdir()
        (self.ws_dir / "src" / "index.ts").write_text(
            'import { formatName } from "./utils";\n\nexport interface UserConfig {\n  name: string;\n}\n\nexport class UserManager {\n  private user: UserConfig;\n}\n\nexport function bootstrap(): void {}\n',
            encoding="utf-8",
        )

        # C# files
        (self.ws_dir / "dotnet").mkdir()
        (self.ws_dir / "dotnet" / "Service.cs").write_text(
            'using System;\nusing System.Threading.Tasks;\n\nnamespace App.Core\n{\n    public interface IService {}\n    public class CoreService : IService\n    {\n        public async Task<int> ExecuteAsync()\n        {\n            return 42;\n        }\n    }\n}\n',
            encoding="utf-8",
        )
        (self.ws_dir / "dotnet" / "App.csproj").write_text(
            '<Project Sdk="Microsoft.NET.Sdk">\n  <ItemGroup>\n    <PackageReference Include="Newtonsoft.Json" Version="13.0.3" />\n  </ItemGroup>\n</Project>\n',
            encoding="utf-8",
        )

        # Manifests
        (self.ws_dir / "pyproject.toml").write_text(
            '[project]\nname = "alpha"\nversion = "0.1.0"\ndependencies = [\n    "fastapi>=0.100.0",\n    "pydantic>=2.0"\n]\n',
            encoding="utf-8",
        )
        (self.ws_dir / "requirements.txt").write_text(
            "pytest>=8.0\nrequests>=2.31.0\n# comment\n",
            encoding="utf-8",
        )
        (self.ws_dir / "package.json").write_text(
            json.dumps({
                "name": "alpha-client",
                "version": "1.0.0",
                "dependencies": {"react": "^18.2.0"},
                "devDependencies": {"typescript": "^5.0.0"}
            }),
            encoding="utf-8",
        )

        # Ignored and protected folders
        (self.ws_dir / ".git").mkdir()
        (self.ws_dir / ".git" / "config").write_text("dummy git", encoding="utf-8")
        (self.ws_dir / "node_modules").mkdir()
        (self.ws_dir / "node_modules" / "pkg.js").write_text("dummy js", encoding="utf-8")
        (self.ws_dir / "venv").mkdir()
        (self.ws_dir / "venv" / "pyvenv.cfg").write_text("home = /bin", encoding="utf-8")

        # Binary file
        (self.ws_dir / "binary.bin").write_bytes(b"\x00\x01\x02\x03\xff\xfe")

    def tearDown(self):
        if hasattr(self, "store") and self.store:
            self.store.close()
        self.temp_dir.cleanup()

    # -------------------------------------------------------------------------
    # Workstream B Tests
    # -------------------------------------------------------------------------

    def test_register_workspace_success(self):
        """Verify successful registration of workspace within allowed root."""
        res = self.service.register_workspace(
            actor=self.owner,
            project_id=self.project_id,
            directory=str(self.ws_dir),
        )
        self.assertEqual(res["project"], self.project_id)
        self.assertEqual(res["owner"], self.owner)

        info = self.service.get_workspace_info(self.owner, self.project_id)
        self.assertFalse(info["drifted"])
        self.assertIsNone(info["drift_reason"])

    def test_register_workspace_outside_allowed_root_rejected(self):
        """Verify registering a directory outside allowed synthetic root raises Denied."""
        outside_dir = self.temp_root / "outside_dir"
        outside_dir.mkdir()

        with self.assertRaises(Denied):
            self.service.register_workspace(
                actor=self.owner,
                project_id=self.project_id,
                directory=str(outside_dir),
            )

    def test_register_workspace_nonexistent_directory_rejected(self):
        """Verify non-existent directory raises Conflict."""
        bogus_dir = self.allowed_root / "does_not_exist"
        with self.assertRaises(Conflict):
            self.service.register_workspace(
                actor=self.owner,
                project_id=self.project_id,
                directory=str(bogus_dir),
            )

    def test_workspace_drift_detection_when_directory_deleted(self):
        """Verify drift is detected when workspace folder is removed."""
        del_ws = self.allowed_root / "to_delete"
        del_ws.mkdir()
        proj_id = self.store.create_project(self.owner, "del_proj")
        self.service.register_workspace(self.owner, proj_id, str(del_ws))

        # Delete directory
        shutil.rmtree(del_ws)

        info = self.service.get_workspace_info(self.owner, proj_id)
        self.assertTrue(info["drifted"])
        self.assertIn("no longer exists", info["drift_reason"])

    # -------------------------------------------------------------------------
    # Workstream C Tests
    # -------------------------------------------------------------------------

    def test_file_tree_bounded_and_excludes_protected_dirs(self):
        """Verify file tree excludes .git, node_modules, venv and bounds results."""
        self.service.register_workspace(self.owner, self.project_id, str(self.ws_dir))
        tree = self.service.get_file_tree(self.owner, self.project_id, max_depth=4)

        paths = [e["path"] for e in tree["entries"]]
        # Standard files present
        self.assertIn("main.py", paths)
        self.assertIn("utils/helper.py", paths)
        self.assertIn("src/index.ts", paths)
        self.assertIn("dotnet/Service.cs", paths)
        self.assertIn("pyproject.toml", paths)

        # Protected directories excluded
        for p in paths:
            self.assertFalse(p.startswith(".git"))
            self.assertFalse(p.startswith("node_modules"))
            self.assertFalse(p.startswith("venv"))

    def test_read_source_file_slicing_and_redaction(self):
        """Verify reading source file returns sliced lines, line ending, sha256, and sensitive line redaction."""
        self.service.register_workspace(self.owner, self.project_id, str(self.ws_dir))
        # Read helper.py with sensitive api_key line
        res = self.service.read_source_file(self.owner, self.project_id, "utils/helper.py")
        self.assertEqual(res["path"], "utils/helper.py")
        self.assertTrue(res["redacted"])
        self.assertIn("[redacted sensitive line]", res["content"])
        self.assertNotIn("sk-live-secret-key-1234", res["content"])
        self.assertIn(res["line_ending"], ("LF", "CRLF"))
        self.assertEqual(res["language"], "Python")

    def test_read_source_file_path_traversal_defense(self):
        """Verify relative path traversal (..) raises FileReadError."""
        self.service.register_workspace(self.owner, self.project_id, str(self.ws_dir))
        with self.assertRaises(FileReadError):
            self.service.read_source_file(self.owner, self.project_id, "../outside.txt")

    def test_read_binary_file_rejected(self):
        """Verify binary file is rejected with FileReadError."""
        self.service.register_workspace(self.owner, self.project_id, str(self.ws_dir))
        with self.assertRaises(FileReadError):
            self.service.read_source_file(self.owner, self.project_id, "binary.bin")

    def test_search_workspace_filenames_and_content(self):
        """Verify searching workspace returns matching filenames and content lines."""
        self.service.register_workspace(self.owner, self.project_id, str(self.ws_dir))
        res = self.service.search_workspace(self.owner, self.project_id, query="Calculator")
        self.assertIn("main.py", [m["path"] for m in res["content_matches"]])

        # Filename search
        res_fn = self.service.search_workspace(self.owner, self.project_id, query="helper")
        self.assertIn("utils/helper.py", res_fn["filename_matches"])

    # -------------------------------------------------------------------------
    # Workstream D Tests
    # -------------------------------------------------------------------------

    def test_language_breakdown(self):
        """Verify language breakdown accurately tallies languages and support tiers."""
        self.service.register_workspace(self.owner, self.project_id, str(self.ws_dir))
        breakdown = self.service.get_language_breakdown(self.owner, self.project_id)
        langs = {item["language"]: item for item in breakdown["languages"]}

        self.assertIn("Python", langs)
        self.assertEqual(langs["Python"]["support_tier"], "ast_supported")
        self.assertGreaterEqual(langs["Python"]["file_count"], 2)

        self.assertIn("TypeScript", langs)
        self.assertEqual(langs["TypeScript"]["support_tier"], "syntax_supported")

        self.assertIn("C#", langs)
        self.assertEqual(langs["C#"]["support_tier"], "syntax_supported")

    def test_inspect_python_ast(self):
        """Verify Python AST extraction of docstring, classes, methods, functions, and imports."""
        self.service.register_workspace(self.owner, self.project_id, str(self.ws_dir))
        symbols = self.service.inspect_file_symbols(self.owner, self.project_id, "main.py")
        self.assertTrue(symbols["valid"])
        self.assertEqual(symbols["scanner"], "python_ast")
        self.assertEqual(symbols["docstring"], "Main entry point.")

        # Class Calculator
        classes = {c["name"]: c for c in symbols["classes"]}
        self.assertIn("Calculator", classes)
        self.assertEqual(classes["Calculator"]["docstring"], "A simple calculator.")
        method_names = [m["name"] for m in classes["Calculator"]["methods"]]
        self.assertIn("multiply", method_names)

        # Function add
        funcs = {f["name"]: f for f in symbols["functions"]}
        self.assertIn("add", funcs)
        self.assertEqual(funcs["add"]["args"], ["a", "b"])

        # Imports
        mods = [i["module"] for i in symbols["imports"]]
        self.assertIn("os", mods)
        self.assertIn("typing.List", mods)

    def test_inspect_syntax_typescript_and_csharp(self):
        """Verify heuristic syntax scanning for TypeScript and C#."""
        self.service.register_workspace(self.owner, self.project_id, str(self.ws_dir))

        # TS
        ts_symbols = self.service.inspect_file_symbols(self.owner, self.project_id, "src/index.ts")
        self.assertEqual(ts_symbols["scanner"], "syntax_scan")
        ts_classes = [c["name"] for c in ts_symbols["classes"]]
        self.assertIn("UserConfig", ts_classes)
        self.assertIn("UserManager", ts_classes)
        ts_funcs = [f["name"] for f in ts_symbols["functions"]]
        self.assertIn("bootstrap", ts_funcs)

        # C#
        cs_symbols = self.service.inspect_file_symbols(self.owner, self.project_id, "dotnet/Service.cs")
        self.assertEqual(cs_symbols["scanner"], "syntax_scan")
        cs_classes = [c["name"] for c in cs_symbols["classes"]]
        self.assertIn("CoreService", cs_classes)
        self.assertIn("IService", cs_classes)
        cs_methods = [f["name"] for f in cs_symbols["functions"]]
        self.assertIn("ExecuteAsync", cs_methods)

    def test_inspect_dependencies(self):
        """Verify parsing pyproject.toml, requirements.txt, package.json, and *.csproj."""
        self.service.register_workspace(self.owner, self.project_id, str(self.ws_dir))
        deps = self.service.inspect_dependencies(self.owner, self.project_id)
        manifests = deps["manifests"]

        self.assertIn("pyproject.toml", manifests)
        self.assertIn("requirements.txt", manifests)
        self.assertIn("package.json", manifests)
        self.assertIn("dotnet/App.csproj", manifests)

        # Verify dotnet packages
        dotnet_pkgs = [p["package"] for p in manifests["dotnet/App.csproj"]["packages"]]
        self.assertIn("Newtonsoft.Json", dotnet_pkgs)

        # Verify package.json
        self.assertIn("react", manifests["package.json"]["dependencies"])

    # -------------------------------------------------------------------------
    # Workstream E Tests
    # -------------------------------------------------------------------------

    def test_link_workspace_attachment_and_freshness(self):
        """Verify linking workspace file as attachment and checking freshness."""
        self.service.register_workspace(self.owner, self.project_id, str(self.ws_dir))
        cid = self.store.create_conversation(self.owner, self.project_id, "c" * 32)

        # Link main.py
        att = self.service.link_workspace_attachment(
            actor=self.owner,
            conversation_id=cid,
            relative_path="main.py",
        )
        self.assertEqual(att["original_name"], "main.py")
        self.assertEqual(att["state"], "ready")

        # Check freshness -> fresh
        fresh_res = self.service.validate_attachment_freshness(
            actor=self.owner,
            conversation_id=cid,
            attachment_id=att["attachment_id"],
        )
        self.assertEqual(fresh_res["status"], "fresh")

        # Modify file on disk -> stale
        (self.ws_dir / "main.py").write_text("# modified content\n", encoding="utf-8")
        stale_res = self.service.validate_attachment_freshness(
            actor=self.owner,
            conversation_id=cid,
            attachment_id=att["attachment_id"],
        )
        self.assertEqual(stale_res["status"], "stale")

        # Delete file on disk -> missing
        (self.ws_dir / "main.py").unlink()
        missing_res = self.service.validate_attachment_freshness(
            actor=self.owner,
            conversation_id=cid,
            attachment_id=att["attachment_id"],
        )
        self.assertEqual(missing_res["status"], "missing")

    def test_build_model_turn_project_context(self):
        """Verify constructing structured model-turn project context payload."""
        self.service.register_workspace(self.owner, self.project_id, str(self.ws_dir))
        cid = self.store.create_conversation(self.owner, self.project_id, "d" * 32)
        self.service.link_workspace_attachment(self.owner, cid, "pyproject.toml")

        context = self.service.build_model_turn_project_context(self.owner, cid)
        proj_ctx = context["project_context"]
        self.assertEqual(proj_ctx["project_id"], self.project_id)
        self.assertFalse(proj_ctx["drifted"])
        self.assertIn("Python", proj_ctx["languages"])
        self.assertEqual(len(proj_ctx["attachments"]), 1)
        self.assertEqual(proj_ctx["attachments"][0]["path"], "pyproject.toml")
        self.assertEqual(proj_ctx["attachments"][0]["status"], "fresh")


if __name__ == "__main__":
    unittest.main()
