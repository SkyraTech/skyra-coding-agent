"""C-12 Intelligence, Provider Readiness, and API Security Verification Suite.

Validates:
1. Message schema & sequence invariants (monotonically increasing id, no created_at column).
2. Endpoint authorization & cross-project leakage prevention.
3. Durable multi-turn message persistence into SQLite across runs.
4. Model provider error hierarchy & LocalOpenAIModelAdapter loopback isolation.
5. Generalized multi-project dynamic reasoning & proposal generation.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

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

from fastapi.testclient import TestClient

from skyra_coding_service.agent_orchestration import AgentExecutionService, ToolRegistry
from skyra_coding_service.app import create_app
from skyra_coding_service.auth import AuthService
from skyra_coding_service.config import CodingConfig
from skyra_coding_service.errors import Denied as CodingDenied
from skyra_coding_service.model_adapter import (
    DeterministicModelAdapter,
    LocalOpenAIModelAdapter,
    ModelAdapterError,
    ModelMessage,
    ProviderCapabilities,
    ProviderInvalidResponseError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)
from skyra_coding_service.store.coding_store import CodingStore
from skyra_coding_service.workspace_service import WorkspaceService


class TestC12MessageSchemaAndPersistence(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp()
        self.db_path = Path(self.tmp_dir) / "c12_test.sqlite3"
        self.store = CodingStore(self.db_path)
        self.actor = "user_test_c12"

    def tearDown(self):
        if hasattr(self, "store") and not getattr(self.store, "_closed", False):
            self.store.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_schema_v11_messages_table_columns(self):
        """Verify messages table strictly contains (id, conversation, role, content, request_id) and NO created_at."""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute("PRAGMA table_info(messages)")
            cols = {row[1]: row[2] for row in cursor.fetchall()}

        self.assertIn("id", cols)
        self.assertIn("conversation", cols)
        self.assertIn("role", cols)
        self.assertIn("content", cols)
        self.assertIn("request_id", cols)
        # Verify created_at column does NOT exist in schema v11
        self.assertNotIn("created_at", cols)

    def test_02_message_ordering_is_chronological_by_id(self):
        """Verify ORDER BY id ASC guarantees strictly monotonic sequence."""
        self.store.create_project(self.actor, "Proj 1", project_id="proj-1")
        conv_id = self.store.create_conversation(self.actor, "proj-1", conversation_id="conv-order-1")

        m1 = self.store.append_message(self.actor, conv_id, "user", "First msg", request_id="req-1")
        m2 = self.store.append_message(self.actor, conv_id, "assistant", "Second msg", request_id="req-2")
        m3 = self.store.append_message(self.actor, conv_id, "user", "Third msg", request_id="req-3")

        self.assertLess(m1, m2)
        self.assertLess(m2, m3)

        messages = self.store.messages(self.actor, conv_id)
        self.assertEqual(len(messages), 3)
        self.assertEqual([m["id"] for m in messages], [m1, m2, m3])
        self.assertEqual(messages[0]["content"], "First msg")
        self.assertEqual(messages[2]["content"], "Third msg")

    def test_03_orchestrator_persists_user_and_assistant_messages(self):
        """Verify AgentExecutionService writes both user prompt and assistant response to SQLite messages."""
        proj_dir = Path(self.tmp_dir) / "proj1"
        proj_dir.mkdir(parents=True, exist_ok=True)
        (proj_dir / "calculator.py").write_text("def add(a, b): return a + b\n")

        self.store.create_project(self.actor, "Proj 1", project_id="proj-1")
        conv_id = self.store.create_conversation(self.actor, "proj-1", conversation_id="conv-persist-1")

        ws_service = WorkspaceService(self.store)
        tool_registry = ToolRegistry(ws_service)
        service = AgentExecutionService(
            store=self.store,
            workspace_service=ws_service,
            tool_registry=tool_registry,
            model_adapter=DeterministicModelAdapter(),
        )

        run = asyncio.run(service.execute_run(
            actor=self.actor,
            project_id="proj-1",
            conversation_id=conv_id,
            user_message="Explain how the calculator module works",
        ))

        self.assertEqual(run.state, "completed")
        # Check SQLite messages table directly
        persisted_messages = self.store.messages(self.actor, conv_id)
        self.assertGreaterEqual(len(persisted_messages), 2)

        user_msgs = [m for m in persisted_messages if m["role"] == "user"]
        assistant_msgs = [m for m in persisted_messages if m["role"] == "assistant"]

        self.assertTrue(any("calculator" in m["content"] for m in user_msgs))
        self.assertTrue(len(assistant_msgs) >= 1)
        self.assertEqual(assistant_msgs[-1]["content"], run.final_response)


class TestC12EndpointSecurityAndLeakagePrevention(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp()
        self.db_path = Path(self.tmp_dir) / "c12_sec.sqlite3"
        self.store = CodingStore(self.db_path)
        self.auth = AuthService()
        self.controller_a, self.token_a = self.auth.create_principal("user_alpha", "controller")
        self.controller_b, self.token_b = self.auth.create_principal("user_beta", "controller")

        self.config = CodingConfig(
            host="127.0.0.1",
            port=8000,
            db_path=self.db_path,
        )
        self.app = create_app(config=self.config, store=self.store, auth_service=self.auth)
        self.client = TestClient(self.app)

    def tearDown(self):
        if hasattr(self, "store") and not getattr(self.store, "_closed", False):
            self.store.close()
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _headers(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    def test_01_cross_project_conversation_leakage_denied(self):
        """Verify GET /v1/projects/{project_id}/chats/{session} returns 404 when chat belongs to another project."""
        headers_a = self._headers(self.token_a)

        # User A registers two projects
        p1 = self.client.post("/v1/projects", headers=headers_a, json={"id": "proj-a1", "name": "P1", "mode": "ask"})
        p2 = self.client.post("/v1/projects", headers=headers_a, json={"id": "proj-a2", "name": "P2", "mode": "ask"})
        self.assertEqual(p1.status_code, 201)
        self.assertEqual(p2.status_code, 201)

        # Create conversation in project a1
        c_resp = self.client.post("/v1/projects/proj-a1/conversations", headers=headers_a, json={"id": "chat-secret-1"})
        self.assertEqual(c_resp.status_code, 201)
        chat_id = c_resp.json()["id"]

        # Accessing chat through proj-a1 succeeds
        res_ok = self.client.get(f"/v1/projects/proj-a1/chats/{chat_id}", headers=headers_a)
        self.assertEqual(res_ok.status_code, 200)
        self.assertEqual(res_ok.json()["chat"]["id"], chat_id)

        # Attempting to access chat through proj-a2 must return 404 (cross-project leakage prevention)
        res_leak = self.client.get(f"/v1/projects/proj-a2/chats/{chat_id}", headers=headers_a)
        self.assertEqual(res_leak.status_code, 404)
        self.assertIn("Conversation not found in project", res_leak.json()["detail"])

    def test_02_cross_actor_conversation_denied(self):
        """Verify User B cannot access User A's conversations or messages."""
        headers_a = self._headers(self.token_a)
        headers_b = self._headers(self.token_b)

        self.client.post("/v1/projects", headers=headers_a, json={"id": "proj-a1", "name": "P1", "mode": "ask"})
        c_resp = self.client.post("/v1/projects/proj-a1/conversations", headers=headers_a, json={"id": "chat-private-1"})
        self.assertEqual(c_resp.status_code, 201)
        chat_id = c_resp.json()["id"]

        # User B trying to access User A's chat
        res_b = self.client.get(f"/v1/projects/proj-a1/chats/{chat_id}", headers=headers_b)
        self.assertEqual(res_b.status_code, 404)

        # User B trying to fetch messages directly
        res_msgs = self.client.get(f"/v1/conversations/{chat_id}/messages", headers=headers_b)
        self.assertEqual(res_msgs.status_code, 404)

    def test_03_bounded_message_pagination(self):
        """Verify GET /v1/conversations/{chat_id}/messages pagination limits and before_id."""
        headers = self._headers(self.token_a)
        self.client.post("/v1/projects", headers=headers, json={"id": "proj-page", "name": "Page Proj", "mode": "ask"})
        c_resp = self.client.post("/v1/projects/proj-page/conversations", headers=headers, json={"id": "chat-page-1"})
        self.assertEqual(c_resp.status_code, 201)
        chat_id = c_resp.json()["id"]

        # Append 5 messages directly into store
        for i in range(5):
            self.store.append_message("user_alpha", chat_id, "user", f"Message {i}", request_id=f"pg-req-{i}")

        # Test invalid limits (FastAPI validation error 422)
        bad_limit = self.client.get(f"/v1/conversations/{chat_id}/messages?limit=0", headers=headers)
        self.assertEqual(bad_limit.status_code, 422)
        over_limit = self.client.get(f"/v1/conversations/{chat_id}/messages?limit=501", headers=headers)
        self.assertEqual(over_limit.status_code, 422)

        # Test valid page of 2
        page1 = self.client.get(f"/v1/conversations/{chat_id}/messages?limit=2", headers=headers)
        self.assertEqual(page1.status_code, 200)
        p1_data = page1.json()
        self.assertEqual(len(p1_data), 2)

        # Test before_id cursor
        first_id = p1_data[0]["id"]
        before_res = self.client.get(f"/v1/conversations/{chat_id}/messages?limit=10&before_id={first_id}", headers=headers)
        self.assertEqual(before_res.status_code, 200)
        self.assertEqual(len(before_res.json()), 0)


