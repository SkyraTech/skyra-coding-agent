"""SKYRA-C-44 Unit Regression Suite: Model Provider Hardening, Split IDE State & Post-Recovery Authenticated Request.

Validates:
1. LocalOpenAIModelAdapter loopback isolation, authorization gates and error classification
2. Tool call parsing with strict JSON validation & malformed argument rejection
3. Post-recovery authenticated request persistence across simulated backend cold restart
4. CodingStore SQLite Schema v11 invariant (PRAGMA user_version = 11)
5. Zero user source modification invariant in synthetic delivery rehearsal
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from fastapi.testclient import TestClient
from skyra_coding_service.app import create_app
from skyra_coding_service.errors import Denied as CodingDenied
from skyra_coding_service.model_adapter import (
    LocalOpenAIModelAdapter,
    ModelMessage,
    ProviderInvalidResponseError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    ToolCall,
    ToolDefinition,
)
from skyra_coding_service.store.coding_store import CodingStore


class TestC44ProviderAndSplitIde(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="skyra_test_c44_")
        self.db_path = os.path.join(self.temp_dir, "coding_test_c44.db")
        self.workspace_dir = os.path.join(self.temp_dir, "workspace")
        os.makedirs(self.workspace_dir, exist_ok=True)

        # Seed workspace files matching deterministic model domain
        self.src_dir = os.path.join(self.workspace_dir, "services")
        self.test_dir = os.path.join(self.workspace_dir, "tests")
        os.makedirs(self.src_dir, exist_ok=True)
        os.makedirs(self.test_dir, exist_ok=True)

        self.src_file = os.path.join(self.src_dir, "payment_gateway.py")
        with open(self.src_file, "w", encoding="utf-8") as f:
            f.write(
                '"""Payment gateway module."""\n\n'
                'def process_payment(amount: float, currency: str) -> dict:\n'
                '    return {"amount": amount, "currency": currency, "status": "processed"}\n\n'
                'def validate_webhook(payload: dict) -> bool:\n'
                '    return bool(payload)\n'
            )

        self.test_file = os.path.join(self.test_dir, "test_payment_gateway.py")
        with open(self.test_file, "w", encoding="utf-8") as f:
            f.write(
                '"""Payment gateway unit tests."""\n'
                'from services.payment_gateway import process_payment\n\n'
                'def test_payment():\n'
                '    res = process_payment(100.0, "USD")\n'
                '    assert res["status"] == "processed"\n'
            )

        self.store = CodingStore(self.db_path)
        self.app = create_app(store=self.store)
        self.client = TestClient(self.app)

        # Controller credentials via dev-session
        self.controller = "c44_admin"
        res = self.client.post("/v1/auth/dev-session", json={"actor": self.controller, "role": "controller"})
        self.assertEqual(res.status_code, 200)
        self.token = res.json()["token"]
        self.headers = {"Authorization": f"Bearer {self.token}"}

    def tearDown(self):
        if hasattr(self, "store") and hasattr(self.store, "close"):
            self.store.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_01_schema_v11_invariant(self):
        """Verify CodingStore SQLite user_version is strictly 11."""
        cur = self.store.db.execute("PRAGMA user_version")
        row = cur.fetchone()
        self.assertIsNotNone(row)
        version = row[0] if isinstance(row, tuple) else row["user_version"]
        self.assertEqual(version, 11, "Schema version must strictly remain v11 under C-44")

    def test_02_model_adapter_loopback_isolation(self):
        """Verify LocalOpenAIModelAdapter strictly allows loopback hosts and rejects external networks."""
        for valid_url in [
            "http://127.0.0.1:11434/v1/chat/completions",
            "http://localhost:11434/v1/chat/completions",
            "http://[::1]:11434/v1/chat/completions",
        ]:
            adapter = LocalOpenAIModelAdapter(endpoint_url=valid_url)
            self.assertEqual(adapter._endpoint_url, valid_url)

        for invalid_url in [
            "http://192.168.1.15:11434/v1/chat/completions",
            "http://10.0.0.5:11434/v1/chat/completions",
            "https://api.openai.com/v1/chat/completions",
            "https://generativelanguage.googleapis.com/v1beta/openai",
        ]:
            with self.assertRaises(CodingDenied):
                LocalOpenAIModelAdapter(endpoint_url=invalid_url)

    def test_03_model_adapter_user_authorization_gate(self):
        """Verify model adapter complete() fails closed unless explicitly authorized by user."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url="http://127.0.0.1:11434/v1/chat/completions",
            model_id="test-model",
            enabled=False,
            user_authorized=False,
        )
        self.assertFalse(adapter.is_authorized_by_user())

        probe_res = asyncio.run(adapter.probe())
        self.assertEqual(probe_res["status"], "not_configured")

        with self.assertRaises(CodingDenied):
            asyncio.run(
                adapter.complete([ModelMessage(role="user", content="hello")])
            )

    def test_04_tool_call_parsing_and_malformed_argument_rejection(self):
        """Verify strict tool call parsing and rejection of malformed or non-object tool arguments."""
        adapter = LocalOpenAIModelAdapter(
            endpoint_url="http://127.0.0.1:11434/v1/chat/completions",
            model_id="test-model",
            enabled=True,
            user_authorized=True,
        )

        valid_response_payload = {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "call_inspect_01",
                                "type": "function",
                                "function": {
                                    "name": "read_file",
                                    "arguments": json.dumps({"path": "services/payment_gateway.py"}),
                                },
                            }
                        ],
                    },
                    "finish_reason": "tool_calls",
                }
            ],
            "usage": {"total_tokens": 42},
        }

        adapter._sync_post = lambda req: json.dumps(valid_response_payload).encode("utf-8")
        resp = asyncio.run(adapter.complete([ModelMessage(role="user", content="read file")]))
        self.assertEqual(resp.finish_reason, "tool_calls")
        self.assertEqual(len(resp.tool_calls), 1)
        self.assertEqual(resp.tool_calls[0].name, "read_file")
        self.assertEqual(resp.tool_calls[0].arguments, {"path": "services/payment_gateway.py"})

        malformed_syntax_payload = {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "tool_calls": [
                            {
                                "id": "call_bad_01",
                                "type": "function",
                                "function": {
                                    "name": "read_file",
                                    "arguments": "{path: unquoted_value",
                                },
                            }
                        ],
                    },
                    "finish_reason": "tool_calls",
                }
            ]
        }
        adapter._sync_post = lambda req: json.dumps(malformed_syntax_payload).encode("utf-8")
        with self.assertRaises(ProviderInvalidResponseError):
            asyncio.run(adapter.complete([ModelMessage(role="user", content="read file")]))

        non_object_payload = {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "tool_calls": [
                            {
                                "id": "call_bad_02",
                                "type": "function",
                                "function": {
                                    "name": "read_file",
                                    "arguments": json.dumps(["services/payment_gateway.py"]),
                                },
                            }
                        ],
                    },
                    "finish_reason": "tool_calls",
                }
            ]
        }
        adapter._sync_post = lambda req: json.dumps(non_object_payload).encode("utf-8")
        with self.assertRaises(ProviderInvalidResponseError):
            asyncio.run(adapter.complete([ModelMessage(role="user", content="read file")]))

    def test_05_post_recovery_authenticated_request_persistence(self):
        """End-to-End Post-Recovery Authenticated Request:
        1. Register workspace & initialize conversation
        2. Execute Turn 1 (inspect and create change set)
        3. Simulate backend restart: re-instantiate store and create_app
        4. Re-authenticate session
        5. Submit Turn 2 (new user prompt) post-recovery
        6. Verify HTTP 200 and persisted message records in SQLite
        """
        project_id = "proj_c44_post_rec"
        # Create Project
        res_p = self.client.post(
            "/v1/projects",
            json={"id": project_id, "name": "C44 Recovery Project"},
            headers=self.headers,
        )
        self.assertIn(res_p.status_code, (200, 201))

        # Register Workspace
        reg_res = self.client.post(
            f"/v1/projects/{project_id}/workspace",
            headers=self.headers,
            json={"directory": self.workspace_dir},
        )
        self.assertIn(reg_res.status_code, (200, 201))

        # Create conversation in store
        conv_id = self.store.create_conversation(self.controller, project_id)
        self.assertIsNotNone(conv_id)

        # Turn 1
        turn1_res = self.client.post(
            "/v1/agent/runs",
            headers=self.headers,
            json={
                "project_id": project_id,
                "conversation_id": conv_id,
                "message": "Prepare multi-file change set refactoring payment gateway and tests with fee calculation and webhook validation",
            },
        )
        self.assertEqual(turn1_res.status_code, 200)
        t1_data = turn1_res.json()
        self.assertEqual(t1_data["state"], "completed")
        self.assertIsNotNone(t1_data["change_set"])

        # Cold restart simulation
        self.store.close()
        recovered_store = CodingStore(self.db_path)
        recovered_app = create_app(store=recovered_store)
        recovered_client = TestClient(recovered_app)

        # Re-authenticate a new session token post-restart for the controller
        rec_auth_res = recovered_client.post(
            "/v1/auth/dev-session",
            json={"actor": self.controller, "role": "controller"},
        )
        self.assertEqual(rec_auth_res.status_code, 200)
        rec_token = rec_auth_res.json()["token"]
        rec_headers = {"Authorization": f"Bearer {rec_token}"}

        # Historical records check
        hist_msgs_res = recovered_client.get(
            f"/v1/conversations/{conv_id}/messages",
            headers=rec_headers,
        )
        self.assertEqual(hist_msgs_res.status_code, 200)
        initial_messages = hist_msgs_res.json()
        self.assertGreaterEqual(len(initial_messages), 2, "Turn 1 user and assistant messages must persist")

        # Submit Turn 2 post-recovery
        turn2_prompt = "Post-recovery check: please summarize the proposed changes for payment gateway"
        turn2_res = recovered_client.post(
            "/v1/agent/runs",
            headers=rec_headers,
            json={
                "project_id": project_id,
                "conversation_id": conv_id,
                "message": turn2_prompt,
            },
        )
        self.assertEqual(turn2_res.status_code, 200)
        t2_data = turn2_res.json()
        self.assertEqual(t2_data["state"], "completed")

        # Verify messages table has Turn 2 appended
        updated_msgs_res = recovered_client.get(
            f"/v1/conversations/{conv_id}/messages",
            headers=rec_headers,
        )
        self.assertEqual(updated_msgs_res.status_code, 200)
        updated_messages = updated_msgs_res.json()
        self.assertGreater(
            len(updated_messages),
            len(initial_messages),
            "Turn 2 user and assistant messages must be saved in messages table post-restart",
        )

        user_turn2_found = any(m["role"] == "user" and turn2_prompt in m["content"] for m in updated_messages)
        self.assertTrue(user_turn2_found, "Turn 2 user prompt must be persistently recorded in SQLite")

        # Verify zero user source modification invariant
        with open(self.src_file, "r", encoding="utf-8") as f:
            content = f.read()
            self.assertIn("def process_payment(amount: float, currency: str)", content)
            self.assertNotIn("fee_rate", content, "User source files must remain strictly unmodified (read-only invariant)")

        recovered_store.close()
        self.store = CodingStore(self.db_path)


if __name__ == "__main__":
    unittest.main()
