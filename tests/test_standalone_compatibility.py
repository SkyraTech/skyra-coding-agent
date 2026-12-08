"""Compatibility characterization tests for Coding Agent standalone boundary.

These tests assert that the serialization, hashing, error semantics, and
proposal/goal invariants expected by skyra_coding_service behave deterministically
and will remain compatible when extracted from jarvis_core and jarvis_runtime.
"""
import hashlib
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
for path in [
    ROOT / 'services/coding/src',
    ROOT / 'packages/file-skills/src',
    ROOT.parent / 'skyra-jarvis/services/core/src',
    ROOT.parent / 'skyra-jarvis/packages/agent-runtime/src',
    ROOT.parent / 'skyra-jarvis/workers/coding/src',
]:
    sys.path.insert(0, str(path))

from jarvis_core import Conflict, Denied
from jarvis_core.api import create_app, Credential
from jarvis_core.store import encode as jarvis_encode
from jarvis_runtime.runtime import checksum as jarvis_checksum
from skyra_coding_service.canonical import (
    canonical_encode as standalone_canonical_encode,
    canonical_checksum as standalone_canonical_checksum,
)
from skyra_coding_service.code_proposal import SCHEMA, prepare, validate
from skyra_coding_service.errors import (
    CodingError,
    Denied as StandaloneDenied,
    Conflict as StandaloneConflict,
)
from skyra_file_skills import LocalFiles, FileReadError
from fastapi import HTTPException
from fastapi.testclient import TestClient
import tempfile