class TestC12ModelAdapterArchitecture(unittest.TestCase):
    def test_01_error_hierarchy(self):
        """Verify provider error classes inherit from ModelAdapterError."""
        self.assertTrue(issubclass(ProviderTimeoutError, ModelAdapterError))
        self.assertTrue(issubclass(ProviderUnavailableError, ModelAdapterError))
        self.assertTrue(issubclass(ProviderRateLimitError, ModelAdapterError))
        self.assertTrue(issubclass(ProviderInvalidResponseError, ModelAdapterError))

    def test_02_local_openai_adapter_disabled_by_default(self):
        """Verify LocalOpenAIModelAdapter is disabled by default and rejects complete calls."""
        adapter = LocalOpenAIModelAdapter()
        self.assertFalse(adapter.is_enabled())
        self.assertTrue(adapter.capabilities().supports_tools)
        with self.assertRaises(CodingDenied) as ctx:
            asyncio.run(adapter.complete([ModelMessage(role="user", content="hello")]))
        self.assertIn("disabled by default", str(ctx.exception))

    def test_03_local_openai_adapter_rejects_external_hosts(self):
        """Verify LocalOpenAIModelAdapter strictly rejects non-loopback endpoints with CodingDenied."""
        with self.assertRaises(CodingDenied) as ctx:
            LocalOpenAIModelAdapter(endpoint_url="https://api.openai.com/v1/chat/completions", enabled=True)
        self.assertIn("not in the loopback allowlist", str(ctx.exception))

        with self.assertRaises(CodingDenied) as ctx:
            LocalOpenAIModelAdapter(endpoint_url="http://192.168.1.100:11434/v1/chat/completions", enabled=True)
        self.assertIn("not in the loopback allowlist", str(ctx.exception))

    def test_04_local_openai_adapter_accepts_loopback(self):
        """Verify LocalOpenAIModelAdapter accepts 127.0.0.1 and localhost."""
        a1 = LocalOpenAIModelAdapter(endpoint_url="http://127.0.0.1:11434/v1/chat/completions", enabled=True)
        self.assertTrue(a1.is_enabled())
        a2 = LocalOpenAIModelAdapter(endpoint_url="http://localhost:8080/v1/chat/completions", enabled=True)
        self.assertTrue(a2.is_enabled())

    def test_05_local_openai_adapter_parses_response_and_tools(self):
        """Verify LocalOpenAIModelAdapter correctly parses assistant messages and tool calls."""
        fake_response = {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": "Analyzing repository structure.",
                        "tool_calls": [
                            {
                                "id": "call_123",
                                "type": "function",
                                "function": {
                                    "name": "workspace_read_file",
                                    "arguments": '{"path": "src/index.ts"}',
                                },
                            }
                        ],
                    }
                }
            ],
            "usage": {"prompt_tokens": 50, "completion_tokens": 20, "total_tokens": 70},
        }

        adapter = LocalOpenAIModelAdapter(endpoint_url="http://127.0.0.1:1234/v1/chat/completions", enabled=True)
        with patch.object(adapter, "_sync_post", return_value=json.dumps(fake_response).encode("utf-8")):
            resp = asyncio.run(adapter.complete([ModelMessage(role="user", content="hello")]))

        self.assertEqual(resp.content, "Analyzing repository structure.")
        self.assertEqual(len(resp.tool_calls), 1)
        self.assertEqual(resp.tool_calls[0].name, "workspace_read_file")
        self.assertEqual(resp.tool_calls[0].arguments, {"path": "src/index.ts"})
        self.assertEqual(resp.usage.total_tokens, 70)


