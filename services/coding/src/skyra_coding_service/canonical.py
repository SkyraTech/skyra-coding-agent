"""Canonical JSON serialization and cryptographic checksum primitives for Skyra Coding Agent.

Independent pure Python implementation preserving exact parity with Jarvis canonical encoding.
Contract:
- Compact JSON representation with keys sorted lexicographically
- No whitespace around separators: (',', ':')
- UTF-8 compatible encoding
- Strict IEEE 754 float validation: rejects NaN, Infinity, -Infinity (allow_nan=False)
- Deterministic SHA-256 cryptographic hex digest
"""
import hashlib
import json
from typing import Any


def canonical_encode(value: Any) -> str:
    """Serialize value to canonical compact JSON with sorted keys and no whitespace.

    Raises:
        TypeError: If an object within value is not JSON serializable.
        ValueError: If value contains NaN, Infinity, or -Infinity (allow_nan=False).
    """
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


encode = canonical_encode  # Backward-compatible alias matching jarvis_core.store.encode


def canonical_checksum(value: Any) -> str:
    """Compute deterministic SHA-256 hex digest of canonically encoded JSON value."""
    return hashlib.sha256(canonical_encode(value).encode('utf-8')).hexdigest()


checksum = canonical_checksum  # Backward-compatible alias matching jarvis_runtime.runtime.checksum
