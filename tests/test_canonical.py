"""Unit tests for standalone canonical serialization and checksum in skyra_coding_service.

Verifies deterministic JSON encoding, cryptographic checksums, float NaN/Inf rejection,
key order invariance, unicode support, and exact parity with Jarvis canonical encoding.
"""
import math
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

from skyra_coding_service.canonical import (
    canonical_checksum,
    canonical_encode,
    checksum,
    encode,
)
from jarvis_core.store import encode as jarvis_encode
from jarvis_runtime.runtime import checksum as jarvis_checksum


class CanonicalSerializationTests(unittest.TestCase):
    def test_aliases(self):
        """Assert encode and checksum aliases point to canonical_encode and canonical_checksum."""
        self.assertIs(encode, canonical_encode)
        self.assertIs(checksum, canonical_checksum)

    def test_golden_vector_empty_object(self):
        val = {}
        expected_str = "{}"
        expected_hash = "44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a"
        self.assertEqual(canonical_encode(val), expected_str)
        self.assertEqual(canonical_checksum(val), expected_hash)
        self.assertEqual(jarvis_encode(val), expected_str)
        self.assertEqual(jarvis_checksum(val), expected_hash)

    def test_golden_vector_empty_array(self):
        val = []
        expected_str = "[]"
        expected_hash = "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945"
        self.assertEqual(canonical_encode(val), expected_str)
        self.assertEqual(canonical_checksum(val), expected_hash)
        self.assertEqual(jarvis_encode(val), expected_str)
        self.assertEqual(jarvis_checksum(val), expected_hash)

    def test_golden_vector_nested_map(self):
        val = {"b": 2, "a": {"d": 4, "c": 3}}
        expected_str = '{"a":{"c":3,"d":4},"b":2}'
        expected_hash = "c461c47a913352f1a21e3f2ea49e1fd34754c0dc12cb7366e4636d5e186c6c6e"
        self.assertEqual(canonical_encode(val), expected_str)
        self.assertEqual(canonical_checksum(val), expected_hash)
        self.assertEqual(jarvis_encode(val), expected_str)
        self.assertEqual(jarvis_checksum(val), expected_hash)

    def test_golden_vector_key_order_invariance(self):
        v1 = {"z": 1, "y": 2, "x": 3}
        v2 = {"x": 3, "y": 2, "z": 1}
        expected_str = '{"x":3,"y":2,"z":1}'
        expected_hash = "a21a1a362bf76d964503bba0c6cd93a72733fad1f3b4643b374dc7d01ae21f0f"
        self.assertEqual(canonical_encode(v1), expected_str)
        self.assertEqual(canonical_encode(v2), expected_str)
        self.assertEqual(canonical_checksum(v1), expected_hash)
        self.assertEqual(canonical_checksum(v2), expected_hash)
        self.assertEqual(canonical_encode(v1), jarvis_encode(v2))
        self.assertEqual(canonical_checksum(v1), jarvis_checksum(v2))

    def test_golden_vector_unicode_text(self):
        val = {"text": "Skyra \u2014 \u2713 \U0001f600"}
        expected_str = '{"text":"Skyra \\u2014 \\u2713 \\ud83d\\ude00"}'
        expected_hash = "26b6798f7a191b81ceb87c35cc0192fa6fd709df1885c980eac2e95f66f3aa68"
        self.assertEqual(canonical_encode(val), expected_str)
        self.assertEqual(canonical_checksum(val), expected_hash)
        self.assertEqual(jarvis_encode(val), expected_str)
        self.assertEqual(jarvis_checksum(val), expected_hash)

    def test_golden_vector_escaped_chars(self):
        val = {
            "quote": 'a"b',
            "backslash": "a\\b",
            "slash": "a/b",
            "newline": "line1\nline2",
            "tab": "col1\tcol2",
        }
        expected_str = '{"backslash":"a\\\\b","newline":"line1\\nline2","quote":"a\\"b","slash":"a/b","tab":"col1\\tcol2"}'
        expected_hash = "96a933dc80476d2225b3897a3d830c3d4f8c192a46bf2b9a26ff666fafe128d6"
        self.assertEqual(canonical_encode(val), expected_str)
        self.assertEqual(canonical_checksum(val), expected_hash)
        self.assertEqual(jarvis_encode(val), expected_str)
        self.assertEqual(jarvis_checksum(val), expected_hash)

    def test_golden_vector_primitives(self):
        val = {"bool_true": True, "bool_false": False, "null": None, "int": 42}
        expected_str = '{"bool_false":false,"bool_true":true,"int":42,"null":null}'
        expected_hash = "896cb5903b990cf5d4233b285ab435f004f585a25e9d62b1ee08a11aa7df1135"
        self.assertEqual(canonical_encode(val), expected_str)
        self.assertEqual(canonical_checksum(val), expected_hash)
        self.assertEqual(jarvis_encode(val), expected_str)
        self.assertEqual(jarvis_checksum(val), expected_hash)

    def test_golden_vector_finite_floats(self):
        val = {"zero": 0.0, "pi": 3.14159, "exp": 1e-5}
        expected_str = '{"exp":1e-05,"pi":3.14159,"zero":0.0}'
        expected_hash = "a2d934f6f8052d189c2516ba2a8e0949427933299edfc148f8dc2beb23e90b08"
        self.assertEqual(canonical_encode(val), expected_str)
        self.assertEqual(canonical_checksum(val), expected_hash)
        self.assertEqual(jarvis_encode(val), expected_str)
        self.assertEqual(jarvis_checksum(val), expected_hash)

    def test_golden_vector_code_proposal_sample(self):
        val = {
            "expected_sha256": "e" * 64,
            "before": "const x = 1;",
            "after": "const x = 2;",
        }
        expected_str = '{"after":"const x = 2;","before":"const x = 1;","expected_sha256":"' + ('e' * 64) + '"}'
        expected_hash = "ee8de62411c052b6b6be54689507903c5e711de2aafe02f93ce56628da22639e"
        self.assertEqual(canonical_encode(val), expected_str)
        self.assertEqual(canonical_checksum(val), expected_hash)
        self.assertEqual(jarvis_encode(val), expected_str)
        self.assertEqual(jarvis_checksum(val), expected_hash)

    def test_golden_vector_proposal_identity_sample(self):
        identity = {
            "turn_id": "0123456789abcdef0123456789abcdef",
            "path": "src/index.ts",
            "source_sha256": "a" * 64,
            "proposed_sha256": "b" * 64,
            "before": "export const count = 1;",
            "after": "export const count = 2;",
        }
        expected_hash = "30a0d196312c92991cf418e3b740d9cecafb1c354e3f2a767c739e4b841b299c"
        expected_proposal_id = "30a0d196312c92991cf418e3b740d9ce"
        self.assertEqual(canonical_checksum(identity), expected_hash)
        self.assertEqual(canonical_checksum(identity)[:32], expected_proposal_id)
        self.assertEqual(jarvis_checksum(identity)[:32], expected_proposal_id)

    def test_nan_and_infinity_rejected(self):
        """IEEE 754 non-finite float values must be rejected with ValueError (allow_nan=False)."""
        with self.assertRaises(ValueError):
            canonical_encode({"nan": float("nan")})
        with self.assertRaises(ValueError):
            canonical_encode({"inf": float("inf")})
        with self.assertRaises(ValueError):
            canonical_encode({"neg_inf": float("-inf")})
        with self.assertRaises(ValueError):
            canonical_checksum({"nan": float("nan")})

    def test_unsupported_type_raises_type_error(self):
        """Non-serializable Python objects must raise TypeError."""
        with self.assertRaises(TypeError):
            canonical_encode({"custom": object()})
        with self.assertRaises(TypeError):
            canonical_checksum({"custom": object()})


if __name__ == '__main__':
    unittest.main()
