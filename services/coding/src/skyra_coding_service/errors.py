"""Domain exception contracts for Skyra Coding Agent.

These exception classes define Coding Agent's independent domain error contracts,
decoupling Coding Agent from foreign storage/store exceptions while preserving
standard Python exception hierarchy relationships (PermissionError, ValueError).
"""

from __future__ import annotations


class CodingError(Exception):
    """Base class for all Skyra Coding Agent domain errors."""


class Denied(CodingError, PermissionError):
    """Raised when an operation, workspace access, or actor role is denied."""


class Conflict(CodingError, ValueError):
    """Raised when a state conflict, concurrency collision, or invariant violation occurs."""


class ContextLimitExceeded(CodingError, ValueError):
    """Raised when developer request or context payload exceeds effective model capacity."""


__all__ = [
    "CodingError",
    "Denied",
    "Conflict",
    "ContextLimitExceeded",
]
