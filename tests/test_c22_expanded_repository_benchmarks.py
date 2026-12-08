"""Expanded Repository Intelligence Accuracy Benchmarks for SKYRA-C-22.

Workstream E: Evaluates cross-file impact analysis and repository intelligence
against held-out benchmarks covering:
  1. Import aliases (import numpy as np, from sklearn.metrics import mean_squared_error as mse)
  2. Multi-level relative imports (from ...common.auth import token, from ..models import User)
  3. Same-named symbols across different modules (auth.validate vs schema.validate)
  4. TypeScript path aliases (@/components/Button, ~/utils/format)
  5. Barrel re-exports and type-only imports (import type { UserConfig } from './config')
  6. Circular dependencies (module_a <-> module_b)
  7. Clear categorization of call sites:
     - Proven code callers (active code invocations)
     - Comment mentions (# TODO: call reserve_stock)
     - String references (logger.info("Calling reserve_stock"))
  8. Unresolved import identification

Calculates TP, FP, FN, Precision, and Recall for proven code callers vs text mentions.
"""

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

from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.workspace_service import WorkspaceService


class TestC22ExpandedRepositoryBenchmarks(unittest.TestCase):
    """Executes expanded repository intelligence benchmarks."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="skyra_c22_bench_")
        self.db_path = os.path.join(self.temp_dir, "expanded_benchmark.db")
        self.store = CodingStore(self.db_path)
        self.workspace_svc = WorkspaceService(store=self.store, allowed_root=self.temp_dir)
        self.project_id = "bench_expanded_c22_proj"
        self.proj_dir = os.path.join(self.temp_dir, "workspace")
        os.makedirs(self.proj_dir, exist_ok=True)
        self.store.create_project(actor="controller", name="Expanded Benchmark", project_id=self.project_id)
        self.workspace_svc.register_workspace(actor="controller", project_id=self.project_id, directory=self.proj_dir)
        self._build_held_out_benchmark_repo()

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _write_file(self, rel_path: str, content: str):
        full_path = os.path.join(self.proj_dir, rel_path)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, "w", encoding="utf-8") as f:
            f.write(content)

    def _build_held_out_benchmark_repo(self):
        # 1. Package manifests
        self._write_file("pyproject.toml", '[project]\nname = "analytics-suite"\nversion = "2.2.0"\n')
        self._write_file("package.json", '{"name": "analytics-web", "version": "2.2.0"}')

        # 2. Multi-level relative imports & Import aliases
        self._write_file("common/__init__.py", "")
        self._write_file("common/auth.py", "def get_token():\n    return 'auth_tok_123'\n")
        self._write_file("models/__init__.py", "")
        self._write_file("models/user.py", "class User:\n    def __init__(self, name):\n        self.name = name\n")
        
        self._write_file("services/deep/nested/handler.py", (
            "from ...common.auth import get_token\n"
            "from ...models.user import User\n"
            "import numpy as np\n"
            "from sklearn.metrics import mean_squared_error as mse\n"
            "\n"
            "def handle_request():\n"
            "    tok = get_token()\n"
            "    u = User('Alice')\n"
            "    return {'token': tok, 'user': u.name}\n"
        ))

        # 3. Same-named symbols across different modules
        self._write_file("auth/validator.py", (
            "def validate(token: str) -> bool:\n"
            "    return len(token) > 0\n"
        ))
        self._write_file("schema/validator.py", (
            "def validate(payload: dict) -> bool:\n"
            "    return 'id' in payload\n"
        ))
        self._write_file("controllers/auth_ctrl.py", (
            "from auth.validator import validate\n"
            "def authenticate():\n"
            "    return validate('token_abc')\n"
        ))
        self._write_file("controllers/schema_ctrl.py", (
            "from schema.validator import validate\n"
            "def check_body():\n"
            "    return validate({'id': 1})\n"
        ))

        # 4. TypeScript path aliases (@/ and ~/) & barrel re-exports & type-only imports
        self._write_file("src/components/Button.tsx", (
            "export interface ButtonProps {\n"
            "  label: string;\n"
            "}\n"
            "export function Button({ label }: ButtonProps) {\n"
            "  return `<button>${label}</button>`;\n"
            "}\n"
        ))
        self._write_file("src/components/index.ts", "export * from './Button';\n")
        self._write_file("src/utils/format.ts", (
            "export function formatCurrency(amount: number): string {\n"
            "  return `$${amount.toFixed(2)}`;\n"
            "}\n"
        ))
        self._write_file("src/views/PaymentView.tsx", (
            "import { Button } from '@/components/Button';\n"
            "import { formatCurrency } from '~/utils/format';\n"
            "export function PaymentView() {\n"
            "  return Button({ label: formatCurrency(100) });\n"
            "}\n"
        ))
        self._write_file("src/types/user.ts", "export interface UserConfig { theme: string; }\n")
        self._write_file("src/views/SettingsView.tsx", (
            "import type { UserConfig } from '../types/user';\n"
            "export function getSetting(): UserConfig { return { theme: 'dark' }; }\n"
        ))

        # 5. Circular imports
        self._write_file("pipeline/module_a.py", (
            "from pipeline.module_b import process_b\n"
            "def process_a(x):\n"
            "    return process_b(x) + 1\n"
        ))
        self._write_file("pipeline/module_b.py", (
            "from pipeline.module_a import process_a\n"
            "def process_b(x):\n"
            "    return x * 2\n"
        ))

        # 6. Target symbol for call site categorization: reserve_stock
        self._write_file("inventory/catalog.py", (
            "class Catalog:\n"
            "    def reserve_stock(self, sku: str, quantity: int) -> bool:\n"
            "        return True\n"
        ))
        self._write_file("fulfillment/order_service.py", (
            "from inventory.catalog import Catalog\n"
            "def fulfill_order(sku: str):\n"
            "    c = Catalog()\n"
            "    return c.reserve_stock(sku, 5)\n"
        ))
        self._write_file("fulfillment/notes.py", (
            "# Developer notes\n"
            "# TODO: call reserve_stock before scheduling dispatch\n"
            "# Also reserve_stock should be wrapped in transaction\n"
            "def read_notes():\n"
            "    return 'ok'\n"
        ))
        self._write_file("fulfillment/logger.py", (
            "def log_action():\n"
            "    msg = 'Initiating reserve_stock protocol for order'\n"
            "    return msg\n"
        ))

    def _calc_metrics(self, actual: set, expected: set):
        tp = len(actual & expected)
        fp = len(actual - expected)
        fn = len(expected - actual)
        precision = tp / (tp + fp) if (tp + fp) > 0 else 1.0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 1.0
        return {"tp": tp, "fp": fp, "fn": fn, "precision": precision, "recall": recall}

    def test_01_multi_level_relative_imports_and_aliases(self):
        """Workstream E: Multi-level relative imports (from ...common.auth import get_token)."""
        impact = self.workspace_svc.analyze_cross_file_impact(
            actor="controller",
            project_id=self.project_id,
            target_path="common/auth.py",
            symbol_names=["get_token"],
        )
        self.assertIn("services/deep/nested/handler.py", impact["importers"])
        self.assertTrue(len(impact["unresolved_imports"]) > 0)
        # Unresolved third-party imports detected cleanly
        self.assertTrue(any("numpy" in u for u in impact["unresolved_imports"]))

    def test_02_same_named_symbols_different_modules(self):
        """Workstream E: Distinguish auth.validator.validate vs schema.validator.validate."""
        auth_impact = self.workspace_svc.analyze_cross_file_impact(
            actor="controller",
            project_id=self.project_id,
            target_path="auth/validator.py",
            symbol_names=["validate"],
        )
        self.assertIn("controllers/auth_ctrl.py", auth_impact["importers"])
        self.assertNotIn("controllers/schema_ctrl.py", auth_impact["importers"])

        schema_impact = self.workspace_svc.analyze_cross_file_impact(
            actor="controller",
            project_id=self.project_id,
            target_path="schema/validator.py",
            symbol_names=["validate"],
        )
        self.assertIn("controllers/schema_ctrl.py", schema_impact["importers"])
        self.assertNotIn("controllers/auth_ctrl.py", schema_impact["importers"])

    def test_03_typescript_path_aliases_and_barrel_exports(self):
        """Workstream E: Path aliases (@/ and ~/) and barrel exports."""
        btn_impact = self.workspace_svc.analyze_cross_file_impact(
            actor="controller",
            project_id=self.project_id,
            target_path="src/components/Button.tsx",
            symbol_names=["Button"],
        )
        self.assertIn("src/views/PaymentView.tsx", btn_impact["importers"])
        self.assertIn("src/components/index.ts", btn_impact["importers"])

        fmt_impact = self.workspace_svc.analyze_cross_file_impact(
            actor="controller",
            project_id=self.project_id,
            target_path="src/utils/format.ts",
            symbol_names=["formatCurrency"],
        )
        self.assertIn("src/views/PaymentView.tsx", fmt_impact["importers"])

    def test_04_circular_imports_and_type_only_imports(self):
        """Workstream E: Circular imports handled without recursion and type imports tracked."""
        circ_impact = self.workspace_svc.analyze_cross_file_impact(
            actor="controller",
            project_id=self.project_id,
            target_path="pipeline/module_a.py",
            symbol_names=["process_a"],
        )
        self.assertIn("pipeline/module_b.py", circ_impact["importers"])

        type_impact = self.workspace_svc.analyze_cross_file_impact(
            actor="controller",
            project_id=self.project_id,
            target_path="src/types/user.ts",
            symbol_names=["UserConfig"],
        )
        self.assertIn("src/views/SettingsView.tsx", type_impact["importers"])

    def test_05_call_site_categorization_and_precision_metrics(self):
        """Workstream E: Proven callers separated from comments and string literals."""
        impact = self.workspace_svc.analyze_cross_file_impact(
            actor="controller",
            project_id=self.project_id,
            target_path="inventory/catalog.py",
            symbol_names=["reserve_stock"],
        )

        proven_files = {c["file"] for c in impact["proven_callers"]}
        comment_files = {c["file"] for c in impact["comment_mentions"]}
        string_files = {c["file"] for c in impact["string_references"]}

        # Proven callers must ONLY include fulfillment/order_service.py
        self.assertIn("fulfillment/order_service.py", proven_files)
        self.assertNotIn("fulfillment/notes.py", proven_files)
        self.assertNotIn("fulfillment/logger.py", proven_files)

        # Comments must identify fulfillment/notes.py
        self.assertIn("fulfillment/notes.py", comment_files)
        self.assertNotIn("fulfillment/order_service.py", comment_files)

        # Strings must identify fulfillment/logger.py
        self.assertIn("fulfillment/logger.py", string_files)
        self.assertNotIn("fulfillment/order_service.py", string_files)

        # Calculate Precision and Recall on proven callers
        expected_callers = {"fulfillment/order_service.py"}
        metrics = self._calc_metrics(proven_files, expected_callers)
        self.assertEqual(metrics["tp"], 1)
        self.assertEqual(metrics["fp"], 0)
        self.assertEqual(metrics["fn"], 0)
        self.assertEqual(metrics["precision"], 1.0)
        self.assertEqual(metrics["recall"], 1.0)


if __name__ == "__main__":
    unittest.main()
