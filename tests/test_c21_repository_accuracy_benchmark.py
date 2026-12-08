"""Repository Intelligence Accuracy Benchmark for SKYRA-C-21.

Evaluates structure discovery, cross-file impact analysis, and symbol resolution across
5 distinct synthetic fixtures:
  1. Python App (with relative imports & symbol collisions like User vs UserProfile)
  2. TypeScript Service (with barrel re-exports & interface contracts)
  3. Mixed Frontend/Backend App (API client & routes)
  4. Nested Monorepo (packages/service_a, packages/service_b)
  5. Project F: Unfamiliar Fixture (Warehouse Inventory & Order Fulfillment)

Calculates precision, recall, false positives, and false negatives against an explicit expected-results manifest.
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


class TestC21RepositoryAccuracyBenchmark(unittest.TestCase):
    """Executes precision/recall benchmark against 5 distinct synthetic fixtures."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="skyra_c21_bench_")
        self.db_path = os.path.join(self.temp_dir, "benchmark.db")
        self.store = CodingStore(self.db_path)
        self.workspace_svc = WorkspaceService(store=self.store, allowed_root=self.temp_dir)
        self.fixtures = {}
        self._build_fixtures()

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _write_file(self, root: str, rel_path: str, content: str):
        full_path = os.path.join(root, rel_path)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, "w", encoding="utf-8") as f:
            f.write(content)

    def _build_fixtures(self):
        # ---------------------------------------------------------------------
        # Fixture 1: Python App (relative imports & symbol collision: User vs UserProfile)
        # ---------------------------------------------------------------------
        f1_id = "1" * 32
        f1_dir = os.path.join(self.temp_dir, "f1_python_app")
        os.makedirs(f1_dir, exist_ok=True)
        self.store.create_project(actor="controller", name="Python App", project_id=f1_id)
        self.workspace_svc.register_workspace(actor="controller", project_id=f1_id, directory=f1_dir)

        self._write_file(f1_dir, "pyproject.toml", '[project]\nname = "user-service"\nversion = "1.0.0"\n')
        self._write_file(f1_dir, "app.py", "from auth.user import User\n\ndef start():\n    return User(id=1)\n")
        self._write_file(f1_dir, "auth/__init__.py", "")
        self._write_file(f1_dir, "auth/user.py", "class User:\n    def __init__(self, id):\n        self.id = id\n")
        self._write_file(f1_dir, "auth/profile.py", (
            "from .user import User\n"
            "class UserProfile:\n"
            "    def __init__(self, user: User, bio: str):\n"
            "        self.user = user\n"
            "        self.bio = bio\n"
        ))
        self._write_file(f1_dir, "tests/test_user.py", (
            "import unittest\nfrom auth.user import User\n"
            "class TestUser(unittest.TestCase):\n"
            "    def test_init(self):\n        u = User(1)\n        self.assertEqual(u.id, 1)\n"
        ))
        self._write_file(f1_dir, "tests/test_profile.py", (
            "import unittest\nfrom auth.profile import UserProfile\nfrom auth.user import User\n"
            "class TestProfile(unittest.TestCase):\n"
            "    def test_profile(self):\n        p = UserProfile(User(1), 'bio')\n"
        ))
        self.fixtures["f1"] = {"id": f1_id, "dir": f1_dir}

        # ---------------------------------------------------------------------
        # Fixture 2: TypeScript Service (barrel re-exports index.ts & interfaces)
        # ---------------------------------------------------------------------
        f2_id = "2" * 32
        f2_dir = os.path.join(self.temp_dir, "f2_ts_service")
        os.makedirs(f2_dir, exist_ok=True)
        self.store.create_project(actor="controller", name="TS Service", project_id=f2_id)
        self.workspace_svc.register_workspace(actor="controller", project_id=f2_id, directory=f2_dir)

        self._write_file(f2_dir, "package.json", '{"name": "token-service", "version": "1.0.0"}')
        self._write_file(f2_dir, "src/index.ts", "export * from './tokens';\nexport * from './verifier';\n")
        self._write_file(f2_dir, "src/tokens.ts", "export interface Token {\n  jwt: string;\n  expiresAt: number;\n}\n")
        self._write_file(f2_dir, "src/verifier.ts", (
            "import { Token } from './tokens';\n"
            "export function verifyToken(t: Token): boolean {\n"
            "  return t.expiresAt > Date.now();\n"
            "}\n"
        ))
        self._write_file(f2_dir, "src/server.ts", (
            "import { verifyToken } from './verifier';\n"
            "export function handle(t: any) {\n  return verifyToken(t);\n}\n"
        ))
        self._write_file(f2_dir, "tests/tokens.test.ts", (
            "import { verifyToken } from '../src/verifier';\n"
            "describe('verifyToken', () => {\n  it('checks expiry', () => {\n    expect(verifyToken({ jwt: 'abc', expiresAt: 9999999 })).toBe(true);\n  });\n});\n"
        ))
        self.fixtures["f2"] = {"id": f2_id, "dir": f2_dir}

        # ---------------------------------------------------------------------
        # Fixture 3: Mixed Frontend/Backend App (API client & backend routes)
        # ---------------------------------------------------------------------
        f3_id = "3" * 32
        f3_dir = os.path.join(self.temp_dir, "f3_mixed_app")
        os.makedirs(f3_dir, exist_ok=True)
        self.store.create_project(actor="controller", name="Mixed App", project_id=f3_id)
        self.workspace_svc.register_workspace(actor="controller", project_id=f3_id, directory=f3_dir)

        self._write_file(f3_dir, "package.json", '{"name": "portal-app", "version": "0.1.0"}')
        self._write_file(f3_dir, "requirements.txt", "fastapi==0.110.0\nuvicorn==0.28.0\n")
        self._write_file(f3_dir, "server/main.py", "from server.routes import router\napp = router\n")
        self._write_file(f3_dir, "server/routes.py", (
            "def get_metrics():\n    return {'status': 'healthy', 'cpu': 12}\n"
        ))
        self._write_file(f3_dir, "client/api.ts", (
            "export async function fetchMetrics() {\n  const res = await fetch('/api/metrics');\n  return res.json();\n}\n"
        ))
        self._write_file(f3_dir, "client/Dashboard.tsx", (
            "import { fetchMetrics } from './api';\nexport function Dashboard() { return null; }\n"
        ))
        self._write_file(f3_dir, "tests/test_server.py", (
            "from server.routes import get_metrics\ndef test_metrics():\n    assert get_metrics()['status'] == 'healthy'\n"
        ))
        self.fixtures["f3"] = {"id": f3_id, "dir": f3_dir}

        # ---------------------------------------------------------------------
        # Fixture 4: Nested Monorepo (packages/service_a, packages/service_b)
        # ---------------------------------------------------------------------
        f4_id = "4" * 32
        f4_dir = os.path.join(self.temp_dir, "f4_monorepo")
        os.makedirs(f4_dir, exist_ok=True)
        self.store.create_project(actor="controller", name="Monorepo", project_id=f4_id)
        self.workspace_svc.register_workspace(actor="controller", project_id=f4_id, directory=f4_dir)

        self._write_file(f4_dir, "package.json", '{"name": "monorepo-root", "private": true}')
        self._write_file(f4_dir, "packages/common/index.ts", "export const VERSION = '2.0.0';\nexport function ping() { return 'pong'; }\n")
        self._write_file(f4_dir, "packages/service_a/server.ts", (
            "import { ping } from '../common/index';\nexport function runA() { return ping(); }\n"
        ))
        self._write_file(f4_dir, "packages/service_b/server.ts", (
            "import { ping, VERSION } from '../common/index';\nexport function runB() { return `${ping()} - ${VERSION}`; }\n"
        ))
        self._write_file(f4_dir, "packages/service_a/tests/a.test.ts", (
            "import { runA } from '../server';\ntest('a', () => expect(runA()).toBe('pong'));\n"
        ))
        self.fixtures["f4"] = {"id": f4_id, "dir": f4_dir}

        # ---------------------------------------------------------------------
        # Fixture 5: Project F - Unfamiliar Fixture (Warehouse Inventory & Fulfillment)
        # ---------------------------------------------------------------------
        f5_id = "5" * 32
        f5_dir = os.path.join(self.temp_dir, "f5_warehouse")
        os.makedirs(f5_dir, exist_ok=True)
        self.store.create_project(actor="controller", name="Warehouse Inventory", project_id=f5_id)
        self.workspace_svc.register_workspace(actor="controller", project_id=f5_id, directory=f5_dir)

        self._write_file(f5_dir, "pyproject.toml", '[project]\nname = "warehouse-fulfillment"\nversion = "0.5.0"\n')
        self._write_file(f5_dir, "inventory/catalog.py", (
            "class InventoryCatalog:\n"
            "    def __init__(self):\n"
            "        self.stock = {}\n"
            "    def reserve_stock(self, sku: str, count: int) -> bool:\n"
            "        available = self.stock.get(sku, 0)\n"
            "        if available >= count:\n"
            "            self.stock[sku] = available - count\n"
            "            return True\n"
            "        return False\n"
        ))
        self._write_file(f5_dir, "fulfillment/order.py", (
            "from inventory.catalog import InventoryCatalog\n"
            "class OrderProcessor:\n"
            "    def __init__(self, catalog: InventoryCatalog):\n"
            "        self.catalog = catalog\n"
            "    def place_order(self, order_id: str, sku: str, qty: int) -> bool:\n"
            "        return self.catalog.reserve_stock(sku, qty)\n"
        ))
        self._write_file(f5_dir, "fulfillment/shipping.py", (
            "from fulfillment.order import OrderProcessor\n"
            "def dispatch(order_processor: OrderProcessor, order_id: str) -> str:\n"
            "    return f'Dispatched order {order_id}'\n"
        ))
        self._write_file(f5_dir, "tests/test_fulfillment.py", (
            "import unittest\n"
            "from inventory.catalog import InventoryCatalog\n"
            "from fulfillment.order import OrderProcessor\n"
            "class TestFulfillment(unittest.TestCase):\n"
            "    def test_order_flow(self):\n"
            "        cat = InventoryCatalog()\n"
            "        cat.stock['SKU-1'] = 10\n"
            "        op = OrderProcessor(cat)\n"
            "        self.assertTrue(op.place_order('ord-1', 'SKU-1', 2))\n"
        ))
        self.fixtures["f5"] = {"id": f5_id, "dir": f5_dir}

    def _evaluate_benchmark(self, actual: set, expected: set):
        tp = len(actual & expected)
        fp = len(actual - expected)
        fn = len(expected - actual)
        precision = tp / (tp + fp) if (tp + fp) > 0 else 1.0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 1.0
        return {"tp": tp, "fp": fp, "fn": fn, "precision": precision, "recall": recall}

    def test_01_fixture1_python_relative_imports_and_symbol_collision(self):
        """Fixture 1: Verify relative import resolution and distinguishing User vs UserProfile."""
        f1 = self.fixtures["f1"]
        impact = self.workspace_svc.analyze_cross_file_impact(
            actor="controller",
            project_id=f1["id"],
            target_path="auth/user.py",
            symbol_names=["User"],
        )

        # Total importing files (source + tests)
        expected_all_importers = {"app.py", "auth/profile.py", "tests/test_user.py", "tests/test_profile.py"}
        actual_all_importers = set(impact["importers"])
        metrics_all = self._evaluate_benchmark(actual_all_importers, expected_all_importers)
        self.assertGreaterEqual(metrics_all["precision"], 0.95)
        self.assertGreaterEqual(metrics_all["recall"], 0.95)
        self.assertEqual(metrics_all["fp"], 0)

        # Source-only importing files
        expected_source_importers = {"app.py", "auth/profile.py"}
        actual_source_importers = {f for f in impact["importers"] if "test" not in f.lower()}
        metrics_src = self._evaluate_benchmark(actual_source_importers, expected_source_importers)
        self.assertGreaterEqual(metrics_src["precision"], 0.95)
        self.assertGreaterEqual(metrics_src["recall"], 0.95)
        self.assertEqual(metrics_src["fp"], 0)

        # Related tests must include both test_user.py and test_profile.py
        expected_tests = {"tests/test_user.py", "tests/test_profile.py"}
        actual_tests = set(impact["related_tests"])
        test_metrics = self._evaluate_benchmark(actual_tests, expected_tests)
        self.assertGreaterEqual(test_metrics["precision"], 0.95)
        self.assertGreaterEqual(test_metrics["recall"], 0.95)

    def test_02_fixture2_typescript_barrel_reexports(self):
        """Fixture 2: Verify TypeScript barrel re-exports (index.ts) and relative imports."""
        f2 = self.fixtures["f2"]
        impact = self.workspace_svc.analyze_cross_file_impact(
            actor="controller",
            project_id=f2["id"],
            target_path="src/tokens.ts",
            symbol_names=["Token"],
        )

        expected_importers = {"src/index.ts", "src/verifier.ts"}
        actual_importers = set(impact["importers"])
        metrics = self._evaluate_benchmark(actual_importers, expected_importers)
        self.assertGreaterEqual(metrics["precision"], 0.95)
        self.assertGreaterEqual(metrics["recall"], 0.95)

    def test_03_fixture3_mixed_frontend_backend(self):
        """Fixture 3: Verify structure discovery and routes impact in mixed app."""
        f3 = self.fixtures["f3"]
        struct = self.workspace_svc.discover_repository_structure(
            actor="controller",
            project_id=f3["id"],
        )
        self.assertIn("package.json", struct["manifests"])
        self.assertIn("requirements.txt", struct["manifests"])
        self.assertIn("server/main.py", struct["entry_points"])

        impact = self.workspace_svc.analyze_cross_file_impact(
            actor="controller",
            project_id=f3["id"],
            target_path="server/routes.py",
            symbol_names=["get_metrics"],
        )
        expected_all_importers = {"server/main.py", "tests/test_server.py"}
        actual_all_importers = set(impact["importers"])
        metrics = self._evaluate_benchmark(actual_all_importers, expected_all_importers)
        self.assertGreaterEqual(metrics["precision"], 0.95)
        self.assertGreaterEqual(metrics["recall"], 0.95)

        # Source-only importers
        expected_src = {"server/main.py"}
        actual_src = {f for f in impact["importers"] if "test" not in f.lower()}
        metrics_src = self._evaluate_benchmark(actual_src, expected_src)
        self.assertGreaterEqual(metrics_src["precision"], 0.95)
        self.assertGreaterEqual(metrics_src["recall"], 0.95)
        self.assertIn("tests/test_server.py", impact["related_tests"])

    def test_04_fixture4_nested_monorepo(self):
        """Fixture 4: Verify cross-package dependency resolution in monorepo."""
        f4 = self.fixtures["f4"]
        impact = self.workspace_svc.analyze_cross_file_impact(
            actor="controller",
            project_id=f4["id"],
            target_path="packages/common/index.ts",
            symbol_names=["ping", "VERSION"],
        )
        expected_importers = {"packages/service_a/server.ts", "packages/service_b/server.ts"}
        actual_importers = set(impact["importers"])
        metrics = self._evaluate_benchmark(actual_importers, expected_importers)
        self.assertGreaterEqual(metrics["precision"], 0.95)
        self.assertGreaterEqual(metrics["recall"], 0.95)

    def test_05_fixture5_project_f_warehouse_unfamiliar(self):
        """Fixture 5 (Project F): Verify deep catalog impact analysis on unfamiliar fixture."""
        f5 = self.fixtures["f5"]
        impact = self.workspace_svc.analyze_cross_file_impact(
            actor="controller",
            project_id=f5["id"],
            target_path="inventory/catalog.py",
            symbol_names=["InventoryCatalog", "reserve_stock"],
        )

        expected_all_importers = {"fulfillment/order.py", "tests/test_fulfillment.py"}
        actual_all_importers = set(impact["importers"])
        metrics = self._evaluate_benchmark(actual_all_importers, expected_all_importers)
        self.assertGreaterEqual(metrics["precision"], 0.95)
        self.assertGreaterEqual(metrics["recall"], 0.95)

        # Source-only importers
        expected_src = {"fulfillment/order.py"}
        actual_src = {f for f in impact["importers"] if "test" not in f.lower()}
        metrics_src = self._evaluate_benchmark(actual_src, expected_src)
        self.assertGreaterEqual(metrics_src["precision"], 0.95)
        self.assertGreaterEqual(metrics_src["recall"], 0.95)
        self.assertIn("tests/test_fulfillment.py", impact["related_tests"])

        # Caller consistency: reserve_stock called by OrderProcessor
        callers = [c for c in impact["callers"] if c["symbol"] == "reserve_stock"]
        self.assertTrue(len(callers) > 0)
        self.assertEqual(callers[0]["file"], "fulfillment/order.py")


if __name__ == "__main__":
    unittest.main()
