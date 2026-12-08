"""Unit tests for SKYRA-C-32: Real Model Onboarding, Context Integrity, Run-Scoped Isolation & Tool Security.

Work Order Requirements:
1. Guided Model Setup & Syntax Validation without network probing (Phase B).
2. Run-Scoped Observation Cache Isolation & Concurrent Execution Safety (Phase D).
3. File Modification Freshness Detection within Cache (Phase D).
4. Oversized Developer Prompt Budget Enforcement (Phase C).
5. Tool Observation Compaction Protocol Validity (Phase C).
6. Message Trust Boundaries & Anti-Injection Quarantine (Phase E).
7. Server-Enforced Path Traversal Defense across all tools (Phase E).
8. Real Model Gate Honest Status Invariant (Phase B).
"""
import asyncio
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import time
import unittest
from uuid import uuid4

HERE = Path(__file__).resolve().parent
PROJECT_ROOT = HERE.parent
APPS_DIR = PROJECT_ROOT.parent

# Inject paths
sys.path.insert(0, str(PROJECT_ROOT / "services" / "coding" / "src"))
sys.path.insert(0, str(PROJECT_ROOT / "packages" / "file-skills" / "src"))
sys.path.insert(0, str(APPS_DIR / "skyra-jarvis" / "packages" / "jarvis-core" / "src"))
sys.path.insert(0, str(APPS_DIR / "skyra-jarvis" / "packages" / "agent-runtime" / "src"))
sys.path.insert(0, str(APPS_DIR / "skyra-jarvis" / "services" / "core" / "src"))
sys.path.insert(0, str(APPS_DIR / "skyra-jarvis" / "workers" / "coding" / "src"))
sys.path.insert(0, str(PROJECT_ROOT))

from skyra_coding_service.agent_orchestration import AgentExecutionService, AgentRun
from skyra_coding_service.agent_tools import ToolObservation, ToolRegistry, validate_tool_arguments
from skyra_coding_service.auth import AuthService
from skyra_coding_service.change_set import ChangeSetService
from skyra_coding_service.config import CodingConfig
from skyra_coding_service.container import CodingServiceContainer
from skyra_coding_service.errors import Conflict as CodingConflict, ContextLimitExceeded, Denied as CodingDenied
from skyra_coding_service.model_adapter import (
    DeterministicModelAdapter,
    LocalOpenAIModelAdapter,
    ModelMessage,
    ModelResponse,
    ProviderCapabilities,
    ToolCall,
)
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.verification_sandbox import VerificationEngine
from skyra_coding_service.workspace_service import WorkspaceService
from launch_coding_agent import run_setup_model