class TestC12DynamicMultiProjectReasoning(unittest.TestCase):
    def setUp(self):
        self.adapter = DeterministicModelAdapter()

    def test_01_dynamic_file_discovery_typescript(self):
        """Verify dynamic tool dispatch targets typescript file src/server.ts when mentioned."""
        messages = [ModelMessage(role="user", content="Please inspect src/server.ts and propose an improvement.")]
        turn = asyncio.run(self.adapter.complete(messages))

        self.assertEqual(len(turn.tool_calls), 1)
        self.assertEqual(turn.tool_calls[0].name, "workspace_read_file")
        self.assertEqual(turn.tool_calls[0].arguments["path"], "src/server.ts")

    def test_02_dynamic_file_discovery_python(self):
        """Verify dynamic tool dispatch targets python file src/engine.py when mentioned."""
        messages = [ModelMessage(role="user", content="Inspect src/engine.py symbols and verify structure.")]
        turn = asyncio.run(self.adapter.complete(messages))

        self.assertEqual(len(turn.tool_calls), 1)
        self.assertEqual(turn.tool_calls[0].name, "workspace_inspect_symbols")
        self.assertEqual(turn.tool_calls[0].arguments["path"], "src/engine.py")

    def test_03_multi_project_proposal_generation(self):
        """Verify candidate proposal generation for TypeScript (src/server.ts)."""
        messages = [
            ModelMessage(role="user", content="Propose improvement for src/server.ts"),
            ModelMessage(role="assistant", content="Reading file", tool_calls=[]),
            ModelMessage(role="tool", content="export function startServer() { console.log('starting'); }"),
        ]
        turn = asyncio.run(self.adapter.complete(messages))

        self.assertIn("suggested improvement", turn.content.lower())
        self.assertIsNotNone(turn.candidate_proposal)
        self.assertEqual(turn.candidate_proposal["path"], "src/server.ts")
        self.assertIn("export class AppServer", turn.candidate_proposal["proposed_content"])


if __name__ == "__main__":
    unittest.main()
