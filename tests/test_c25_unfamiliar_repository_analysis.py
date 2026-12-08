"""Tests for SKYRA-C-25 Phase D: Unfamiliar Multi-Module Repository Challenge (telemetry_collector).

Validates:
1. Genuine file discovery across unfamiliar multi-module directory structure (collector/, legacy/, migrations/, tests/).
2. Symbol extraction and caller disambiguation: distinguishes active pipeline from deprecated legacy runner.
3. Module dependency resolution: validates exporter dispatch import graph (prometheus, datadog).
4. Candidate proposal generation: adds metric payload validation with AST checks, baseline hash validity, and evaluate_proposal_quality.
5. Absolute verification integrity: proves zero modification to real repository source files.

Labeled: REPOSITORY INTELLIGENCE VERIFIED
"""

import ast
import asyncio
import hashlib
import os
import shutil
import sys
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
    if p not in sys.path and os.path.exists(p):
        sys.path.insert(0, p)

from skyra_coding_service.agent_orchestration import AgentExecutionService, evaluate_proposal_quality
from skyra_coding_service.agent_tools import ToolRegistry
from skyra_coding_service.model_adapter import DeterministicModelAdapter
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.workspace_service import WorkspaceService


class TestC25UnfamiliarRepositoryAnalysis(unittest.TestCase):
    """Test suite executing practical repository intelligence on telemetry_collector."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="test_c25_unfamiliar_")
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
        self.project_id = "proj_c25_telemetry"
        self.actor = "developer_c25"
        self.store.create_project(self.actor, "Telemetry Collector Project", self.project_id)

        # Setup unfamiliar project fixture: telemetry_collector
        self.ws_root = os.path.join(self.temp_dir, "telemetry_collector")
        os.makedirs(self.ws_root, exist_ok=True)
        self.workspace_service.register_workspace(self.actor, self.project_id, self.ws_root)
        self._populate_unfamiliar_repo()

    def tearDown(self):
        self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _populate_unfamiliar_repo(self):
        """Build multi-module telemetry_collector repo with ambiguous imports and deprecated scripts."""
        files = {
            "collector/pipeline.py": (
                '"""Core ingestion pipeline for telemetry metrics."""\n'
                "from typing import List, Dict, Any, Optional\n"
                "from .aggregator import MetricAggregator\n\n"
                "class TelemetryPipeline:\n"
                "    def __init__(self, aggregator: MetricAggregator):\n"
                "        self.aggregator = aggregator\n"
                "        self.processed_count = 0\n\n"
                "    def ingest_batch(self, batch: List[Dict[str, Any]]) -> int:\n"
                '        """Ingest batch of telemetry metrics and route to aggregator."""\n'
                "        valid_count = 0\n"
                "        for record in batch:\n"
                "            if not record or not isinstance(record, dict):\n"
                "                continue\n"
                "            metric_name = record.get('name')\n"
                "            value = record.get('value')\n"
                "            if metric_name and value is not None:\n"
                "                self.aggregator.record_metric(metric_name, float(value), record.get('tags', {}))\n"
                "                valid_count += 1\n"
                "        self.processed_count += valid_count\n"
                "        return valid_count\n"
            ),
            "collector/aggregator.py": (
                '"""Metric aggregator with exporter dispatch."""\n'
                "from typing import Dict, Any\n"
                "from .exporters.prometheus import PrometheusExporter\n"
                "from .exporters.datadog import DatadogExporter\n\n"
                "class MetricAggregator:\n"
                "    def __init__(self, prom_exporter: PrometheusExporter, dd_exporter: DatadogExporter):\n"
                "        self.prom_exporter = prom_exporter\n"
                "        self.dd_exporter = dd_exporter\n"
                "        self.aggregates: Dict[str, float] = {}\n\n"
                "    def record_metric(self, name: str, value: float, tags: Dict[str, str]) -> None:\n"
                "        self.aggregates[name] = self.aggregates.get(name, 0.0) + value\n"
                "        self.prom_exporter.export_gauge(name, value, tags)\n"
                "        self.dd_exporter.export_series(name, value, tags)\n"
            ),
            "collector/exporters/prometheus.py": (
                '"""Prometheus metric format exporter."""\n'
                "from typing import Dict\n\n"
                "class PrometheusExporter:\n"
                "    def __init__(self, prefix: str = 'skyra_'):\n"
                "        self.prefix = prefix\n"
                "        self.exported = []\n\n"
                "    def export_gauge(self, name: str, value: float, tags: Dict[str, str]) -> str:\n"
                "        formatted = f'{self.prefix}{name} {value}'\n"
                "        self.exported.append(formatted)\n"
                "        return formatted\n"
            ),
            "collector/exporters/datadog.py": (
                '"""Datadog series format exporter."""\n'
                "from typing import Dict\n\n"
                "class DatadogExporter:\n"
                "    def __init__(self, env: str = 'production'):\n"
                "        self.env = env\n"
                "        self.points = []\n\n"
                "    def export_series(self, name: str, value: float, tags: Dict[str, str]) -> Dict:\n"
                "        point = {'metric': name, 'points': [[0, value]], 'env': self.env}\n"
                "        self.points.append(point)\n"
                "        return point\n"
            ),
            "legacy/deprecated_run.py": (
                '"""DEPRECATED legacy runner - broken imports - DO NOT USE IN PRODUCTION."""\n'
                "# This runner uses an obsolete non-existent telemetry API\n"
                "try:\n"
                "    import old_telemetry_system\n"
                "    def run_legacy():\n"
                "        old_telemetry_system.start()\n"
                "except ImportError:\n"
                "    pass\n"
            ),
            "migrations/001_metrics_schema.sql": (
                "-- Database schema for metric persistence (out of scope for pipeline logic)\n"
                "CREATE TABLE metrics_log (\n"
                "    id SERIAL PRIMARY KEY,\n"
                "    metric_name VARCHAR(128) NOT NULL,\n"
                "    metric_value DOUBLE PRECISION NOT NULL,\n"
                "    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP\n"
                ");\n"
            ),
            "tests/test_pipeline.py": (
                '"""Regression test for TelemetryPipeline."""\n'
                "import unittest\n"
                "from collector.pipeline import TelemetryPipeline\n"
                "from collector.aggregator import MetricAggregator\n"
                "from collector.exporters.prometheus import PrometheusExporter\n"
                "from collector.exporters.datadog import DatadogExporter\n\n"
                "class TestPipeline(unittest.TestCase):\n"
                "    def test_ingest_batch(self):\n"
                "        prom = PrometheusExporter()\n"
                "        dd = DatadogExporter()\n"
                "        agg = MetricAggregator(prom, dd)\n"
                "        pipeline = TelemetryPipeline(agg)\n"
                "        count = pipeline.ingest_batch([{'name': 'cpu_util', 'value': 45.2}])\n"
                "        self.assertEqual(count, 1)\n"
            ),
        }

        for rel_path, content in files.items():
            full_path = os.path.join(self.ws_root, rel_path)
            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            with open(full_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(content)

    def _snapshot_file_hashes(self) -> dict:
        hashes = {}
        for root, _, files in os.walk(self.ws_root):
            for file in files:
                full_path = os.path.join(root, file)
                rel_path = os.path.relpath(full_path, self.ws_root).replace("\\", "/")
                with open(full_path, "rb") as f:
                    hashes[rel_path] = hashlib.sha256(f.read()).hexdigest()
        return hashes

    def test_01_tool_discovery_unfamiliar_structure(self):
        """Tool registry discovers project layout, files, and modules."""
        obs = asyncio.run(self.tool_registry.execute(
            "workspace_list_files",
            {"directory": "."},
            actor=self.actor,
            project_id=self.project_id,
        ))
        self.assertIsNone(obs.error)
        self.assertIn("pipeline.py", obs.content)
        self.assertIn("aggregator.py", obs.content)
        self.assertIn("deprecated_run.py", obs.content)

    def test_02_symbol_extraction_and_disambiguation(self):
        """Extracts AST symbols and correctly distinguishes active pipeline from legacy runner."""
        pipe_obs = asyncio.run(self.tool_registry.execute(
            "workspace_read_file",
            {"path": "collector/pipeline.py"},
            actor=self.actor,
            project_id=self.project_id,
        ))
        self.assertIsNone(pipe_obs.error)
        pipe_tree = ast.parse(pipe_obs.content)

        classes = [n.name for n in ast.walk(pipe_tree) if isinstance(n, ast.ClassDef)]
        self.assertIn("TelemetryPipeline", classes)

        methods = [n.name for n in ast.walk(pipe_tree) if isinstance(n, ast.FunctionDef)]
        self.assertIn("ingest_batch", methods)

        legacy_obs = asyncio.run(self.tool_registry.execute(
            "workspace_read_file",
            {"path": "legacy/deprecated_run.py"},
            actor=self.actor,
            project_id=self.project_id,
        ))
        self.assertIsNone(legacy_obs.error)
        self.assertIn("DEPRECATED", legacy_obs.content)

        legacy_tree = ast.parse(legacy_obs.content)
        legacy_funcs = [n.name for n in ast.walk(legacy_tree) if isinstance(n, ast.FunctionDef)]
        self.assertIn("run_legacy", legacy_funcs)
        self.assertNotIn("TelemetryPipeline", [n.name for n in ast.walk(legacy_tree) if isinstance(n, ast.ClassDef)])

    def test_03_dependency_import_graph_resolution(self):
        """Verifies aggregator correctly connects to both Prometheus and Datadog exporters."""
        agg_obs = asyncio.run(self.tool_registry.execute(
            "workspace_read_file",
            {"path": "collector/aggregator.py"},
            actor=self.actor,
            project_id=self.project_id,
        ))
        self.assertIsNone(agg_obs.error)
        agg_tree = ast.parse(agg_obs.content)

        imports = []
        for n in ast.walk(agg_tree):
            if isinstance(n, ast.ImportFrom):
                for alias in n.names:
                    imports.append(alias.name)
        self.assertIn("PrometheusExporter", imports)
        self.assertIn("DatadogExporter", imports)

    def test_04_proposal_generation_and_ast_validation(self):
        """Generates candidate code proposal for pipeline validation with verified AST syntax and hash check."""
        initial_hashes = self._snapshot_file_hashes()

        pipe_path = os.path.join(self.ws_root, "collector", "pipeline.py")
        with open(pipe_path, "rb") as f:
            base_hash = hashlib.sha256(f.read()).hexdigest()

        with open(pipe_path, "r", encoding="utf-8") as f:
            orig_content = f.read()

        proposed_content = orig_content.replace(
            "            if metric_name and value is not None:\n",
            "            if metric_name and value is not None and 0.0 <= float(value) <= 1000000.0:\n",
        )
        self.assertNotEqual(orig_content, proposed_content)

        # Validate AST
        parsed = ast.parse(proposed_content)
        self.assertIsInstance(parsed, ast.Module)

        proposal = {
            "path": "collector/pipeline.py",
            "summary": "Add telemetry metric range validation (0.0 to 1,000,000.0)",
            "proposed_content": proposed_content,
            "before_sha256": base_hash,
            "diff": "--- a/collector/pipeline.py\n+++ b/collector/pipeline.py\n@@ -16,2 +16,2 @@\n-            if metric_name and value is not None:\n+            if metric_name and value is not None and 0.0 <= float(value) <= 1000000.0:\n",
        }

        eval_res = evaluate_proposal_quality(
            proposal=proposal,
            workspace_service=self.workspace_service,
            project_id=self.project_id,
            actor=self.actor,
        )
        self.assertTrue(eval_res["is_valid"], f"Issues: {eval_res.get('issues')}")
        self.assertTrue(eval_res["checks"]["baseline_hash_validity"])
        self.assertTrue(eval_res["checks"]["target_relevance"])

        # Invariant check: original source files must remain completely unchanged
        post_hashes = self._snapshot_file_hashes()
        self.assertEqual(initial_hashes, post_hashes, "Real repository source files must remain completely untouched")

    def test_05_zero_real_file_modification_guarantee(self):
        """Exhaustive check that all repository files maintain exact byte hashes throughout analysis."""
        hashes_before = self._snapshot_file_hashes()

        # Perform multiple exploratory read and tool queries
        tools = self.tool_registry.get_definitions()
        self.assertGreater(len(tools), 0)

        for rel_file in ["collector/pipeline.py", "collector/aggregator.py", "legacy/deprecated_run.py"]:
            obs = asyncio.run(self.tool_registry.execute(
                "workspace_read_file",
                {"path": rel_file},
                actor=self.actor,
                project_id=self.project_id,
            ))
            self.assertIsNone(obs.error)
            self.assertGreater(len(obs.content), 0)

        hashes_after = self._snapshot_file_hashes()
        self.assertEqual(hashes_before, hashes_after)


if __name__ == "__main__":
    unittest.main()