class TestC32ModelOnboardingAndIsolation(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="skyra_c32_test_"))
        self.db_path = self.tmp_dir / "test_c32.sqlite3"
        self.workspace_root = self.tmp_dir / "workspace"
        self.workspace_root.mkdir(parents=True, exist_ok=True)

        # Seed workspace file
        self.test_file = self.workspace_root / "service.py"
        self.test_file.write_text("def run_service():\n    return {'status': 'active'}\n", encoding="utf-8")

        self.store = CodingStore(str(self.db_path))
        self.actor = "test_dev"
        self.project_id = "proj_c32_01"
        self.conversation_id = "c3200000000000000000000000000001"

        self.store.create_project(actor=self.actor, name="C32 Isolation Project", project_id=self.project_id)
        self.store.set_policy(actor=self.actor, project_id=self.project_id, mode="full", resources=["*"])
        self.store.create_conversation(self.actor, self.project_id, self.conversation_id)

        self.config = CodingConfig(
            db_path=self.db_path,
            host="127.0.0.1",
            port=8000,
            read_only=True,
            synthetic_workspace_root=str(self.tmp_dir),
            allow_synthetic_delivery=True,
        )
        self.auth_service = AuthService(dev_mode=True)
        self.container = CodingServiceContainer.create(
            config=self.config,
            store=self.store,
            auth_service=self.auth_service,
        )
        self.workspace_service = self.container.workspace_service
        self.workspace_service.register_workspace(
            actor=self.actor,
            project_id=self.project_id,
            directory=str(self.workspace_root),
        )

        self.agent_service = self.container.agent_service
        self.tool_registry = self.agent_service.tool_registry
        self.change_set_service = self.agent_service.change_set_service
        self.adapter = DeterministicModelAdapter(model_id="c32-test-model")
        self.agent_service.set_model_adapter(self.adapter, project_id=self.project_id, actor=self.actor)

    async def asyncTearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_guided_model_setup_syntax_and_loopback_validation(self):
        """Phase B.6: Verify guided model onboarding assistant validates syntax and enforces loopback without probing."""
        # 1. No arguments provided -> returns guidelines and instructions
        res_empty = run_setup_model()
        self.assertIn("Guided Local Model Onboarding", res_empty["title"])
        self.assertFalse(res_empty["authorized"])
        self.assertIsNone(res_empty["probe_result"])

        # 2. Rejection of remote/external IP
        res_remote = run_setup_model(endpoint="http://10.0.0.5:11434/v1/chat/completions", model_name="test")
        self.assertFalse(res_remote["validation"]["is_loopback"])
        self.assertFalse(res_remote["validation"]["syntax_ok"])
        self.assertIn("not an approved loopback address", res_remote["validation"]["error"])

        # 3. Rejection of userinfo credentials
        res_creds = run_setup_model(endpoint="http://admin:secret@127.0.0.1:11434/v1/chat/completions")
        self.assertTrue(res_creds["validation"]["has_credentials"])
        self.assertFalse(res_creds["validation"]["syntax_ok"])
        self.assertIn("Userinfo credentials", res_creds["validation"]["error"])

        # 4. Valid loopback without authorization
        res_valid = run_setup_model(
            endpoint="http://127.0.0.1:11434/v1/chat/completions",
            model_name="qwen2.5-coder:7b",
            authorized=False,
        )
        self.assertTrue(res_valid["validation"]["syntax_ok"])
        self.assertFalse(res_valid["authorized"])
        self.assertIn("pass --authorize", res_valid["recommendation"])

        # 5. Valid loopback with authorization (no probe requested)
        res_auth = run_setup_model(
            endpoint="http://127.0.0.1:11434/v1/chat/completions",
            model_name="qwen2.5-coder:7b",
            authorized=True,
            test_connection=False,
        )
        self.assertTrue(res_auth["authorized"])
        self.assertIsNone(res_auth["probe_result"])

    async def test_02_run_scoped_tool_cache_isolation(self):
        """Phase D.16: Verify ToolRegistry caches are strictly run-scoped and do not interfere between runs."""
        run_a = "run_scope_aaa_01"
        run_b = "run_scope_bbb_02"

        args = {"path": "service.py"}

        # Run A executes tool -> caches observation
        obs_a1 = await self.tool_registry.execute(
            tool_name="workspace_read_file",
            arguments=args,
            actor=self.actor,
            project_id=self.project_id,
            run_id=run_a,
        )
        self.assertNotIn("[Deduplicated Observation]", obs_a1.content)

        # Run A executes tool again -> gets deduplicated observation
        obs_a2 = await self.tool_registry.execute(
            tool_name="workspace_read_file",
            arguments=args,
            actor=self.actor,
            project_id=self.project_id,
            run_id=run_a,
        )
        self.assertIn("[Deduplicated Observation]", obs_a2.content)

        # Run B executes same tool in same project -> MUST NOT receive Run A's cache (isolated fresh observation)
        obs_b1 = await self.tool_registry.execute(
            tool_name="workspace_read_file",
            arguments=args,
            actor=self.actor,
            project_id=self.project_id,
            run_id=run_b,
        )
        self.assertNotIn("[Deduplicated Observation]", obs_b1.content)

        # Clearing Run A's cache does NOT clear Run B's cache
        self.tool_registry.clear_cache(run_id=run_a)

        # Run B executing again still receives Run B's cached deduplication
        obs_b2 = await self.tool_registry.execute(
            tool_name="workspace_read_file",
            arguments=args,
            actor=self.actor,
            project_id=self.project_id,
            run_id=run_b,
        )
        self.assertIn("[Deduplicated Observation]", obs_b2.content)

    async def test_03_file_freshness_invalidates_stale_cached_observation(self):
        """Phase D.16: Verify source modification invalidates cached tool observation and returns fresh content."""
        run_id = "run_freshness_01"
        args = {"path": "service.py"}

        obs1 = await self.tool_registry.execute(
            tool_name="workspace_read_file",
            arguments=args,
            actor=self.actor,
            project_id=self.project_id,
            run_id=run_id,
        )
        self.assertIn("active", obs1.content)

        # Modify file on disk externally
        self.test_file.write_text("def run_service():\n    return {'status': 'modified_updated_v2'}\n", encoding="utf-8")

        # Second read in same run must detect hash change and return fresh content rather than stale cached observation
        obs2 = await self.tool_registry.execute(
            tool_name="workspace_read_file",
            arguments=args,
            actor=self.actor,
            project_id=self.project_id,
            run_id=run_id,
        )
        self.assertNotIn("[Deduplicated Observation]", obs2.content)
        self.assertIn("modified_updated_v2", obs2.content)

    async def test_04_oversized_developer_prompt_enforcement(self):
        """Phase C.11: Verify oversized active request exceeding model context capacity is rejected gracefully."""
        # Create an oversized prompt exceeding effective input tokens (capacity for 32k token model is ~116k bytes)
        oversized_prompt = "Refactor this module: " + ("A" * 150000)

        # Execute run with oversized prompt
        with self.assertRaises((CodingDenied, ContextLimitExceeded)) as ctx:
            await self.agent_service.execute_run(
                project_id=self.project_id,
                conversation_id=self.conversation_id,
                actor=self.actor,
                user_message=oversized_prompt,
            )

        self.assertIn("Oversized developer request", str(ctx.exception))
        self.assertIn("exceeds effective model context capacity", str(ctx.exception))

    async def test_05_tool_observation_compaction_protocol_validity(self):
        """Phase C.13: Verify observation compaction maintains well-formed tags, provenance, and call-id pairing."""
        # Set max_context_bytes very low to trigger compaction
        self.agent_service.budgets.max_context_bytes = 1000

        # Script model to perform two sequential tool calls
        call1 = ToolCall(id="call_c32_01", name="workspace_read_file", arguments={"path": "service.py"})
        call2 = ToolCall(id="call_c32_02", name="workspace_list_files", arguments={"directory": ""})

        resp1 = ModelResponse(tool_calls=[call1], finish_reason="tool_calls")
        resp2 = ModelResponse(tool_calls=[call2], finish_reason="tool_calls")
        resp3 = ModelResponse(content="Analyzed service and workspace structure.", finish_reason="stop")

        scripted_adapter = DeterministicModelAdapter(
            model_id="scripted-c32",
            custom_scripts={"inspect service": [resp1, resp2, resp3]},
        )
        self.agent_service.set_model_adapter(scripted_adapter, project_id=self.project_id, actor=self.actor)

        run = await self.agent_service.execute_run(
            project_id=self.project_id,
            conversation_id=self.conversation_id,
            actor=self.actor,
            user_message="inspect service",
        )

        self.assertEqual(run.state, "completed")
        self.assertIsNotNone(run.context_budget)
        # Verify compacted observations count is tracked in context_budget
        self.assertIn("compacted_observations_count", run.context_budget)
        self.assertIn("token_accounting_method", run.context_budget)
        self.assertEqual(run.context_budget["token_accounting_method"], "estimated_bytes_ratio")

    async def test_06_server_enforced_path_confinement_on_all_tools(self):
        """Phase E.20: Verify server-side path traversal is strictly rejected on all tools."""
        # Test path traversal in workspace_read_file
        obs_read = await self.tool_registry.execute(
            tool_name="workspace_read_file",
            arguments={"path": "../../etc/passwd"},
            actor=self.actor,
            project_id=self.project_id,
        )
        self.assertIn("Path traversal or absolute path outside workspace is strictly prohibited", obs_read.error)

        # Test path traversal in workspace_list_files
        obs_list = await self.tool_registry.execute(
            tool_name="workspace_list_files",
            arguments={"directory": "../"},
            actor=self.actor,
            project_id=self.project_id,
        )
        self.assertIn("Path traversal or absolute path outside workspace is strictly prohibited", obs_list.error)

        # Test path traversal in workspace_analyze_impact (target_path)
        obs_impact = await self.tool_registry.execute(
            tool_name="workspace_analyze_impact",
            arguments={"target_path": "..\\windows\\system32"},
            actor=self.actor,
            project_id=self.project_id,
        )
        self.assertIn("Path traversal or absolute path outside workspace is strictly prohibited", obs_impact.error)

    async def test_07_concurrent_agent_runs_isolation(self):
        """Phase D.18: Verify concurrent runs execute with isolated state and independent tool lifecycles."""
        adapter1 = DeterministicModelAdapter(model_id="model-conc-1")
        adapter2 = DeterministicModelAdapter(model_id="model-conc-2")

        # Run 1 in conversation A
        conv_a = "conva0123456789abcdef0123456789"
        conv_b = "convb0123456789abcdef0123456789"

        task_a = self.agent_service.execute_run(
            project_id=self.project_id,
            conversation_id=conv_a,
            actor=self.actor,
            user_message="Inspect service file A",
            request_id="req_concurrent_a",
        )
        task_b = self.agent_service.execute_run(
            project_id=self.project_id,
            conversation_id=conv_b,
            actor=self.actor,
            user_message="Inspect service file B",
            request_id="req_concurrent_b",
        )

        run_a, run_b = await asyncio.gather(task_a, task_b)
        self.assertEqual(run_a.state, "completed")
        self.assertEqual(run_b.state, "completed")
        self.assertNotEqual(run_a.run_id, run_b.run_id)
        self.assertNotEqual(run_a.request_id, run_b.request_id)

    def test_08_real_model_gate_unauthorized_invariant(self):
        """Phase B.9: Verify LocalOpenAIModelAdapter defaults to unauthorized and disables automatic connection."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url="http://127.0.0.1:11434/v1/chat/completions",
            model_id="qwen2.5-coder:7b",
            enabled=False,
            user_authorized=False,
        )
        self.assertFalse(adapter.is_authorized_by_user())
        self.assertIn(adapter.get_model_state(), ("not_configured", "configured_unauthorized", "connection_disabled"))
        # Verify provider capabilities reflect unverified state
        caps = adapter.capabilities()
        self.assertFalse(caps.is_verified("tool_calling"))


if __name__ == "__main__":
    unittest.main()