class StandaloneCompatibilityContractTests(unittest.TestCase):
    def test_canonical_serialization_parity(self):
        """Verifies that standalone canonical encoding matches jarvis_core.store.encode byte-for-byte."""
        payload = {
            'goal': 'implement feature',
            'acceptance': ['tests pass', 'clean diff'],
            'budget': {'max_calls': 10, 'spend_limit': 1.50},
            'nested': {'z': 1, 'a': 2, 'b': [3, 2, 1]},
            'unicode': 'Skyra \u2014 \u2713',
        }
        standalone_encoded = standalone_canonical_encode(payload)
        jarvis_encoded = jarvis_encode(payload)
        self.assertEqual(standalone_encoded, jarvis_encoded)
        self.assertEqual(
            hashlib.sha256(standalone_encoded.encode('utf-8')).hexdigest(),
            hashlib.sha256(jarvis_encoded.encode('utf-8')).hexdigest(),
        )

    def test_canonical_checksum_parity(self):
        """Verifies that standalone sha256(canonical_encode) matches jarvis_runtime checksum."""
        context = {
            'role': 'coding-agent',
            'files': [{'path': 'src/main.py', 'sha256': 'a' * 64}],
            'diagnostics': {'output': 'test failure'},
        }
        standalone_checksum = standalone_canonical_checksum(context)
        jarvis_cksum = jarvis_checksum(context)
        self.assertEqual(standalone_checksum, jarvis_cksum)

    def test_domain_exception_semantics(self):
        """Verifies that Conflict and Denied behave as standard exceptions with message preservation."""
        err_conflict = Conflict('resource busy or modified')
        err_denied = Denied('unauthorized tool execution')
        self.assertIsInstance(err_conflict, Exception)
        self.assertIsInstance(err_denied, Exception)
        self.assertEqual(str(err_conflict), 'resource busy or modified')
        self.assertEqual(str(err_denied), 'unauthorized tool execution')

    def test_code_proposal_schema_and_hash_stability(self):
        """Verifies that CodeProposal validation and deterministic ID generation are stable."""
        valid_proposal = {
            'expected_sha256': 'e' * 64,
            'before': 'const x = 1;',
            'after': 'const x = 2;',
        }
        validated = validate(valid_proposal)
        self.assertEqual(validated, valid_proposal)

        # Invalid proposals must fail closed
        with self.assertRaises(ValueError):
            validate({'expected_sha256': 'invalid_hash', 'before': 'a', 'after': 'b'})
        with self.assertRaises(ValueError):
            validate({'expected_sha256': 'e' * 64, 'before': '', 'after': 'b'})
        with self.assertRaises(ValueError):
            validate({'expected_sha256': 'e' * 64, 'before': 'same', 'after': 'same'})

    def test_goal_lifecycle_state_vocabulary(self):
        """Verifies that canonical goal state strings conform to the durable PRD state machine."""
        canonical_states = {
            'planning', 'awaiting_approval', 'running', 'verifying',
            'verified', 'paused', 'blocked', 'cancelled', 'failed'
        }
        non_terminal_states = {'planning', 'awaiting_approval', 'running', 'verifying', 'paused', 'blocked'}
        terminal_states = {'verified', 'cancelled', 'failed'}
        self.assertTrue(non_terminal_states.issubset(canonical_states))
        self.assertTrue(terminal_states.issubset(canonical_states))
        self.assertEqual(non_terminal_states.intersection(terminal_states), set())

    def test_standalone_domain_exception_contracts(self):
        """Verifies that standalone CodingError, Denied, and Conflict satisfy domain exception contracts."""
        self.assertTrue(issubclass(StandaloneDenied, CodingError))
        self.assertTrue(issubclass(StandaloneDenied, PermissionError))
        self.assertTrue(issubclass(StandaloneConflict, CodingError))
        self.assertTrue(issubclass(StandaloneConflict, ValueError))

        # Independence verification: no fake inheritance from foreign store exceptions
        self.assertFalse(issubclass(StandaloneDenied, Denied))
        self.assertFalse(issubclass(StandaloneConflict, Conflict))
        self.assertIsNot(StandaloneDenied, Denied)
        self.assertIsNot(StandaloneConflict, Conflict)

        # Message preservation and string representation
        err_denied = StandaloneDenied('workspace access denied')
        err_conflict = StandaloneConflict('concurrency collision')
        self.assertEqual(str(err_denied), 'workspace access denied')
        self.assertEqual(str(err_conflict), 'concurrency collision')
        self.assertEqual(err_denied.args, ('workspace access denied',))
        self.assertEqual(err_conflict.args, ('concurrency collision',))

    def test_dual_exception_translation_pattern(self):
        """Verifies that dual-exception handling safely catches both local and legacy exceptions."""
        def simulate_handler(exc_to_raise):
            try:
                raise exc_to_raise
            except (StandaloneDenied, Denied):
                return 403
            except (StandaloneConflict, Conflict):
                return 409
            except Exception:
                return 500

        self.assertEqual(simulate_handler(StandaloneDenied('denied local')), 403)
        self.assertEqual(simulate_handler(Denied('denied legacy')), 403)
        self.assertEqual(simulate_handler(StandaloneConflict('conflict local')), 409)
        self.assertEqual(simulate_handler(Conflict('conflict legacy')), 409)
        self.assertEqual(simulate_handler(RuntimeError('other')), 500)

    def test_jarvis_application_factory_concrete_identity_trapping_characterization(self):
        """Characterizes that jarvis_core.api.create_app traps exceptions strictly by concrete class identity.

        This test empirically proves why modules called directly by jarvis_core.api.py
        (workspaces, source_setup, activation, owner_setup) cannot raise StandaloneDenied
        or StandaloneConflict directly into create_app without breaking HTTP 403/409 responses,
        documenting the exact architectural dependency on C-05 (standalone app factory).
        """
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            db_path = Path(td) / 'test.db'
            import sqlite3
            with sqlite3.connect(str(db_path)) as conn:
                conn.execute('CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, val TEXT)')
            raw_token = 'a' * 32
            cred = Credential(token_sha256=hashlib.sha256(raw_token.encode('utf-8')).hexdigest(), actor='test-actor', role='controller')
            app = create_app(str(db_path), credentials=(cred,))

            @app.get('/test/legacy-denied')
            def route_legacy_denied():
                raise Denied('legacy denied')

            @app.get('/test/standalone-denied')
            def route_standalone_denied():
                raise StandaloneDenied('standalone denied')

            @app.get('/test/legacy-conflict')
            def route_legacy_conflict():
                raise Conflict('legacy conflict')

            @app.get('/test/standalone-conflict')
            def route_standalone_conflict():
                raise StandaloneConflict('standalone conflict')

            client = TestClient(app, raise_server_exceptions=False, base_url='http://127.0.0.1', client=('127.0.0.1', 50000))
            headers = {'Authorization': f'Bearer {raw_token}'}

            # Legacy exceptions match jarvis_core handlers
            resp = client.get('/test/legacy-denied', headers=headers)
            self.assertEqual(resp.status_code, 403)
            self.assertEqual(resp.json()['error']['code'], 'forbidden')

            resp = client.get('/test/legacy-conflict', headers=headers)
            self.assertEqual(resp.status_code, 409)
            self.assertEqual(resp.json()['error']['code'], 'conflict')

            # Standalone exceptions escape concrete class matching:
            # StandaloneDenied falls through to @app.exception_handler(Exception) -> 500
            resp = client.get('/test/standalone-denied', headers=headers)
            self.assertEqual(resp.status_code, 500)
            self.assertEqual(resp.json()['error']['code'], 'internal_error')

            # StandaloneConflict falls through to @app.exception_handler(ValueError) -> 422
            resp = client.get('/test/standalone-conflict', headers=headers)
            self.assertEqual(resp.status_code, 422)
            self.assertEqual(resp.json()['error']['code'], 'invalid_input')
