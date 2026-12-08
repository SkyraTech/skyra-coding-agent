"""Isolated Coding Agent SQLite store foundation.

This module implements an independently importable, self-contained persistence
foundation for Skyra Coding Agent without runtime dependencies on jarvis_core.

Schema Version 2 (C-04C-A / C-04C-A-R):
- Projects, conversations, messages, events (from C-04B)
- Coding workspaces and workspace requests (from C-04C-A)
- Structural schema introspection and integrity validation
- Deterministic v1-to-v2 schema evolution with atomic rollback
- Strict unversioned and foreign database rejection
- Path normalization and directory traversal defense
- Request-level idempotency and conflict barriers

Architectural Security Boundary Notice:
Workspace path security involves three distinct contracts:
  A. Metadata normalization (storage key canonicalization): Owned by CodingStore.
  B. Filesystem identity (device/inode/file-index tracking): Owned by host admission.
  C. Authorized filesystem access (symlink/junction/boundary review): Owned by host admission.
CodingStore provides pure persistence and enforces Contract A. Contracts B and C
must be enforced by the caller (e.g. workspaces.py / host supervisor) before
submitting records to CodingStore. CodingStore persists the caller-provided identity
digest and validates that registered identity remains immutable.

Architectural Notice:
DEC-03 remains OPEN. This module is an isolated persistence evaluation
foundation under Work Orders C-04B, C-04C-A, and C-04C-A-R. It is NOT connected
to existing production consumers and does not alter production storage.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import sqlite3
import threading
import time
from typing import Any, Callable, Sequence
import unicodedata
import uuid

from ..canonical import canonical_checksum, canonical_encode
from ..errors import Conflict, Denied
from ..responses import validate_usage

SCHEMA_VERSION = 11

SCHEMA_V1 = [
    """CREATE TABLE IF NOT EXISTS projects (
        id TEXT PRIMARY KEY,
        owner TEXT NOT NULL,
        name TEXT NOT NULL,
        mode TEXT NOT NULL,
        version INTEGER NOT NULL,
        resources TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS conversations (
        id TEXT PRIMARY KEY,
        project TEXT NOT NULL REFERENCES projects(id)
    )""",
    """CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY,
        conversation TEXT NOT NULL REFERENCES conversations(id),
        role TEXT NOT NULL,
        content TEXT NOT NULL,
        request_id TEXT NOT NULL,
        UNIQUE(conversation, request_id)
    )""",
    """CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        project TEXT NOT NULL REFERENCES projects(id),
        kind TEXT NOT NULL,
        subject TEXT NOT NULL,
        at REAL NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS events_project_cursor ON events(project, id)",
    "CREATE INDEX IF NOT EXISTS messages_conversation_id ON messages(conversation, id)",
]

MIGRATION_V2 = [
    """CREATE TABLE IF NOT EXISTS coding_workspaces (
        project TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
        owner TEXT NOT NULL,
        directory TEXT NOT NULL UNIQUE,
        identity TEXT NOT NULL,
        created REAL NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS coding_workspace_requests (
        owner TEXT NOT NULL,
        request_id TEXT NOT NULL,
        digest TEXT NOT NULL,
        project TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        PRIMARY KEY(owner, request_id)
    )""",
    "CREATE INDEX IF NOT EXISTS coding_workspace_directory ON coding_workspaces(directory)",
    "CREATE INDEX IF NOT EXISTS idx_coding_workspaces_owner ON coding_workspaces(owner)",
]

MIGRATION_V3 = [
    """CREATE TABLE IF NOT EXISTS coding_chat_metadata (
        conversation TEXT PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE,
        title TEXT,
        pinned INTEGER NOT NULL DEFAULT 0 CHECK(pinned IN (0,1)),
        archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0,1)),
        revision INTEGER NOT NULL DEFAULT 0,
        updated REAL NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS coding_chat_requests (
        conversation TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
        request_id TEXT NOT NULL,
        digest TEXT NOT NULL,
        result TEXT NOT NULL,
        PRIMARY KEY(conversation, request_id)
    )""",
    "CREATE INDEX IF NOT EXISTS idx_chat_metadata_pinned ON coding_chat_metadata(pinned, archived)",
]

MIGRATION_V4 = [
    """CREATE TABLE IF NOT EXISTS model_turns (
        id TEXT PRIMARY KEY,
        conversation TEXT NOT NULL REFERENCES conversations(id),
        project TEXT NOT NULL REFERENCES projects(id),
        request_id TEXT NOT NULL,
        digest TEXT NOT NULL,
        provider TEXT NOT NULL,
        model TEXT NOT NULL,
        mode TEXT NOT NULL,
        state TEXT NOT NULL,
        context TEXT NOT NULL,
        response TEXT,
        usage TEXT,
        error TEXT,
        user_message INTEGER NOT NULL REFERENCES messages(id),
        assistant_message INTEGER REFERENCES messages(id),
        created REAL NOT NULL,
        UNIQUE(conversation, request_id)
    )""",
    "CREATE UNIQUE INDEX IF NOT EXISTS conversation_model_active ON model_turns(conversation) WHERE state IN ('planned', 'generating')",
]

MIGRATION_V5 = [
    """CREATE TABLE IF NOT EXISTS chat_attachments (
        attachment_id TEXT PRIMARY KEY,
        conversation_id TEXT NOT NULL REFERENCES conversations(id),
        original_name TEXT NOT NULL,
        size_bytes INTEGER NOT NULL CHECK(size_bytes BETWEEN 1 AND 1048576),
        sha256 TEXT NOT NULL CHECK(length(sha256) = 64),
        received_bytes INTEGER NOT NULL DEFAULT 0 CHECK(received_bytes >= 0 AND received_bytes <= size_bytes),
        state TEXT NOT NULL CHECK(state IN ('uploading', 'ready', 'failed', 'removed')),
        request_id TEXT NOT NULL,
        created_at REAL NOT NULL,
        UNIQUE(conversation_id, request_id)
    )""",
    "CREATE INDEX IF NOT EXISTS chat_attachment_conversation ON chat_attachments(conversation_id, created_at)",
]

MIGRATION_V6 = [
    """CREATE TABLE IF NOT EXISTS coding_runs (
        id TEXT PRIMARY KEY,
        project TEXT NOT NULL REFERENCES projects(id),
        resource TEXT NOT NULL,
        plan TEXT NOT NULL,
        owner TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('planned', 'waiting_approval', 'running', 'blocked', 'cancellation_requested', 'ready_for_review', 'failed', 'cancelled')),
        position INTEGER NOT NULL DEFAULT 0 CHECK(position >= 0),
        task TEXT,
        results TEXT NOT NULL DEFAULT '[]',
        request_id TEXT
    )""",
    "CREATE UNIQUE INDEX IF NOT EXISTS coding_resource_active ON coding_runs(project, resource) WHERE state NOT IN ('failed', 'ready_for_review', 'cancelled')",
    "CREATE UNIQUE INDEX IF NOT EXISTS coding_run_request ON coding_runs(project, request_id)",
    "CREATE INDEX IF NOT EXISTS idx_coding_runs_project ON coding_runs(project)",
]

MIGRATION_V7 = [
    """CREATE TABLE IF NOT EXISTS coding_proposals (
        id TEXT PRIMARY KEY,
        project TEXT NOT NULL REFERENCES projects(id),
        conversation TEXT NOT NULL REFERENCES conversations(id),
        turn_id TEXT NOT NULL REFERENCES model_turns(id),
        path TEXT NOT NULL,
        source_sha256 TEXT NOT NULL CHECK(length(source_sha256) = 64),
        proposed_sha256 TEXT NOT NULL CHECK(length(proposed_sha256) = 64),
        before TEXT NOT NULL,
        after TEXT NOT NULL,
        line_ending TEXT NOT NULL CHECK(line_ending IN ('LF', 'CRLF')),
        start_line INTEGER NOT NULL CHECK(start_line >= 1),
        state TEXT NOT NULL CHECK(state IN ('proposed', 'withdrawn', 'superseded')),
        request_id TEXT,
        created REAL NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_coding_proposals_project ON coding_proposals(project)",
    "CREATE INDEX IF NOT EXISTS idx_coding_proposals_conversation ON coding_proposals(conversation)",
    "CREATE INDEX IF NOT EXISTS idx_coding_proposals_turn ON coding_proposals(turn_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_coding_proposals_request ON coding_proposals(conversation, request_id) WHERE request_id IS NOT NULL",
]

MIGRATION_V8 = [
    """CREATE TABLE IF NOT EXISTS coding_proposal_reviews (
        id TEXT PRIMARY KEY,
        project TEXT NOT NULL REFERENCES projects(id),
        conversation TEXT NOT NULL REFERENCES conversations(id),
        proposal_id TEXT NOT NULL REFERENCES coding_proposals(id),
        turn_id TEXT NOT NULL REFERENCES model_turns(id),
        reviewer TEXT NOT NULL,
        role TEXT NOT NULL CHECK(role IN ('controller', 'goal_verification_policy')),
        request_id TEXT NOT NULL,
        review_sha256 TEXT NOT NULL CHECK(length(review_sha256) = 64),
        plan TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('pending', 'approved', 'rejected', 'withdrawn', 'completed', 'failed')),
        created REAL NOT NULL,
        UNIQUE(conversation, request_id)
    )""",
    "CREATE INDEX IF NOT EXISTS idx_coding_proposal_reviews_project ON coding_proposal_reviews(project)",
    "CREATE INDEX IF NOT EXISTS idx_coding_proposal_reviews_conversation ON coding_proposal_reviews(conversation)",
    "CREATE INDEX IF NOT EXISTS idx_coding_proposal_reviews_proposal ON coding_proposal_reviews(proposal_id)",
]

MIGRATION_V9 = [
    """CREATE TABLE IF NOT EXISTS coding_tasks (
        id TEXT PRIMARY KEY,
        project TEXT NOT NULL REFERENCES projects(id),
        conversation TEXT REFERENCES conversations(id),
        action TEXT NOT NULL CHECK(action IN ('read', 'write', 'execute')),
        resource TEXT NOT NULL,
        payload TEXT NOT NULL,
        digest TEXT NOT NULL CHECK(length(digest) = 64),
        state TEXT NOT NULL CHECK(state IN ('queued', 'waiting_approval', 'running', 'succeeded', 'failed', 'cancelled', 'interrupted', 'cancellation_requested', 'cancellation_unconfirmed')),
        lease_token TEXT,
        lease_until REAL,
        policy_version INTEGER NOT NULL DEFAULT 1,
        evidence TEXT,
        created REAL NOT NULL,
        updated REAL NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS coding_task_requests (
        project TEXT NOT NULL REFERENCES projects(id),
        request_id TEXT NOT NULL,
        digest TEXT NOT NULL CHECK(length(digest) = 64),
        task TEXT NOT NULL REFERENCES coding_tasks(id),
        PRIMARY KEY(project, request_id)
    )""",
    """CREATE TABLE IF NOT EXISTS coding_execution_attempts (
        task TEXT NOT NULL REFERENCES coding_tasks(id),
        token TEXT NOT NULL,
        started_at REAL NOT NULL,
        PRIMARY KEY(task, token)
    )""",
    "CREATE INDEX IF NOT EXISTS idx_coding_tasks_project ON coding_tasks(project)",
    "CREATE INDEX IF NOT EXISTS idx_coding_tasks_recovery ON coding_tasks(project, state, lease_until)",
    "CREATE INDEX IF NOT EXISTS idx_coding_tasks_conversation ON coding_tasks(conversation)",
    "CREATE INDEX IF NOT EXISTS idx_coding_task_requests_task ON coding_task_requests(task)",
]

MIGRATION_V10 = [
    """CREATE TABLE IF NOT EXISTS coding_approvals (
        id TEXT PRIMARY KEY,
        task TEXT NOT NULL REFERENCES coding_tasks(id) ON DELETE CASCADE,
        project TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        version INTEGER NOT NULL DEFAULT 1,
        digest TEXT NOT NULL CHECK(length(digest) = 64),
        expires REAL NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('pending', 'approved', 'rejected', 'consumed', 'expired')),
        decided_by TEXT,
        created REAL NOT NULL,
        updated REAL NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_coding_approvals_task ON coding_approvals(task, version)",
    "CREATE INDEX IF NOT EXISTS idx_coding_approvals_lookup ON coding_approvals(task, version, digest, state, expires)",
    "CREATE INDEX IF NOT EXISTS idx_coding_approvals_project ON coding_approvals(project)",
]

MIGRATION_V11 = [
    """CREATE TABLE IF NOT EXISTS coding_deliveries (
        id TEXT PRIMARY KEY,
        project TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        workspace TEXT NOT NULL,
        conversation TEXT REFERENCES conversations(id) ON DELETE CASCADE,
        proposal TEXT NOT NULL REFERENCES coding_proposals(id) ON DELETE CASCADE,
        review TEXT NOT NULL REFERENCES coding_proposal_reviews(id) ON DELETE CASCADE,
        task TEXT NOT NULL REFERENCES coding_tasks(id) ON DELETE CASCADE,
        approval TEXT NOT NULL REFERENCES coding_approvals(id) ON DELETE CASCADE,
        request_id TEXT NOT NULL,
        delivery_sha256 TEXT NOT NULL CHECK(length(delivery_sha256) = 64),
        source_baseline TEXT NOT NULL,
        target_hashes TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('prepared', 'applying', 'delivered', 'blocked_or_partial', 'failed', 'cancelled')),
        written TEXT NOT NULL DEFAULT '[]',
        journal_path TEXT,
        recovery_record TEXT,
        failure TEXT,
        created REAL NOT NULL,
        updated REAL NOT NULL,
        UNIQUE(project, request_id)
    )""",
    "CREATE INDEX IF NOT EXISTS idx_coding_deliveries_task ON coding_deliveries(task)",
    "CREATE INDEX IF NOT EXISTS idx_coding_deliveries_proposal ON coding_deliveries(proposal)",
    "CREATE INDEX IF NOT EXISTS idx_coding_deliveries_project ON coding_deliveries(project)",
    """CREATE TABLE IF NOT EXISTS coding_delivery_files (
        delivery TEXT NOT NULL REFERENCES coding_deliveries(id) ON DELETE CASCADE,
        path TEXT NOT NULL,
        before_sha256 TEXT NOT NULL,
        proposed_sha256 TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('pending', 'backed_up', 'written', 'failed')),
        written_at REAL,
        PRIMARY KEY(delivery, path)
    )""",
    "CREATE INDEX IF NOT EXISTS idx_coding_delivery_files_delivery ON coding_delivery_files(delivery)",
]

VALID_DELIVERY_STATES = frozenset({
    "prepared",
    "applying",
    "delivered",
    "blocked_or_partial",
    "failed",
    "cancelled",
})

ACTIVE_DELIVERY_STATES = frozenset({
    "prepared",
    "applying",
})

TERMINAL_DELIVERY_STATES = frozenset({
    "delivered",
    "blocked_or_partial",
    "failed",
    "cancelled",
})

VALID_DELIVERY_FILE_STATES = frozenset({
    "pending",
    "backed_up",
    "written",
    "failed",
})

VALID_APPROVAL_STATES = frozenset({
    "pending",
    "approved",
    "rejected",
    "consumed",
    "expired",
})

ACTIVE_APPROVAL_STATES = frozenset({
    "pending",
    "approved",
})

TERMINAL_APPROVAL_STATES = frozenset({
    "rejected",
    "consumed",
    "expired",
})

VALID_TASK_STATES = frozenset({
    "queued",
    "waiting_approval",
    "running",
    "succeeded",
    "failed",
    "cancelled",
    "interrupted",
    "cancellation_requested",
    "cancellation_unconfirmed",
})

TERMINAL_TASK_STATES = frozenset({
    "succeeded",
    "failed",
    "cancelled",
})

ACTIVE_TASK_STATES = frozenset({
    "queued",
    "waiting_approval",
    "running",
    "cancellation_requested",
})

VALID_TASK_ACTIONS = frozenset({
    "read",
    "write",
    "execute",
})

VALID_REVIEW_STATES = frozenset({
    "pending",
    "approved",
    "rejected",
    "withdrawn",
    "completed",
    "failed",
})

VALID_INITIAL_REVIEW_STATES = frozenset({
    "pending",
    "approved",
    "rejected",
})

VALID_REVIEWER_ROLES = frozenset({
    "controller",
    "goal_verification_policy",
})

VALID_PROPOSAL_STATES = frozenset({
    "proposed",
    "withdrawn",
    "superseded",
})

VALID_LINE_ENDINGS = frozenset({
    "LF",
    "CRLF",
})

VALID_GOAL_RUN_STATES = frozenset({
    "planned",
    "waiting_approval",
    "running",
    "blocked",
    "cancellation_requested",
    "ready_for_review",
    "failed",
    "cancelled",
})

TERMINAL_GOAL_RUN_STATES = frozenset({
    "ready_for_review",
    "failed",
    "cancelled",
})

ACTIVE_GOAL_RUN_STATES = frozenset({
    "planned",
    "waiting_approval",
    "running",
    "blocked",
    "cancellation_requested",
})

ID_PATTERN = re.compile(r"^[a-f0-9]{32}$")
HASH_PATTERN = re.compile(r"^[a-f0-9]{64}$")
ATTACHMENT_MAX_BYTES = 1048576
ATTACHMENT_CONVERSATION_QUOTA = 64 * 1048576
VALID_ATTACHMENT_STATES = frozenset({"uploading", "ready", "failed", "removed"})
RESERVED_NAMES = frozenset({"CON", "PRN", "AUX", "NUL", *("COM" + str(i) for i in range(1, 10)), *("LPT" + str(i) for i in range(1, 10))})


def identifier() -> str:
    """Generate a stable 32-character hexadecimal UUID identifier."""
    return uuid.uuid4().hex


def normalize_directory(directory: str) -> str:
    """Normalize and validate directory path for cross-platform metadata storage (Contract A).

    Resolves absolute path and canonicalizes casing to prevent bypasses via
    case variations or relative path traversal. Rejects empty paths,
    non-absolute paths, drive-relative paths, path traversal sequences,
    and network UNC/device paths.

    Notice: This method implements Contract A (metadata normalization). It does
    NOT inspect physical filesystem devices, junctions, or symlinks (Contracts B & C).
    """
    if not directory or not isinstance(directory, str):
        raise Conflict("Directory path cannot be empty")

    cleaned = directory.strip()
    if not cleaned or len(cleaned) > 4096:
        raise Conflict("Directory path cannot be empty")

    # Reject Windows UNC paths, extended-length paths, device namespaces, or remote network shares
    if cleaned.startswith(("\\\\", "//")):
        raise Conflict("Network UNC and device paths are not supported for workspace directories")

    # On Windows, reject drive-relative paths like 'C:folder' (missing root slash)
    if len(cleaned) >= 2 and cleaned[1] == ":":
        if len(cleaned) == 2 or (len(cleaned) > 2 and cleaned[2] not in ("\\", "/")):
            raise Conflict("Drive-relative paths are not supported; absolute path required")

    p = Path(cleaned)
    if not p.is_absolute():
        raise Conflict("Absolute local project directory required")

    # Check for directory traversal components before resolution
    if ".." in p.parts:
        raise Conflict("Directory path cannot contain directory traversal components ('..')")

    abs_path = os.path.abspath(cleaned)
    # normcase ensures case-insensitive equivalence on Windows while preserving Linux semantics
    norm_path = os.path.normcase(abs_path)

    # Strip trailing path separators unless it is the drive root (e.g. 'c:\\')
    if len(norm_path) > 3 and norm_path.endswith(("\\", "/")):
        norm_path = norm_path.rstrip("\\/")

    return norm_path


class _LockedConnection:
    """Thread-safe serialized wrapper around sqlite3.Connection using an RLock."""

    def __init__(self, raw_conn: sqlite3.Connection, lock: threading.RLock) -> None:
        self._raw_conn = raw_conn
        self._lock = lock

    def execute(self, *args, **kwargs):
        with self._lock:
            return self._raw_conn.execute(*args, **kwargs)

    def executemany(self, *args, **kwargs):
        with self._lock:
            return self._raw_conn.executemany(*args, **kwargs)

    def executescript(self, *args, **kwargs):
        with self._lock:
            return self._raw_conn.executescript(*args, **kwargs)

    def cursor(self, *args, **kwargs):
        with self._lock:
            return self._raw_conn.cursor(*args, **kwargs)

    def commit(self):
        with self._lock:
            return self._raw_conn.commit()

    def rollback(self):
        with self._lock:
            return self._raw_conn.rollback()

    def close(self):
        with self._lock:
            return self._raw_conn.close()

    @property
    def in_transaction(self) -> bool:
        with self._lock:
            return self._raw_conn.in_transaction

    @property
    def row_factory(self):
        return self._raw_conn.row_factory

    @row_factory.setter
    def row_factory(self, val):
        self._raw_conn.row_factory = val

    def __getattr__(self, name: str):
        return getattr(self._raw_conn, name)


class CodingStore:
    """Isolated, product-owned SQLite store for Skyra Coding Agent.

    Threading model:
    A CodingStore instance serializes all database connection operations through an
    internal threading.RLock wrapper (_LockedConnection), enabling completely thread-safe
    execution across concurrent worker threads dispatched by FastAPI / anyio.
    """

    def __init__(
        self,
        path: str | Path,
        clock: Callable[[], float] = time.time,
        timeout: float = 30.0,
        check_same_thread: bool = False,
    ) -> None:
        if not path or not str(path).strip():
            raise ValueError("Non-empty database path required")

        self.path = Path(path)
        self.clock = clock
        self._closed = False
        self._lock = threading.RLock()
        self._project_collaborators: dict[str, set[str]] = {}

        # Ensure parent directory exists
        self.path.parent.mkdir(parents=True, exist_ok=True)

        # Open SQLite connection with autocommit isolation (isolation_level=None)
        # to allow explicit BEGIN IMMEDIATE / COMMIT transaction management.
        raw_conn = sqlite3.connect(
            str(self.path),
            isolation_level=None,
            timeout=timeout,
            check_same_thread=check_same_thread,
        )
        self.db = _LockedConnection(raw_conn, self._lock)
        self.db.row_factory = sqlite3.Row

        try:
            # Configure durability and referential integrity
            self.db.execute(f"PRAGMA busy_timeout = {int(timeout * 1000)}")
            self.db.execute("PRAGMA foreign_keys=ON")
            mode = self.db.execute("PRAGMA journal_mode").fetchone()[0]
            if mode.lower() != "wal":
                try:
                    self.db.execute("PRAGMA journal_mode=WAL")
                except sqlite3.OperationalError:
                    pass
            self.db.execute("PRAGMA synchronous=FULL")

            # Initialize or validate versioned schema
            self._initialize_schema()
        except Exception:
            self.db.close()
            self._closed = True
            raise

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("Database is closed")

    def _initialize_schema(self) -> None:
        version_row = self.db.execute("PRAGMA user_version").fetchone()
        current_version = version_row[0] if version_row else 0

        if current_version < 0 or current_version > SCHEMA_VERSION:
            raise Conflict(
                f"Unsupported database version: {current_version}; migration required"
            )

        if current_version == 0:
            # Check if this is genuinely empty or has foreign/unversioned objects
            cur = self.db.execute(
                "SELECT count(*) FROM sqlite_master WHERE name NOT LIKE 'sqlite_%';"
            )
            existing_objects = cur.fetchone()[0]
            if existing_objects > 0:
                raise Conflict(
                    "Unrecognized unversioned database; refusing to initialize schema over existing objects"
                )

            with self.transaction():
                for statement in SCHEMA_V1:
                    self.db.execute(statement)
                for statement in MIGRATION_V2:
                    self.db.execute(statement)
                for statement in MIGRATION_V3:
                    self.db.execute(statement)
                for statement in MIGRATION_V4:
                    self.db.execute(statement)
                for statement in MIGRATION_V5:
                    self.db.execute(statement)
                for statement in MIGRATION_V6:
                    self.db.execute(statement)
                for statement in MIGRATION_V7:
                    self.db.execute(statement)
                for statement in MIGRATION_V8:
                    self.db.execute(statement)
                for statement in MIGRATION_V9:
                    self.db.execute(statement)
                for statement in MIGRATION_V10:
                    self.db.execute(statement)
                for statement in MIGRATION_V11:
                    self.db.execute(statement)

                # Validate structural invariants before setting user_version
                self._validate_schema_v11()
                self.db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")

        elif current_version == 1:
            # Migrate v1 database through v11
            self._migrate_v1_to_v2()
            self._migrate_v2_to_v3()
            self._migrate_v3_to_v4()
            self._migrate_v4_to_v5()
            self._migrate_v5_to_v6()
            self._migrate_v6_to_v7()
            self._migrate_v7_to_v8()
            self._migrate_v8_to_v9()
            self._migrate_v9_to_v10()
            self._migrate_v10_to_v11()

        elif current_version == 2:
            # Migrate v2 database through v11
            self._migrate_v2_to_v3()
            self._migrate_v3_to_v4()
            self._migrate_v4_to_v5()
            self._migrate_v5_to_v6()
            self._migrate_v6_to_v7()
            self._migrate_v7_to_v8()
            self._migrate_v8_to_v9()
            self._migrate_v9_to_v10()
            self._migrate_v10_to_v11()

        elif current_version == 3:
            # Migrate v3 database through v11
            self._migrate_v3_to_v4()
            self._migrate_v4_to_v5()
            self._migrate_v5_to_v6()
            self._migrate_v6_to_v7()
            self._migrate_v7_to_v8()
            self._migrate_v8_to_v9()
            self._migrate_v9_to_v10()
            self._migrate_v10_to_v11()

        elif current_version == 4:
            # Migrate v4 database through v11
            self._migrate_v4_to_v5()
            self._migrate_v5_to_v6()
            self._migrate_v6_to_v7()
            self._migrate_v7_to_v8()
            self._migrate_v8_to_v9()
            self._migrate_v9_to_v10()
            self._migrate_v10_to_v11()

        elif current_version == 5:
            # Migrate v5 database through v11
            self._migrate_v5_to_v6()
            self._migrate_v6_to_v7()
            self._migrate_v7_to_v8()
            self._migrate_v8_to_v9()
            self._migrate_v9_to_v10()
            self._migrate_v10_to_v11()

        elif current_version == 6:
            # Migrate v6 database through v11
            self._migrate_v6_to_v7()
            self._migrate_v7_to_v8()
            self._migrate_v8_to_v9()
            self._migrate_v9_to_v10()
            self._migrate_v10_to_v11()

        elif current_version == 7:
            # Migrate v7 database through v11
            self._migrate_v7_to_v8()
            self._migrate_v8_to_v9()
            self._migrate_v9_to_v10()
            self._migrate_v10_to_v11()

        elif current_version == 8:
            # Migrate v8 database to v11
            self._migrate_v8_to_v9()
            self._migrate_v9_to_v10()
            self._migrate_v10_to_v11()

        elif current_version == 9:
            # Migrate v9 database to v11
            self._migrate_v9_to_v10()
            self._migrate_v10_to_v11()

        elif current_version == 10:
            # Migrate v10 database to v11
            self._migrate_v10_to_v11()

        elif current_version == 11:
            # Existing database validation: deep structural introspection
            self._validate_schema_v11()

    def _validate_schema_v1(self) -> None:
        """Deep structural validation of Version 1 tables and foreign keys."""
        tables = {
            r[0]
            for r in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        required_v1 = {"projects", "conversations", "messages", "events"}
        if not required_v1.issubset(tables):
            missing = required_v1 - tables
            raise Conflict(f"Schema corruption: required tables missing from version 1 database: {missing}")

        # Check projects columns and primary key
        proj_cols = {
            r["name"]: (r["type"].upper(), r["pk"])
            for r in self.db.execute("PRAGMA table_info(projects)").fetchall()
        }
        for col, expected_type in [
            ("id", "TEXT"),
            ("owner", "TEXT"),
            ("name", "TEXT"),
            ("mode", "TEXT"),
            ("version", "INTEGER"),
            ("resources", "TEXT"),
        ]:
            if col not in proj_cols or proj_cols[col][0] != expected_type:
                raise Conflict(f"Schema corruption: column {col} in projects missing or invalid type")
        if proj_cols["id"][1] != 1:
            raise Conflict("Schema corruption: projects.id must be primary key")

        # Check conversations foreign key
        conv_fks = [
            (r["table"], r["from"], r["to"])
            for r in self.db.execute("PRAGMA foreign_key_list(conversations)").fetchall()
        ]
        if not any(fk[0] == "projects" and fk[1] == "project" and fk[2] == "id" for fk in conv_fks):
            raise Conflict("Schema corruption: conversations must reference projects(id)")

    def _validate_schema_v2(self) -> None:
        """Deep structural validation of Version 2 tables, columns, constraints, foreign keys, and indexes."""
        # 1. First validate v1 core tables
        self._validate_schema_v1()

        # 2. Validate workspace tables exist
        tables = {
            r[0]
            for r in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        required_v2 = {"coding_workspaces", "coding_workspace_requests"}
        if not required_v2.issubset(tables):
            missing = required_v2 - tables
            raise Conflict(f"Schema corruption: required tables missing from version 2 database: {missing}")

        # 3. Validate coding_workspaces structure
        ws_cols = {
            r["name"]: (r["type"].upper(), r["pk"])
            for r in self.db.execute("PRAGMA table_info(coding_workspaces)").fetchall()
        }
        for col, expected_type in [
            ("project", "TEXT"),
            ("owner", "TEXT"),
            ("directory", "TEXT"),
            ("identity", "TEXT"),
            ("created", "REAL"),
        ]:
            if col not in ws_cols or ws_cols[col][0] != expected_type:
                raise Conflict(f"Schema corruption: column {col} in coding_workspaces missing or invalid type")
        if ws_cols["project"][1] != 1:
            raise Conflict("Schema corruption: coding_workspaces.project must be primary key")

        # Validate coding_workspaces foreign key to projects
        ws_fks = [
            (r["table"], r["from"], r["to"])
            for r in self.db.execute("PRAGMA foreign_key_list(coding_workspaces)").fetchall()
        ]
        if not any(fk[0] == "projects" and fk[1] == "project" and fk[2] == "id" for fk in ws_fks):
            raise Conflict("Schema corruption: coding_workspaces must reference projects(id)")

        # Validate unique constraint on directory in coding_workspaces
        ws_indexes = [r["name"] for r in self.db.execute("PRAGMA index_list(coding_workspaces)").fetchall()]
        has_dir_unique = False
        for idx in ws_indexes:
            idx_cols = [
                r["name"]
                for r in self.db.execute(f"PRAGMA index_info({idx})").fetchall()
            ]
            idx_meta = self.db.execute(
                f"SELECT [unique] FROM pragma_index_list('coding_workspaces') WHERE name = '{idx}'"
            ).fetchone()
            if idx_cols == ["directory"] and idx_meta and idx_meta[0] == 1:
                has_dir_unique = True
                break
        if not has_dir_unique:
            raise Conflict("Schema corruption: coding_workspaces must enforce unique directory constraint")

        # 4. Validate coding_workspace_requests structure
        req_cols = {
            r["name"]: (r["type"].upper(), r["pk"])
            for r in self.db.execute("PRAGMA table_info(coding_workspace_requests)").fetchall()
        }
        for col, expected_type in [
            ("owner", "TEXT"),
            ("request_id", "TEXT"),
            ("digest", "TEXT"),
            ("project", "TEXT"),
        ]:
            if col not in req_cols or req_cols[col][0] != expected_type:
                raise Conflict(f"Schema corruption: column {col} in coding_workspace_requests missing or invalid type")

        # Check composite primary key (owner, request_id)
        if req_cols["owner"][1] == 0 or req_cols["request_id"][1] == 0:
            raise Conflict("Schema corruption: coding_workspace_requests must have composite primary key (owner, request_id)")

        # Validate coding_workspace_requests foreign key to projects
        req_fks = [
            (r["table"], r["from"], r["to"])
            for r in self.db.execute("PRAGMA foreign_key_list(coding_workspace_requests)").fetchall()
        ]
        if not any(fk[0] == "projects" and fk[1] == "project" and fk[2] == "id" for fk in req_fks):
            raise Conflict("Schema corruption: coding_workspace_requests must reference projects(id)")

        # 5. Validate required indexes exist
        all_indexes = {
            r[0]
            for r in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        for req_idx in [
            "events_project_cursor",
            "messages_conversation_id",
            "coding_workspace_directory",
            "idx_coding_workspaces_owner",
        ]:
            if req_idx not in all_indexes:
                raise Conflict(f"Schema corruption: required index '{req_idx}' missing")

    def _migrate_v1_to_v2(self) -> None:
        """Migrate a v1 database to v2 preserving all existing records within an atomic transaction."""
        with self.transaction():
            # 1. Structural validation of existing v1 schema
            self._validate_schema_v1()

            # 2. Apply v2 schema migrations
            for statement in MIGRATION_V2:
                self.db.execute(statement)

            # 3. Validate structural invariants of the migrated v2 schema
            self._validate_schema_v2()

            # 4. Advance user_version atomically as the final migration action
            self.db.execute("PRAGMA user_version = 2")

    def _validate_schema_v3(self) -> None:
        """Deep structural validation of Version 3 tables, columns, constraints, foreign keys, and indexes."""
        # 1. First validate v2 core tables
        self._validate_schema_v2()

        # 2. Validate chat metadata tables exist
        tables = {
            r[0]
            for r in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        required_v3 = {"coding_chat_metadata", "coding_chat_requests"}
        if not required_v3.issubset(tables):
            missing = required_v3 - tables
            raise Conflict(f"Schema corruption: required tables missing from version 3 database: {missing}")

        # 3. Validate coding_chat_metadata structure
        meta_cols = {
            r["name"]: (r["type"].upper(), r["pk"], r["notnull"], r["dflt_value"])
            for r in self.db.execute("PRAGMA table_info(coding_chat_metadata)").fetchall()
        }
        for col, expected_type, expected_pk, expected_nn, expected_dflt in [
            ("conversation", "TEXT", 1, 0, None),
            ("title", "TEXT", 0, 0, None),
            ("pinned", "INTEGER", 0, 1, "0"),
            ("archived", "INTEGER", 0, 1, "0"),
            ("revision", "INTEGER", 0, 1, "0"),
            ("updated", "REAL", 0, 1, None),
        ]:
            if col not in meta_cols or meta_cols[col][0] != expected_type:
                raise Conflict(f"Schema corruption: column {col} in coding_chat_metadata missing or invalid type")
            if meta_cols[col][1] != expected_pk:
                raise Conflict(f"Schema corruption: column {col} in coding_chat_metadata primary key mismatch")
            if expected_nn and meta_cols[col][2] != 1:
                raise Conflict(f"Schema corruption: column {col} in coding_chat_metadata must be NOT NULL")
            if expected_dflt is not None and str(meta_cols[col][3]) != expected_dflt:
                raise Conflict(f"Schema corruption: column {col} in coding_chat_metadata default value mismatch")

        # Validate check constraints on coding_chat_metadata
        meta_sql_row = self.db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='coding_chat_metadata'"
        ).fetchone()
        if meta_sql_row and meta_sql_row[0]:
            clean_sql = meta_sql_row[0].replace(" ", "").upper()
            if "CHECK(PINNEDIN(0,1))" not in clean_sql or "CHECK(ARCHIVEDIN(0,1))" not in clean_sql:
                raise Conflict("Schema corruption: coding_chat_metadata must enforce CHECK constraints on pinned and archived")
        else:
            raise Conflict("Schema corruption: missing table definition for coding_chat_metadata")

        # Validate coding_chat_metadata foreign key to conversations with ON DELETE CASCADE
        meta_fks = [
            (r["table"], r["from"], r["to"], (r["on_delete"] or "").upper())
            for r in self.db.execute("PRAGMA foreign_key_list(coding_chat_metadata)").fetchall()
        ]
        if not any(
            fk[0] == "conversations" and fk[1] == "conversation" and fk[2] == "id" and fk[3] == "CASCADE"
            for fk in meta_fks
        ):
            raise Conflict("Schema corruption: coding_chat_metadata must reference conversations(id) ON DELETE CASCADE")

        # 4. Validate coding_chat_requests structure
        req_cols = {
            r["name"]: (r["type"].upper(), r["pk"], r["notnull"])
            for r in self.db.execute("PRAGMA table_info(coding_chat_requests)").fetchall()
        }
        for col, expected_type, expected_nn in [
            ("conversation", "TEXT", 1),
            ("request_id", "TEXT", 1),
            ("digest", "TEXT", 1),
            ("result", "TEXT", 1),
        ]:
            if col not in req_cols or req_cols[col][0] != expected_type:
                raise Conflict(f"Schema corruption: column {col} in coding_chat_requests missing or invalid type")
            if expected_nn and req_cols[col][2] != 1:
                raise Conflict(f"Schema corruption: column {col} in coding_chat_requests must be NOT NULL")

        # Check composite primary key (conversation, request_id)
        if req_cols["conversation"][1] != 1 or req_cols["request_id"][1] != 2:
            raise Conflict("Schema corruption: coding_chat_requests must have composite primary key (conversation, request_id)")

        # Validate coding_chat_requests foreign key to conversations with ON DELETE CASCADE
        req_fks = [
            (r["table"], r["from"], r["to"], (r["on_delete"] or "").upper())
            for r in self.db.execute("PRAGMA foreign_key_list(coding_chat_requests)").fetchall()
        ]
        if not any(
            fk[0] == "conversations" and fk[1] == "conversation" and fk[2] == "id" and fk[3] == "CASCADE"
            for fk in req_fks
        ):
            raise Conflict("Schema corruption: coding_chat_requests must reference conversations(id) ON DELETE CASCADE")

        # 5. Validate required indexes exist and index correct columns
        all_indexes = {
            r[0]
            for r in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        if "idx_chat_metadata_pinned" not in all_indexes:
            raise Conflict("Schema corruption: required index 'idx_chat_metadata_pinned' missing")
        idx_cols = [
            r["name"]
            for r in self.db.execute("PRAGMA index_info(idx_chat_metadata_pinned)").fetchall()
        ]
        if idx_cols != ["pinned", "archived"]:
            raise Conflict("Schema corruption: 'idx_chat_metadata_pinned' must index (pinned, archived)")

    def _migrate_v2_to_v3(self) -> None:
        """Migrate a v2 database to v3 preserving all existing records within an atomic transaction."""
        with self.transaction():
            # 1. Structural validation of existing v2 schema
            self._validate_schema_v2()

            # 2. Apply v3 schema migrations
            for statement in MIGRATION_V3:
                self.db.execute(statement)

            # 3. Validate structural invariants of the migrated v3 schema
            self._validate_schema_v3()

            # 4. Advance user_version atomically as the final migration action
            self.db.execute("PRAGMA user_version = 3")

    def _validate_schema_v4(self) -> None:
        """Deep structural validation of Version 4 tables, columns, constraints, foreign keys, and indexes."""
        # 1. First validate v3 core tables
        self._validate_schema_v3()

        # 2. Validate model_turns table exists
        tables = {
            r[0]
            for r in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        if "model_turns" not in tables:
            raise Conflict("Schema corruption: required table 'model_turns' missing from version 4 database")

        # 3. Validate model_turns structure (16 columns)
        mt_cols = {
            r["name"]: (r["type"].upper(), r["pk"], r["notnull"])
            for r in self.db.execute("PRAGMA table_info(model_turns)").fetchall()
        }
        expected_cols = [
            ("id", "TEXT", 1, 0),
            ("conversation", "TEXT", 0, 1),
            ("project", "TEXT", 0, 1),
            ("request_id", "TEXT", 0, 1),
            ("digest", "TEXT", 0, 1),
            ("provider", "TEXT", 0, 1),
            ("model", "TEXT", 0, 1),
            ("mode", "TEXT", 0, 1),
            ("state", "TEXT", 0, 1),
            ("context", "TEXT", 0, 1),
            ("response", "TEXT", 0, 0),
            ("usage", "TEXT", 0, 0),
            ("error", "TEXT", 0, 0),
            ("user_message", "INTEGER", 0, 1),
            ("assistant_message", "INTEGER", 0, 0),
            ("created", "REAL", 0, 1),
        ]
        if len(mt_cols) != len(expected_cols):
            raise Conflict(f"Schema corruption: model_turns column count mismatch: expected {len(expected_cols)}, found {len(mt_cols)}")

        for col, expected_type, expected_pk, expected_nn in expected_cols:
            if col not in mt_cols or mt_cols[col][0] != expected_type:
                raise Conflict(f"Schema corruption: column {col} in model_turns missing or invalid type")
            if mt_cols[col][1] != expected_pk:
                raise Conflict(f"Schema corruption: column {col} in model_turns primary key mismatch")
            if expected_nn and mt_cols[col][2] != 1:
                raise Conflict(f"Schema corruption: column {col} in model_turns must be NOT NULL")

        # 4. Validate foreign keys of model_turns (legacy RESTRICT / NO ACTION semantics, no CASCADE)
        mt_fks = [
            (r["table"], r["from"], r["to"], (r["on_delete"] or "NO ACTION").upper())
            for r in self.db.execute("PRAGMA foreign_key_list(model_turns)").fetchall()
        ]
        fk_map = {(fk[1], fk[0], fk[2]): fk[3] for fk in mt_fks}
        for col, target_table, target_col in [
            ("conversation", "conversations", "id"),
            ("project", "projects", "id"),
            ("user_message", "messages", "id"),
            ("assistant_message", "messages", "id"),
        ]:
            if (col, target_table, target_col) not in fk_map:
                raise Conflict(f"Schema corruption: model_turns.{col} must reference {target_table}({target_col})")
            action = fk_map[(col, target_table, target_col)]
            if action not in ("NO ACTION", "RESTRICT"):
                raise Conflict(f"Schema corruption: model_turns.{col} has non-standard delete action: {action}")

        # 5. Validate unique constraint on (conversation, request_id)
        # and partial unique index on conversation WHERE state IN ('planned', 'generating')
        mt_indexes = [r["name"] for r in self.db.execute("PRAGMA index_list(model_turns)").fetchall()]
        if "conversation_model_active" not in mt_indexes:
            raise Conflict("Schema corruption: required index 'conversation_model_active' missing")

        active_idx_cols = [
            r["name"]
            for r in self.db.execute("PRAGMA index_info(conversation_model_active)").fetchall()
        ]
        if active_idx_cols != ["conversation"]:
            raise Conflict("Schema corruption: 'conversation_model_active' must index (conversation)")

        active_idx_meta = self.db.execute(
            "SELECT [unique], [partial] FROM pragma_index_list('model_turns') WHERE name = 'conversation_model_active'"
        ).fetchone()
        if not active_idx_meta or active_idx_meta[0] != 1 or active_idx_meta[1] != 1:
            raise Conflict("Schema corruption: 'conversation_model_active' must be a unique partial index")

        active_idx_sql_row = self.db.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' AND name='conversation_model_active'"
        ).fetchone()
        if not active_idx_sql_row or not active_idx_sql_row[0]:
            raise Conflict("Schema corruption: missing SQL definition for 'conversation_model_active'")
        clean_idx_sql = active_idx_sql_row[0].replace(" ", "").upper()
        if "WHERE" not in clean_idx_sql or "STATEIN('PLANNED','GENERATING')" not in clean_idx_sql:
            raise Conflict("Schema corruption: 'conversation_model_active' must specify WHERE state IN ('planned', 'generating')")

    def _migrate_v3_to_v4(self) -> None:
        """Migrate a v3 database to v4 preserving all existing records within an atomic transaction."""
        with self.transaction():
            # 1. Structural validation of existing v3 schema
            self._validate_schema_v3()

            # 2. Apply v4 schema migrations
            for statement in MIGRATION_V4:
                self.db.execute(statement)

            # 3. Validate structural invariants of the migrated v4 schema
            self._validate_schema_v4()

            # 4. Advance user_version atomically as the final migration action
            self.db.execute("PRAGMA user_version = 4")

    def _validate_schema_v5(self) -> None:
        """Deep structural validation of Version 5 tables, columns, constraints, foreign keys, and indexes."""
        # 1. First validate v4 core tables
        self._validate_schema_v4()

        # 2. Validate chat_attachments table exists
        tables = {
            r[0]
            for r in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        if "chat_attachments" not in tables:
            raise Conflict("Schema corruption: required table 'chat_attachments' missing from version 5 database")

        # 3. Validate chat_attachments structure (9 columns)
        att_cols = {
            r["name"]: (r["type"].upper(), r["pk"], r["notnull"], r["dflt_value"])
            for r in self.db.execute("PRAGMA table_info(chat_attachments)").fetchall()
        }
        expected_cols = [
            ("attachment_id", "TEXT", 1, 0, None),
            ("conversation_id", "TEXT", 0, 1, None),
            ("original_name", "TEXT", 0, 1, None),
            ("size_bytes", "INTEGER", 0, 1, None),
            ("sha256", "TEXT", 0, 1, None),
            ("received_bytes", "INTEGER", 0, 1, "0"),
            ("state", "TEXT", 0, 1, None),
            ("request_id", "TEXT", 0, 1, None),
            ("created_at", "REAL", 0, 1, None),
        ]
        if len(att_cols) != len(expected_cols):
            raise Conflict(f"Schema corruption: chat_attachments column count mismatch: expected {len(expected_cols)}, found {len(att_cols)}")

        for col, expected_type, expected_pk, expected_nn, expected_dflt in expected_cols:
            if col not in att_cols or att_cols[col][0] != expected_type:
                raise Conflict(f"Schema corruption: column {col} in chat_attachments missing or invalid type")
            if att_cols[col][1] != expected_pk:
                raise Conflict(f"Schema corruption: column {col} in chat_attachments primary key mismatch")
            if expected_nn and att_cols[col][2] != 1:
                raise Conflict(f"Schema corruption: column {col} in chat_attachments must be NOT NULL")
            if expected_dflt is not None and str(att_cols[col][3]) != expected_dflt:
                raise Conflict(f"Schema corruption: column {col} in chat_attachments default value mismatch")

        # 4. Validate foreign key to conversations(id) (legacy RESTRICT / NO ACTION semantics, no CASCADE)
        att_fks = [
            (r["table"], r["from"], r["to"], (r["on_delete"] or "NO ACTION").upper())
            for r in self.db.execute("PRAGMA foreign_key_list(chat_attachments)").fetchall()
        ]
        if not any(
            fk[0] == "conversations" and fk[1] == "conversation_id" and fk[2] == "id"
            for fk in att_fks
        ):
            raise Conflict("Schema corruption: chat_attachments must reference conversations(id)")
        fk_action = next(fk[3] for fk in att_fks if fk[0] == "conversations" and fk[1] == "conversation_id")
        if fk_action not in ("NO ACTION", "RESTRICT"):
            raise Conflict(f"Schema corruption: chat_attachments.conversation_id has non-standard delete action: {fk_action}")

        # 5. Validate unique constraint on (conversation_id, request_id)
        att_indexes = [r["name"] for r in self.db.execute("PRAGMA index_list(chat_attachments)").fetchall()]
        has_unique_conv_req = False
        for idx in att_indexes:
            idx_cols = [
                r["name"]
                for r in self.db.execute(f"PRAGMA index_info({idx})").fetchall()
            ]
            idx_meta = self.db.execute(
                f"SELECT [unique] FROM pragma_index_list('chat_attachments') WHERE name = '{idx}'"
            ).fetchone()
            if idx_cols == ["conversation_id", "request_id"] and idx_meta and idx_meta[0] == 1:
                has_unique_conv_req = True
                break
        if not has_unique_conv_req:
            raise Conflict("Schema corruption: chat_attachments must enforce UNIQUE(conversation_id, request_id)")

        # 6. Validate index chat_attachment_conversation
        if "chat_attachment_conversation" not in att_indexes:
            raise Conflict("Schema corruption: required index 'chat_attachment_conversation' missing")
        cac_cols = [
            r["name"]
            for r in self.db.execute("PRAGMA index_info(chat_attachment_conversation)").fetchall()
        ]
        if cac_cols != ["conversation_id", "created_at"]:
            raise Conflict("Schema corruption: 'chat_attachment_conversation' must index (conversation_id, created_at)")

        # 7. Validate CHECK constraints on chat_attachments
        att_sql_row = self.db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='chat_attachments'"
        ).fetchone()
        if not att_sql_row or not att_sql_row[0]:
            raise Conflict("Schema corruption: missing table definition for chat_attachments")
        clean_sql = att_sql_row[0].replace(" ", "").upper()
        if "CHECK(SIZE_BYTESBETWEEN1AND1048576)" not in clean_sql:
            raise Conflict("Schema corruption: chat_attachments must enforce size_bytes CHECK constraint")
        if "CHECK(LENGTH(SHA256)=64)" not in clean_sql:
            raise Conflict("Schema corruption: chat_attachments must enforce sha256 length CHECK constraint")
        if "CHECK(RECEIVED_BYTES>=0ANDRECEIVED_BYTES<=SIZE_BYTES)" not in clean_sql:
            raise Conflict("Schema corruption: chat_attachments must enforce received_bytes CHECK constraint")
        if "CHECK(STATEIN('UPLOADING','READY','FAILED','REMOVED'))" not in clean_sql:
            raise Conflict("Schema corruption: chat_attachments must enforce state CHECK constraint")

    def _migrate_v4_to_v5(self) -> None:
        """Migrate a v4 database to v5 preserving all existing records within an atomic transaction."""
        with self.transaction():
            # 1. Structural validation of existing v4 schema
            self._validate_schema_v4()

            # 2. Apply v5 schema migrations
            for statement in MIGRATION_V5:
                self.db.execute(statement)

            # 3. Validate structural invariants of the migrated v5 schema
            self._validate_schema_v5()

            # 4. Advance user_version atomically as the final migration action
            self.db.execute("PRAGMA user_version = 5")

    def _validate_schema_v6(self) -> None:
        """Deep structural validation of Version 6 tables, columns, constraints, foreign keys, and indexes."""
        # 1. First validate v5 core tables
        self._validate_schema_v5()

        # 2. Validate coding_runs table exists
        tables = {
            r[0]
            for r in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        if "coding_runs" not in tables:
            raise Conflict("Schema corruption: required table 'coding_runs' missing from version 6 database")

        # 3. Validate coding_runs structure (10 columns)
        run_cols = {
            r["name"]: (r["type"].upper(), r["pk"], r["notnull"], r["dflt_value"])
            for r in self.db.execute("PRAGMA table_info(coding_runs)").fetchall()
        }
        expected_cols = [
            ("id", "TEXT", 1, 0, None),
            ("project", "TEXT", 0, 1, None),
            ("resource", "TEXT", 0, 1, None),
            ("plan", "TEXT", 0, 1, None),
            ("owner", "TEXT", 0, 1, None),
            ("state", "TEXT", 0, 1, None),
            ("position", "INTEGER", 0, 1, "0"),
            ("task", "TEXT", 0, 0, None),
            ("results", "TEXT", 0, 1, "'[]'"),
            ("request_id", "TEXT", 0, 0, None),
        ]
        if len(run_cols) != len(expected_cols):
            raise Conflict(f"Schema corruption: coding_runs column count mismatch: expected {len(expected_cols)}, found {len(run_cols)}")

        for col, expected_type, expected_pk, expected_nn, expected_dflt in expected_cols:
            if col not in run_cols or run_cols[col][0] != expected_type:
                raise Conflict(f"Schema corruption: column {col} in coding_runs missing or invalid type")
            if run_cols[col][1] != expected_pk:
                raise Conflict(f"Schema corruption: column {col} in coding_runs primary key mismatch")
            if expected_nn and run_cols[col][2] != 1:
                raise Conflict(f"Schema corruption: column {col} in coding_runs must be NOT NULL")
            if expected_dflt is not None and str(run_cols[col][3]) != expected_dflt:
                raise Conflict(f"Schema corruption: column {col} in coding_runs default value mismatch")

        # 4. Validate foreign key to projects(id) (legacy RESTRICT / NO ACTION semantics, no CASCADE)
        run_fks = [
            (r["table"], r["from"], r["to"], (r["on_delete"] or "NO ACTION").upper())
            for r in self.db.execute("PRAGMA foreign_key_list(coding_runs)").fetchall()
        ]
        if not any(
            fk[0] == "projects" and fk[1] == "project" and fk[2] == "id"
            for fk in run_fks
        ):
            raise Conflict("Schema corruption: coding_runs must reference projects(id)")
        fk_action = next(fk[3] for fk in run_fks if fk[0] == "projects" and fk[1] == "project")
        if fk_action not in ("NO ACTION", "RESTRICT"):
            raise Conflict(f"Schema corruption: coding_runs.project has non-standard delete action: {fk_action}")

        # 5. Validate unique constraint on (project, request_id)
        run_indexes = {r["name"]: r for r in self.db.execute("PRAGMA index_list(coding_runs)").fetchall()}
        if "coding_run_request" not in run_indexes or run_indexes["coding_run_request"]["unique"] != 1:
            raise Conflict("Schema corruption: coding_runs must enforce unique coding_run_request")
        crr_cols = [
            r["name"]
            for r in self.db.execute("PRAGMA index_info(coding_run_request)").fetchall()
        ]
        if crr_cols != ["project", "request_id"]:
            raise Conflict("Schema corruption: coding_run_request must index (project, request_id)")

        # 6. Validate partial unique index coding_resource_active
        if "coding_resource_active" not in run_indexes or run_indexes["coding_resource_active"]["unique"] != 1 or run_indexes["coding_resource_active"]["partial"] != 1:
            raise Conflict("Schema corruption: coding_runs must enforce unique partial index coding_resource_active")
        cra_cols = [
            r["name"]
            for r in self.db.execute("PRAGMA index_info(coding_resource_active)").fetchall()
        ]
        if cra_cols != ["project", "resource"]:
            raise Conflict("Schema corruption: coding_resource_active must index (project, resource)")

        # 7. Validate CHECK constraints on coding_runs
        run_sql_row = self.db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='coding_runs'"
        ).fetchone()
        if not run_sql_row or not run_sql_row[0]:
            raise Conflict("Schema corruption: missing table definition for coding_runs")
        clean_sql = run_sql_row[0].replace(" ", "").replace("\n", "").upper()
        if "CHECK(STATEIN('PLANNED','WAITING_APPROVAL','RUNNING','BLOCKED','CANCELLATION_REQUESTED','READY_FOR_REVIEW','FAILED','CANCELLED'))" not in clean_sql:
            raise Conflict("Schema corruption: coding_runs must enforce state CHECK constraint")
        if "CHECK(POSITION>=0)" not in clean_sql:
            raise Conflict("Schema corruption: coding_runs must enforce position CHECK constraint")

    def _migrate_v5_to_v6(self) -> None:
        """Migrate a v5 database to v6 preserving all existing records within an atomic transaction."""
        with self.transaction():
            # 1. Structural validation of existing v5 schema
            self._validate_schema_v5()

            # 2. Apply v6 schema migrations
            for statement in MIGRATION_V6:
                self.db.execute(statement)

            # 3. Validate structural invariants of the migrated v6 schema
            self._validate_schema_v6()

            # 4. Advance user_version atomically as the final migration action
            self.db.execute("PRAGMA user_version = 6")

    def _validate_schema_v7(self) -> None:
        """Deep structural validation of Version 7 tables, columns, constraints, foreign keys, and indexes."""
        # 1. First validate v6 core tables
        self._validate_schema_v6()

        # 2. Validate coding_proposals table exists
        tables = {
            r[0]
            for r in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        if "coding_proposals" not in tables:
            raise Conflict("Schema corruption: required table 'coding_proposals' missing from version 7 database")

        # 3. Validate coding_proposals structure (14 columns)
        prop_cols = {
            r["name"]: (r["type"].upper(), r["pk"], r["notnull"], r["dflt_value"])
            for r in self.db.execute("PRAGMA table_info(coding_proposals)").fetchall()
        }
        expected_cols = [
            ("id", "TEXT", 1, 0, None),
            ("project", "TEXT", 0, 1, None),
            ("conversation", "TEXT", 0, 1, None),
            ("turn_id", "TEXT", 0, 1, None),
            ("path", "TEXT", 0, 1, None),
            ("source_sha256", "TEXT", 0, 1, None),
            ("proposed_sha256", "TEXT", 0, 1, None),
            ("before", "TEXT", 0, 1, None),
            ("after", "TEXT", 0, 1, None),
            ("line_ending", "TEXT", 0, 1, None),
            ("start_line", "INTEGER", 0, 1, None),
            ("state", "TEXT", 0, 1, None),
            ("request_id", "TEXT", 0, 0, None),
            ("created", "REAL", 0, 1, None),
        ]
        if len(prop_cols) != len(expected_cols):
            raise Conflict(f"Schema corruption: coding_proposals column count mismatch: expected {len(expected_cols)}, found {len(prop_cols)}")

        for col, expected_type, expected_pk, expected_nn, expected_dflt in expected_cols:
            if col not in prop_cols or prop_cols[col][0] != expected_type:
                raise Conflict(f"Schema corruption: column {col} in coding_proposals missing or invalid type")
            if prop_cols[col][1] != expected_pk:
                raise Conflict(f"Schema corruption: column {col} in coding_proposals primary key mismatch")
            if expected_nn and prop_cols[col][2] != 1:
                raise Conflict(f"Schema corruption: column {col} in coding_proposals must be NOT NULL")
            if expected_dflt is not None and str(prop_cols[col][3]) != expected_dflt:
                raise Conflict(f"Schema corruption: column {col} in coding_proposals default value mismatch")

        # 4. Validate foreign keys
        prop_fks = [
            (r["table"], r["from"], r["to"], (r["on_delete"] or "NO ACTION").upper())
            for r in self.db.execute("PRAGMA foreign_key_list(coding_proposals)").fetchall()
        ]
        if not any(fk[0] == "projects" and fk[1] == "project" and fk[2] == "id" for fk in prop_fks):
            raise Conflict("Schema corruption: coding_proposals must reference projects(id)")
        if not any(fk[0] == "conversations" and fk[1] == "conversation" and fk[2] == "id" for fk in prop_fks):
            raise Conflict("Schema corruption: coding_proposals must reference conversations(id)")
        if not any(fk[0] == "model_turns" and fk[1] == "turn_id" and fk[2] == "id" for fk in prop_fks):
            raise Conflict("Schema corruption: coding_proposals must reference model_turns(id)")

        # 5. Validate indexes
        all_indexes = {
            r[0]
            for r in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        for req_idx in ["idx_coding_proposals_project", "idx_coding_proposals_conversation", "idx_coding_proposals_turn"]:
            if req_idx not in all_indexes:
                raise Conflict(f"Schema corruption: required index '{req_idx}' missing")

        # Validate index columns
        idx_project_cols = [r["name"] for r in self.db.execute("PRAGMA index_info(idx_coding_proposals_project)").fetchall()]
        if idx_project_cols != ["project"]:
            raise Conflict("Schema corruption: idx_coding_proposals_project must index (project)")

        idx_conv_cols = [r["name"] for r in self.db.execute("PRAGMA index_info(idx_coding_proposals_conversation)").fetchall()]
        if idx_conv_cols != ["conversation"]:
            raise Conflict("Schema corruption: idx_coding_proposals_conversation must index (conversation)")

        idx_turn_cols = [r["name"] for r in self.db.execute("PRAGMA index_info(idx_coding_proposals_turn)").fetchall()]
        if idx_turn_cols != ["turn_id"]:
            raise Conflict("Schema corruption: idx_coding_proposals_turn must index (turn_id)")

        # Check idx_coding_proposals_request (partial unique)
        prop_indexes = {
            r["name"]: {"unique": r["unique"], "partial": r["partial"]}
            for r in self.db.execute("PRAGMA index_list(coding_proposals)").fetchall()
        }
        if "idx_coding_proposals_request" not in prop_indexes or prop_indexes["idx_coding_proposals_request"]["unique"] != 1 or prop_indexes["idx_coding_proposals_request"]["partial"] != 1:
            raise Conflict("Schema corruption: coding_proposals must enforce unique partial index idx_coding_proposals_request")

        idx_req_cols = [r["name"] for r in self.db.execute("PRAGMA index_info(idx_coding_proposals_request)").fetchall()]
        if idx_req_cols != ["conversation", "request_id"]:
            raise Conflict("Schema corruption: idx_coding_proposals_request must index (conversation, request_id)")

        idx_req_sql = self.db.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' AND name='idx_coding_proposals_request'"
        ).fetchone()
        if not idx_req_sql or not idx_req_sql[0] or "request_id IS NOT NULL" not in idx_req_sql[0]:
            raise Conflict("Schema corruption: idx_coding_proposals_request must be partial index with predicate WHERE request_id IS NOT NULL")

        # 6. Validate CHECK constraints on coding_proposals
        prop_sql_row = self.db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='coding_proposals'"
        ).fetchone()
        if not prop_sql_row or not prop_sql_row[0]:
            raise Conflict("Schema corruption: missing table definition for coding_proposals")
        clean_sql = prop_sql_row[0].replace(" ", "").replace("\n", "").upper()
        if "CHECK(LENGTH(SOURCE_SHA256)=64)" not in clean_sql:
            raise Conflict("Schema corruption: coding_proposals must enforce source_sha256 length CHECK constraint")
        if "CHECK(LENGTH(PROPOSED_SHA256)=64)" not in clean_sql:
            raise Conflict("Schema corruption: coding_proposals must enforce proposed_sha256 length CHECK constraint")
        if "CHECK(LINE_ENDINGIN('LF','CRLF'))" not in clean_sql:
            raise Conflict("Schema corruption: coding_proposals must enforce line_ending CHECK constraint")
        if "CHECK(START_LINE>=1)" not in clean_sql:
            raise Conflict("Schema corruption: coding_proposals must enforce start_line CHECK constraint")
        if "CHECK(STATEIN('PROPOSED','WITHDRAWN','SUPERSEDED'))" not in clean_sql:
            raise Conflict("Schema corruption: coding_proposals must enforce state CHECK constraint")

    def _migrate_v6_to_v7(self) -> None:
        """Migrate a v6 database to v7 preserving all existing records within an atomic transaction."""
        with self.transaction():
            # 1. Structural validation of existing v6 schema
            self._validate_schema_v6()

            # 2. Apply v7 schema migrations
            for statement in MIGRATION_V7:
                self.db.execute(statement)

            # 3. Validate structural invariants of the migrated v7 schema
            self._validate_schema_v7()

            # 4. Advance user_version atomically as the final migration action
            self.db.execute("PRAGMA user_version = 7")

    def _validate_schema_v8(self) -> None:
        """Deep structural validation of Version 8 tables, columns, constraints, foreign keys, and indexes."""
        # 1. First validate v7 core tables
        self._validate_schema_v7()

        # 2. Validate coding_proposal_reviews table exists
        tables = {
            r[0]
            for r in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        if "coding_proposal_reviews" not in tables:
            raise Conflict("Schema corruption: required table 'coding_proposal_reviews' missing from version 8 database")

        # 3. Validate coding_proposal_reviews structure (12 columns)
        rev_cols = {
            r["name"]: (r["type"].upper(), r["pk"], r["notnull"], r["dflt_value"])
            for r in self.db.execute("PRAGMA table_info(coding_proposal_reviews)").fetchall()
        }
        expected_cols = [
            ("id", "TEXT", 1, 0, None),
            ("project", "TEXT", 0, 1, None),
            ("conversation", "TEXT", 0, 1, None),
            ("proposal_id", "TEXT", 0, 1, None),
            ("turn_id", "TEXT", 0, 1, None),
            ("reviewer", "TEXT", 0, 1, None),
            ("role", "TEXT", 0, 1, None),
            ("request_id", "TEXT", 0, 1, None),
            ("review_sha256", "TEXT", 0, 1, None),
            ("plan", "TEXT", 0, 1, None),
            ("state", "TEXT", 0, 1, None),
            ("created", "REAL", 0, 1, None),
        ]
        if len(rev_cols) != len(expected_cols):
            raise Conflict(f"Schema corruption: coding_proposal_reviews column count mismatch: expected {len(expected_cols)}, found {len(rev_cols)}")

        for col, expected_type, expected_pk, expected_nn, expected_dflt in expected_cols:
            if col not in rev_cols or rev_cols[col][0] != expected_type:
                raise Conflict(f"Schema corruption: column {col} in coding_proposal_reviews missing or invalid type")
            if rev_cols[col][1] != expected_pk:
                raise Conflict(f"Schema corruption: column {col} in coding_proposal_reviews primary key mismatch")
            if expected_nn and rev_cols[col][2] != 1:
                raise Conflict(f"Schema corruption: column {col} in coding_proposal_reviews must be NOT NULL")
            if expected_dflt is not None and str(rev_cols[col][3]) != expected_dflt:
                raise Conflict(f"Schema corruption: column {col} in coding_proposal_reviews default value mismatch")

        # 4. Validate foreign keys
        rev_fks = [
            (r["table"], r["from"], r["to"], (r["on_delete"] or "NO ACTION").upper())
            for r in self.db.execute("PRAGMA foreign_key_list(coding_proposal_reviews)").fetchall()
        ]
        if not any(fk[0] == "projects" and fk[1] == "project" and fk[2] == "id" for fk in rev_fks):
            raise Conflict("Schema corruption: coding_proposal_reviews must reference projects(id)")
        if not any(fk[0] == "conversations" and fk[1] == "conversation" and fk[2] == "id" for fk in rev_fks):
            raise Conflict("Schema corruption: coding_proposal_reviews must reference conversations(id)")
        if not any(fk[0] == "coding_proposals" and fk[1] == "proposal_id" and fk[2] == "id" for fk in rev_fks):
            raise Conflict("Schema corruption: coding_proposal_reviews must reference coding_proposals(id)")
        if not any(fk[0] == "model_turns" and fk[1] == "turn_id" and fk[2] == "id" for fk in rev_fks):
            raise Conflict("Schema corruption: coding_proposal_reviews must reference model_turns(id)")

        # 5. Validate indexes
        all_indexes = {
            r[0]
            for r in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        for req_idx in [
            "idx_coding_proposal_reviews_project",
            "idx_coding_proposal_reviews_conversation",
            "idx_coding_proposal_reviews_proposal",
        ]:
            if req_idx not in all_indexes:
                raise Conflict(f"Schema corruption: required index '{req_idx}' missing")

        # Validate index columns
        idx_project_cols = [r["name"] for r in self.db.execute("PRAGMA index_info(idx_coding_proposal_reviews_project)").fetchall()]
        if idx_project_cols != ["project"]:
            raise Conflict("Schema corruption: idx_coding_proposal_reviews_project must index (project)")

        idx_conv_cols = [r["name"] for r in self.db.execute("PRAGMA index_info(idx_coding_proposal_reviews_conversation)").fetchall()]
        if idx_conv_cols != ["conversation"]:
            raise Conflict("Schema corruption: idx_coding_proposal_reviews_conversation must index (conversation)")

        idx_prop_cols = [r["name"] for r in self.db.execute("PRAGMA index_info(idx_coding_proposal_reviews_proposal)").fetchall()]
        if idx_prop_cols != ["proposal_id"]:
            raise Conflict("Schema corruption: idx_coding_proposal_reviews_proposal must index (proposal_id)")

        # Validate unique constraint on (conversation, request_id)
        rev_indexes = [r["name"] for r in self.db.execute("PRAGMA index_list(coding_proposal_reviews)").fetchall()]
        has_conv_req_unique = False
        for idx in rev_indexes:
            idx_cols = [r["name"] for r in self.db.execute(f"PRAGMA index_info({idx})").fetchall()]
            idx_meta = self.db.execute(
                f"SELECT [unique] FROM pragma_index_list('coding_proposal_reviews') WHERE name = '{idx}'"
            ).fetchone()
            if idx_cols == ["conversation", "request_id"] and idx_meta and idx_meta[0] == 1:
                has_conv_req_unique = True
                break
        if not has_conv_req_unique:
            raise Conflict("Schema corruption: coding_proposal_reviews must enforce UNIQUE(conversation, request_id)")

        # 6. Validate CHECK constraints on coding_proposal_reviews
        rev_sql_row = self.db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='coding_proposal_reviews'"
        ).fetchone()
        if not rev_sql_row or not rev_sql_row[0]:
            raise Conflict("Schema corruption: missing table definition for coding_proposal_reviews")
        clean_sql = rev_sql_row[0].replace(" ", "").replace("\n", "").upper()
        if "CHECK(ROLEIN('CONTROLLER','GOAL_VERIFICATION_POLICY'))" not in clean_sql:
            raise Conflict("Schema corruption: coding_proposal_reviews must enforce role CHECK constraint")
        if "CHECK(LENGTH(REVIEW_SHA256)=64)" not in clean_sql:
            raise Conflict("Schema corruption: coding_proposal_reviews must enforce review_sha256 length CHECK constraint")
        if "CHECK(STATEIN('PENDING','APPROVED','REJECTED','WITHDRAWN','COMPLETED','FAILED'))" not in clean_sql:
            raise Conflict("Schema corruption: coding_proposal_reviews must enforce state CHECK constraint")

    def _migrate_v7_to_v8(self) -> None:
        """Migrate a v7 database to v8 preserving all existing records within an atomic transaction."""
        with self.transaction():
            # 1. Structural validation of existing v7 schema
            self._validate_schema_v7()

            # 2. Apply v8 schema migrations
            for statement in MIGRATION_V8:
                self.db.execute(statement)

            # 3. Validate structural invariants of the migrated v8 schema
            self._validate_schema_v8()

            # 4. Advance user_version atomically as the final migration action
            self.db.execute("PRAGMA user_version = 8")

    def _validate_schema_v9(self) -> None:
        """Deep structural validation of Version 9 tables, columns, constraints, foreign keys, and indexes."""
        # 1. First validate v8 core tables
        self._validate_schema_v8()

        # 2. Validate coding_tasks, coding_task_requests, coding_execution_attempts tables exist
        tables = {
            r[0]
            for r in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        for req_tbl in ["coding_tasks", "coding_task_requests", "coding_execution_attempts"]:
            if req_tbl not in tables:
                raise Conflict(f"Schema corruption: required table '{req_tbl}' missing from version 9 database")

        # 3. Validate coding_tasks structure (14 columns)
        task_cols = {
            r["name"]: (r["type"].upper(), r["pk"], r["notnull"], r["dflt_value"])
            for r in self.db.execute("PRAGMA table_info(coding_tasks)").fetchall()
        }
        expected_task_cols = [
            ("id", "TEXT", 1, 0, None),
            ("project", "TEXT", 0, 1, None),
            ("conversation", "TEXT", 0, 0, None),
            ("action", "TEXT", 0, 1, None),
            ("resource", "TEXT", 0, 1, None),
            ("payload", "TEXT", 0, 1, None),
            ("digest", "TEXT", 0, 1, None),
            ("state", "TEXT", 0, 1, None),
            ("lease_token", "TEXT", 0, 0, None),
            ("lease_until", "REAL", 0, 0, None),
            ("policy_version", "INTEGER", 0, 1, "1"),
            ("evidence", "TEXT", 0, 0, None),
            ("created", "REAL", 0, 1, None),
            ("updated", "REAL", 0, 1, None),
        ]
        if len(task_cols) != len(expected_task_cols):
            raise Conflict(f"Schema corruption: coding_tasks column count mismatch: expected {len(expected_task_cols)}, found {len(task_cols)}")

        for col, expected_type, expected_pk, expected_nn, expected_dflt in expected_task_cols:
            if col not in task_cols or task_cols[col][0] != expected_type:
                raise Conflict(f"Schema corruption: column {col} in coding_tasks missing or invalid type")
            if task_cols[col][1] != expected_pk:
                raise Conflict(f"Schema corruption: column {col} in coding_tasks primary key mismatch")
            if expected_nn and task_cols[col][2] != 1:
                raise Conflict(f"Schema corruption: column {col} in coding_tasks must be NOT NULL")
            if expected_dflt is not None and str(task_cols[col][3]) != expected_dflt:
                raise Conflict(f"Schema corruption: column {col} in coding_tasks default value mismatch")

        # 4. Validate coding_task_requests structure (4 columns)
        req_cols = {
            r["name"]: (r["type"].upper(), r["pk"], r["notnull"], r["dflt_value"])
            for r in self.db.execute("PRAGMA table_info(coding_task_requests)").fetchall()
        }
        expected_req_cols = [
            ("project", "TEXT", 1, 1, None),
            ("request_id", "TEXT", 2, 1, None),
            ("digest", "TEXT", 0, 1, None),
            ("task", "TEXT", 0, 1, None),
        ]
        if len(req_cols) != len(expected_req_cols):
            raise Conflict(f"Schema corruption: coding_task_requests column count mismatch: expected {len(expected_req_cols)}, found {len(req_cols)}")

        for col, expected_type, expected_pk, expected_nn, expected_dflt in expected_req_cols:
            if col not in req_cols or req_cols[col][0] != expected_type:
                raise Conflict(f"Schema corruption: column {col} in coding_task_requests missing or invalid type")
            if req_cols[col][1] != expected_pk:
                raise Conflict(f"Schema corruption: column {col} in coding_task_requests primary key mismatch")
            if expected_nn and req_cols[col][2] != 1:
                raise Conflict(f"Schema corruption: column {col} in coding_task_requests must be NOT NULL")

        # 5. Validate coding_execution_attempts structure (3 columns)
        att_cols = {
            r["name"]: (r["type"].upper(), r["pk"], r["notnull"], r["dflt_value"])
            for r in self.db.execute("PRAGMA table_info(coding_execution_attempts)").fetchall()
        }
        expected_att_cols = [
            ("task", "TEXT", 1, 1, None),
            ("token", "TEXT", 2, 1, None),
            ("started_at", "REAL", 0, 1, None),
        ]
        if len(att_cols) != len(expected_att_cols):
            raise Conflict(f"Schema corruption: coding_execution_attempts column count mismatch: expected {len(expected_att_cols)}, found {len(att_cols)}")

        for col, expected_type, expected_pk, expected_nn, expected_dflt in expected_att_cols:
            if col not in att_cols or att_cols[col][0] != expected_type:
                raise Conflict(f"Schema corruption: column {col} in coding_execution_attempts missing or invalid type")
            if att_cols[col][1] != expected_pk:
                raise Conflict(f"Schema corruption: column {col} in coding_execution_attempts primary key mismatch")
            if expected_nn and att_cols[col][2] != 1:
                raise Conflict(f"Schema corruption: column {col} in coding_execution_attempts must be NOT NULL")

        # 6. Validate foreign keys
        task_fks = [
            (r["table"], r["from"], r["to"], (r["on_delete"] or "NO ACTION").upper())
            for r in self.db.execute("PRAGMA foreign_key_list(coding_tasks)").fetchall()
        ]
        if not any(fk[0] == "projects" and fk[1] == "project" and fk[2] == "id" for fk in task_fks):
            raise Conflict("Schema corruption: coding_tasks must reference projects(id)")
        if not any(fk[0] == "conversations" and fk[1] == "conversation" and fk[2] == "id" for fk in task_fks):
            raise Conflict("Schema corruption: coding_tasks must reference conversations(id)")

        req_fks = [
            (r["table"], r["from"], r["to"], (r["on_delete"] or "NO ACTION").upper())
            for r in self.db.execute("PRAGMA foreign_key_list(coding_task_requests)").fetchall()
        ]
        if not any(fk[0] == "projects" and fk[1] == "project" and fk[2] == "id" for fk in req_fks):
            raise Conflict("Schema corruption: coding_task_requests must reference projects(id)")
        if not any(fk[0] == "coding_tasks" and fk[1] == "task" and fk[2] == "id" for fk in req_fks):
            raise Conflict("Schema corruption: coding_task_requests must reference coding_tasks(id)")

        att_fks = [
            (r["table"], r["from"], r["to"], (r["on_delete"] or "NO ACTION").upper())
            for r in self.db.execute("PRAGMA foreign_key_list(coding_execution_attempts)").fetchall()
        ]
        if not any(fk[0] == "coding_tasks" and fk[1] == "task" and fk[2] == "id" for fk in att_fks):
            raise Conflict("Schema corruption: coding_execution_attempts must reference coding_tasks(id)")

        # 7. Validate indexes
        all_indexes = {
            r[0]
            for r in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        for req_idx in [
            "idx_coding_tasks_project",
            "idx_coding_tasks_recovery",
            "idx_coding_tasks_conversation",
            "idx_coding_task_requests_task",
        ]:
            if req_idx not in all_indexes:
                raise Conflict(f"Schema corruption: required index '{req_idx}' missing")

        idx_proj_cols = [r["name"] for r in self.db.execute("PRAGMA index_info(idx_coding_tasks_project)").fetchall()]
        if idx_proj_cols != ["project"]:
            raise Conflict("Schema corruption: idx_coding_tasks_project must index (project)")

        idx_rec_cols = [r["name"] for r in self.db.execute("PRAGMA index_info(idx_coding_tasks_recovery)").fetchall()]
        if idx_rec_cols != ["project", "state", "lease_until"]:
            raise Conflict("Schema corruption: idx_coding_tasks_recovery must index (project, state, lease_until)")

        idx_conv_cols = [r["name"] for r in self.db.execute("PRAGMA index_info(idx_coding_tasks_conversation)").fetchall()]
        if idx_conv_cols != ["conversation"]:
            raise Conflict("Schema corruption: idx_coding_tasks_conversation must index (conversation)")

        idx_req_t_cols = [r["name"] for r in self.db.execute("PRAGMA index_info(idx_coding_task_requests_task)").fetchall()]
        if idx_req_t_cols != ["task"]:
            raise Conflict("Schema corruption: idx_coding_task_requests_task must index (task)")

        # 8. Validate CHECK constraints on coding_tasks and coding_task_requests
        task_sql_row = self.db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='coding_tasks'"
        ).fetchone()
        if not task_sql_row or not task_sql_row[0]:
            raise Conflict("Schema corruption: missing table definition for coding_tasks")
        clean_task_sql = task_sql_row[0].replace(" ", "").replace("\n", "").upper()
        if "CHECK(ACTIONIN('READ','WRITE','EXECUTE'))" not in clean_task_sql:
            raise Conflict("Schema corruption: coding_tasks must enforce action CHECK constraint")
        if "CHECK(LENGTH(DIGEST)=64)" not in clean_task_sql:
            raise Conflict("Schema corruption: coding_tasks must enforce digest length CHECK constraint")
        if (
            "CHECK(STATEIN('QUEUED','RUNNING','SUCCEEDED','FAILED','CANCELLED','INTERRUPTED','CANCELLATION_REQUESTED','CANCELLATION_UNCONFIRMED'))" not in clean_task_sql
            and "CHECK(STATEIN('QUEUED','WAITING_APPROVAL','RUNNING','SUCCEEDED','FAILED','CANCELLED','INTERRUPTED','CANCELLATION_REQUESTED','CANCELLATION_UNCONFIRMED'))" not in clean_task_sql
        ):
            raise Conflict("Schema corruption: coding_tasks must enforce state CHECK constraint")

        req_sql_row = self.db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='coding_task_requests'"
        ).fetchone()
        if not req_sql_row or not req_sql_row[0]:
            raise Conflict("Schema corruption: missing table definition for coding_task_requests")
        clean_req_sql = req_sql_row[0].replace(" ", "").replace("\n", "").upper()
        if "CHECK(LENGTH(DIGEST)=64)" not in clean_req_sql:
            raise Conflict("Schema corruption: coding_task_requests must enforce digest length CHECK constraint")

    def _validate_schema_v10(self) -> None:
        """Deep structural validation of Version 10 tables, columns, constraints, foreign keys, and indexes."""
        # 1. First validate v9 core tables
        self._validate_schema_v9()

        # 2. Validate coding_approvals table exists
        tables = {
            r[0]
            for r in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        if "coding_approvals" not in tables:
            raise Conflict("Schema corruption: required table 'coding_approvals' missing from version 10 database")

        # 3. Validate coding_approvals structure (10 columns)
        app_cols = {
            r["name"]: (r["type"].upper(), r["pk"], r["notnull"], r["dflt_value"])
            for r in self.db.execute("PRAGMA table_info(coding_approvals)").fetchall()
        }
        expected_app_cols = [
            ("id", "TEXT", 1, 0, None),
            ("task", "TEXT", 0, 1, None),
            ("project", "TEXT", 0, 1, None),
            ("version", "INTEGER", 0, 1, "1"),
            ("digest", "TEXT", 0, 1, None),
            ("expires", "REAL", 0, 1, None),
            ("state", "TEXT", 0, 1, None),
            ("decided_by", "TEXT", 0, 0, None),
            ("created", "REAL", 0, 1, None),
            ("updated", "REAL", 0, 1, None),
        ]
        if len(app_cols) != len(expected_app_cols):
            raise Conflict(f"Schema corruption: coding_approvals column count mismatch: expected {len(expected_app_cols)}, found {len(app_cols)}")

        for col, expected_type, expected_pk, expected_nn, expected_dflt in expected_app_cols:
            if col not in app_cols or app_cols[col][0] != expected_type:
                raise Conflict(f"Schema corruption: column {col} in coding_approvals missing or invalid type")
            if app_cols[col][1] != expected_pk:
                raise Conflict(f"Schema corruption: column {col} in coding_approvals primary key mismatch")
            if expected_nn and app_cols[col][2] != 1:
                raise Conflict(f"Schema corruption: column {col} in coding_approvals must be NOT NULL")
            if expected_dflt is not None and app_cols[col][3] != expected_dflt:
                raise Conflict(f"Schema corruption: column {col} in coding_approvals default mismatch")

        # 4. Validate foreign keys
        app_fks = [
            (r["table"], r["from"], r["to"], (r["on_delete"] or "NO ACTION").upper())
            for r in self.db.execute("PRAGMA foreign_key_list(coding_approvals)").fetchall()
        ]
        if not any(fk[0] == "coding_tasks" and fk[1] == "task" and fk[2] == "id" for fk in app_fks):
            raise Conflict("Schema corruption: coding_approvals must reference coding_tasks(id)")
        if not any(fk[0] == "projects" and fk[1] == "project" and fk[2] == "id" for fk in app_fks):
            raise Conflict("Schema corruption: coding_approvals must reference projects(id)")

        # 5. Validate indexes
        all_indexes = {
            r[0]
            for r in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        for req_idx in [
            "idx_coding_approvals_task",
            "idx_coding_approvals_lookup",
            "idx_coding_approvals_project",
        ]:
            if req_idx not in all_indexes:
                raise Conflict(f"Schema corruption: required index '{req_idx}' missing")

        idx_task_cols = [r["name"] for r in self.db.execute("PRAGMA index_info(idx_coding_approvals_task)").fetchall()]
        if idx_task_cols != ["task", "version"]:
            raise Conflict("Schema corruption: idx_coding_approvals_task must index (task, version)")

        idx_lookup_cols = [r["name"] for r in self.db.execute("PRAGMA index_info(idx_coding_approvals_lookup)").fetchall()]
        if idx_lookup_cols != ["task", "version", "digest", "state", "expires"]:
            raise Conflict("Schema corruption: idx_coding_approvals_lookup must index (task, version, digest, state, expires)")

        idx_proj_cols = [r["name"] for r in self.db.execute("PRAGMA index_info(idx_coding_approvals_project)").fetchall()]
        if idx_proj_cols != ["project"]:
            raise Conflict("Schema corruption: idx_coding_approvals_project must index (project)")

        # 6. Validate CHECK constraints on coding_approvals
        app_sql_row = self.db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='coding_approvals'"
        ).fetchone()
        if not app_sql_row or not app_sql_row[0]:
            raise Conflict("Schema corruption: missing table definition for coding_approvals")
        clean_app_sql = app_sql_row[0].replace(" ", "").replace("\n", "").upper()
        if "CHECK(LENGTH(DIGEST)=64)" not in clean_app_sql:
            raise Conflict("Schema corruption: coding_approvals must enforce digest length CHECK constraint")
        if "CHECK(STATEIN('PENDING','APPROVED','REJECTED','CONSUMED','EXPIRED'))" not in clean_app_sql:
            raise Conflict("Schema corruption: coding_approvals must enforce state CHECK constraint")

    def _migrate_v8_to_v9(self) -> None:
        """Migrate a v8 database to v9 preserving all existing records within an atomic transaction."""
        with self.transaction():
            # 1. Structural validation of existing v8 schema
            self._validate_schema_v8()

            # 2. Apply v9 schema migrations
            for statement in MIGRATION_V9:
                self.db.execute(statement)

            # 3. Validate structural invariants of the migrated v9 schema
            self._validate_schema_v9()

            # 4. Advance user_version atomically as the final migration action
            self.db.execute("PRAGMA user_version = 9")

    def _migrate_v9_to_v10(self) -> None:
        """Migrate a v9 database to v10 preserving all existing records within an atomic transaction."""
        with self.transaction():
            # 1. Structural validation of existing v9 schema
            self._validate_schema_v9()

            # 2. Apply v10 schema migrations
            for statement in MIGRATION_V10:
                self.db.execute(statement)

            # 3. Validate structural invariants of the migrated v10 schema
            self._validate_schema_v10()

            # 4. Advance user_version atomically as the final migration action
            self.db.execute("PRAGMA user_version = 10")

    def _validate_schema_v11(self) -> None:
        """Deep structural validation of Version 11 tables, columns, constraints, foreign keys, and indexes."""
        # 1. First validate v10 core tables
        self._validate_schema_v10()

        # 2. Validate that coding_tasks in version 11 enforces waiting_approval in CHECK constraint
        task_sql_row = self.db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='coding_tasks'"
        ).fetchone()
        if not task_sql_row or not task_sql_row[0]:
            raise Conflict("Schema corruption: missing table definition for coding_tasks")
        clean_task_sql = task_sql_row[0].replace(" ", "").replace("\n", "").upper()
        if "CHECK(STATEIN('QUEUED','WAITING_APPROVAL','RUNNING','SUCCEEDED','FAILED','CANCELLED','INTERRUPTED','CANCELLATION_REQUESTED','CANCELLATION_UNCONFIRMED'))" not in clean_task_sql:
            raise Conflict("Schema corruption: coding_tasks in version 11 must enforce state CHECK constraint with waiting_approval")

        # 3. Validate coding_deliveries and coding_delivery_files tables exist
        tables = {
            r[0]
            for r in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        for req_tbl in ["coding_deliveries", "coding_delivery_files"]:
            if req_tbl not in tables:
                raise Conflict(f"Schema corruption: required table '{req_tbl}' missing from version 11 database")

        # 4. Validate coding_deliveries structure (18 columns)
        deliv_cols = {
            r["name"]: (r["type"].upper(), r["pk"], r["notnull"], r["dflt_value"])
            for r in self.db.execute("PRAGMA table_info(coding_deliveries)").fetchall()
        }
        expected_deliv_cols = [
            ("id", "TEXT", 1, 0, None),
            ("project", "TEXT", 0, 1, None),
            ("workspace", "TEXT", 0, 1, None),
            ("conversation", "TEXT", 0, 0, None),
            ("proposal", "TEXT", 0, 1, None),
            ("review", "TEXT", 0, 1, None),
            ("task", "TEXT", 0, 1, None),
            ("approval", "TEXT", 0, 1, None),
            ("request_id", "TEXT", 0, 1, None),
            ("delivery_sha256", "TEXT", 0, 1, None),
            ("source_baseline", "TEXT", 0, 1, None),
            ("target_hashes", "TEXT", 0, 1, None),
            ("state", "TEXT", 0, 1, None),
            ("written", "TEXT", 0, 1, "'[]'"),
            ("journal_path", "TEXT", 0, 0, None),
            ("recovery_record", "TEXT", 0, 0, None),
            ("failure", "TEXT", 0, 0, None),
            ("created", "REAL", 0, 1, None),
            ("updated", "REAL", 0, 1, None),
        ]
        if len(deliv_cols) != len(expected_deliv_cols):
            raise Conflict(f"Schema corruption: coding_deliveries column count mismatch: expected {len(expected_deliv_cols)}, found {len(deliv_cols)}")

        for col, expected_type, expected_pk, expected_nn, expected_dflt in expected_deliv_cols:
            if col not in deliv_cols or deliv_cols[col][0] != expected_type:
                raise Conflict(f"Schema corruption: column {col} in coding_deliveries missing or invalid type")
            if deliv_cols[col][1] != expected_pk:
                raise Conflict(f"Schema corruption: column {col} in coding_deliveries primary key mismatch")
            if expected_nn and deliv_cols[col][2] != 1:
                raise Conflict(f"Schema corruption: column {col} in coding_deliveries must be NOT NULL")
            if expected_dflt is not None and str(deliv_cols[col][3]) != expected_dflt:
                raise Conflict(f"Schema corruption: column {col} in coding_deliveries default mismatch")

        # 5. Validate coding_delivery_files structure (6 columns)
        file_cols = {
            r["name"]: (r["type"].upper(), r["pk"], r["notnull"], r["dflt_value"])
            for r in self.db.execute("PRAGMA table_info(coding_delivery_files)").fetchall()
        }
        expected_file_cols = [
            ("delivery", "TEXT", 1, 1, None),
            ("path", "TEXT", 2, 1, None),
            ("before_sha256", "TEXT", 0, 1, None),
            ("proposed_sha256", "TEXT", 0, 1, None),
            ("state", "TEXT", 0, 1, None),
            ("written_at", "REAL", 0, 0, None),
        ]
        if len(file_cols) != len(expected_file_cols):
            raise Conflict(f"Schema corruption: coding_delivery_files column count mismatch: expected {len(expected_file_cols)}, found {len(file_cols)}")

        for col, expected_type, expected_pk, expected_nn, expected_dflt in expected_file_cols:
            if col not in file_cols or file_cols[col][0] != expected_type:
                raise Conflict(f"Schema corruption: column {col} in coding_delivery_files missing or invalid type")
            if file_cols[col][1] != expected_pk:
                raise Conflict(f"Schema corruption: column {col} in coding_delivery_files primary key mismatch")
            if expected_nn and file_cols[col][2] != 1:
                raise Conflict(f"Schema corruption: column {col} in coding_delivery_files must be NOT NULL")

        # 6. Validate foreign keys
        deliv_fks = [
            (r["table"], r["from"], r["to"], (r["on_delete"] or "NO ACTION").upper())
            for r in self.db.execute("PRAGMA foreign_key_list(coding_deliveries)").fetchall()
        ]
        if not any(fk[0] == "projects" and fk[1] == "project" and fk[2] == "id" for fk in deliv_fks):
            raise Conflict("Schema corruption: coding_deliveries must reference projects(id)")
        if not any(fk[0] == "coding_proposals" and fk[1] == "proposal" and fk[2] == "id" for fk in deliv_fks):
            raise Conflict("Schema corruption: coding_deliveries must reference coding_proposals(id)")
        if not any(fk[0] == "coding_proposal_reviews" and fk[1] == "review" and fk[2] == "id" for fk in deliv_fks):
            raise Conflict("Schema corruption: coding_deliveries must reference coding_proposal_reviews(id)")
        if not any(fk[0] == "coding_tasks" and fk[1] == "task" and fk[2] == "id" for fk in deliv_fks):
            raise Conflict("Schema corruption: coding_deliveries must reference coding_tasks(id)")
        if not any(fk[0] == "coding_approvals" and fk[1] == "approval" and fk[2] == "id" for fk in deliv_fks):
            raise Conflict("Schema corruption: coding_deliveries must reference coding_approvals(id)")

        file_fks = [
            (r["table"], r["from"], r["to"], (r["on_delete"] or "NO ACTION").upper())
            for r in self.db.execute("PRAGMA foreign_key_list(coding_delivery_files)").fetchall()
        ]
        if not any(fk[0] == "coding_deliveries" and fk[1] == "delivery" and fk[2] == "id" for fk in file_fks):
            raise Conflict("Schema corruption: coding_delivery_files must reference coding_deliveries(id)")

        # 7. Validate indexes
        all_indexes = {
            r[0]
            for r in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        for req_idx in [
            "idx_coding_deliveries_task",
            "idx_coding_deliveries_proposal",
            "idx_coding_deliveries_project",
            "idx_coding_delivery_files_delivery",
        ]:
            if req_idx not in all_indexes:
                raise Conflict(f"Schema corruption: required index '{req_idx}' missing")

        idx_task_cols = [r["name"] for r in self.db.execute("PRAGMA index_info(idx_coding_deliveries_task)").fetchall()]
        if idx_task_cols != ["task"]:
            raise Conflict("Schema corruption: idx_coding_deliveries_task must index (task)")

        idx_prop_cols = [r["name"] for r in self.db.execute("PRAGMA index_info(idx_coding_deliveries_proposal)").fetchall()]
        if idx_prop_cols != ["proposal"]:
            raise Conflict("Schema corruption: idx_coding_deliveries_proposal must index (proposal)")

        idx_proj_cols = [r["name"] for r in self.db.execute("PRAGMA index_info(idx_coding_deliveries_project)").fetchall()]
        if idx_proj_cols != ["project"]:
            raise Conflict("Schema corruption: idx_coding_deliveries_project must index (project)")

        idx_file_cols = [r["name"] for r in self.db.execute("PRAGMA index_info(idx_coding_delivery_files_delivery)").fetchall()]
        if idx_file_cols != ["delivery"]:
            raise Conflict("Schema corruption: idx_coding_delivery_files_delivery must index (delivery)")

        # 8. Validate CHECK constraints on coding_deliveries and coding_delivery_files
        deliv_sql_row = self.db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='coding_deliveries'"
        ).fetchone()
        if not deliv_sql_row or not deliv_sql_row[0]:
            raise Conflict("Schema corruption: missing table definition for coding_deliveries")
        clean_deliv_sql = deliv_sql_row[0].replace(" ", "").replace("\n", "").upper()
        if "CHECK(LENGTH(DELIVERY_SHA256)=64)" not in clean_deliv_sql:
            raise Conflict("Schema corruption: coding_deliveries must enforce delivery_sha256 length CHECK constraint")
        if "CHECK(STATEIN('PREPARED','APPLYING','DELIVERED','BLOCKED_OR_PARTIAL','FAILED','CANCELLED'))" not in clean_deliv_sql:
            raise Conflict("Schema corruption: coding_deliveries must enforce state CHECK constraint")

        file_sql_row = self.db.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='coding_delivery_files'"
        ).fetchone()
        if not file_sql_row or not file_sql_row[0]:
            raise Conflict("Schema corruption: missing table definition for coding_delivery_files")
        clean_file_sql = file_sql_row[0].replace(" ", "").replace("\n", "").upper()
        if "CHECK(STATEIN('PENDING','BACKED_UP','WRITTEN','FAILED'))" not in clean_file_sql:
            raise Conflict("Schema corruption: coding_delivery_files must enforce state CHECK constraint")

    def _migrate_v10_to_v11(self) -> None:
        """Migrate a v10 database to v11 preserving all existing records within an atomic transaction."""
        # SQLite 12-step table rebuild requires PRAGMA foreign_keys = OFF before BEGIN transaction
        self.db.execute("PRAGMA foreign_keys = OFF")
        try:
            with self.transaction():
                # 1. Structural validation of existing v10 schema
                self._validate_schema_v10()

                # 2. Check if coding_tasks needs CHECK constraint migration (to include waiting_approval)
                task_sql_row = self.db.execute(
                    "SELECT sql FROM sqlite_master WHERE type='table' AND name='coding_tasks'"
                ).fetchone()
                if task_sql_row and task_sql_row[0]:
                    clean_sql = task_sql_row[0].replace(" ", "").replace("\n", "").upper()
                    if "WAITING_APPROVAL" not in clean_sql:
                        # Migrate coding_tasks table following SQLite official rebuild procedure
                        self.db.execute("""CREATE TABLE coding_tasks_v11_temp (
                            id TEXT PRIMARY KEY,
                            project TEXT NOT NULL REFERENCES projects(id),
                            conversation TEXT REFERENCES conversations(id),
                            action TEXT NOT NULL CHECK(action IN ('read', 'write', 'execute')),
                            resource TEXT NOT NULL,
                            payload TEXT NOT NULL,
                            digest TEXT NOT NULL CHECK(length(digest) = 64),
                            state TEXT NOT NULL CHECK(state IN ('queued', 'waiting_approval', 'running', 'succeeded', 'failed', 'cancelled', 'interrupted', 'cancellation_requested', 'cancellation_unconfirmed')),
                            lease_token TEXT,
                            lease_until REAL,
                            policy_version INTEGER NOT NULL DEFAULT 1,
                            evidence TEXT,
                            created REAL NOT NULL,
                            updated REAL NOT NULL
                        )""")
                        self.db.execute("INSERT INTO coding_tasks_v11_temp SELECT * FROM coding_tasks")
                        self.db.execute("DROP TABLE coding_tasks")
                        self.db.execute("ALTER TABLE coding_tasks_v11_temp RENAME TO coding_tasks")
                        self.db.execute("CREATE INDEX IF NOT EXISTS idx_coding_tasks_project ON coding_tasks(project)")
                        self.db.execute("CREATE INDEX IF NOT EXISTS idx_coding_tasks_recovery ON coding_tasks(project, state, lease_until)")
                        self.db.execute("CREATE INDEX IF NOT EXISTS idx_coding_tasks_conversation ON coding_tasks(conversation)")
                        self.db.execute("CREATE INDEX IF NOT EXISTS idx_coding_task_requests_task ON coding_task_requests(task)")

                # 3. Apply v11 schema migrations
                for statement in MIGRATION_V11:
                    self.db.execute(statement)

                # 4. Validate structural invariants of the migrated v11 schema
                self._validate_schema_v11()

                # 5. Advance user_version atomically as the final migration action
                self.db.execute("PRAGMA user_version = 11")
        finally:
            self.db.execute("PRAGMA foreign_keys = ON")

        fk_violations = self.db.execute("PRAGMA foreign_key_check").fetchall()
        if fk_violations:
            raise Conflict(f"Foreign key check failed after coding_tasks table rebuild: {fk_violations}")

    def close(self) -> None:
        """Close the underlying SQLite connection safely under lock."""
        if not self._closed:
            self._closed = True
            lock = getattr(self, "_lock", None)
            if lock is not None:
                with lock:
                    self.db.close()
            else:
                self.db.close()

    def __enter__(self) -> CodingStore:
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    @contextmanager
    def transaction(self):
        """Context manager for atomic transactions with nested savepoint support.

        Top-level transactions acquire an immediate write lock (BEGIN IMMEDIATE).
        Nested transactions use SQLite savepoints (SAVEPOINT store_<hex>).
        Thread safety is strictly guaranteed via self._lock RLock serialization.
        """
        self._ensure_open()
        lock = getattr(self, "_lock", None)
        if lock is None:
            self._lock = threading.RLock()
            lock = self._lock
        with lock:
            nested = self.db.in_transaction
            savepoint = "store_" + identifier()
            self.db.execute(f"SAVEPOINT {savepoint}" if nested else "BEGIN IMMEDIATE")
            try:
                yield
                self.db.execute(f"RELEASE {savepoint}" if nested else "COMMIT")
            except BaseException:
                if nested:
                    self.db.execute(f"ROLLBACK TO {savepoint}")
                    self.db.execute(f"RELEASE {savepoint}")
                else:
                    self.db.execute("ROLLBACK")
                raise

    # -------------------------------------------------------------------------
    # Internal Audit Events
    # -------------------------------------------------------------------------

    def _event(self, project: str, kind: str, subject: str) -> None:
        self.db.execute(
            "INSERT INTO events(project,kind,subject,at) VALUES(?,?,?,?)",
            (project, kind, subject, self.clock()),
        )

    def events(
        self, actor: str, project: str, after: int = 0, limit: int = 200
    ) -> list[dict[str, Any]]:
        self._ensure_open()
        self.verify_project_ownership(actor, project)
        rows = self.db.execute(
            "SELECT * FROM events WHERE project=? AND id>? ORDER BY id LIMIT ?",
            (project, after, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    # -------------------------------------------------------------------------
    # Project Contracts
    # -------------------------------------------------------------------------

    def create_project(self, actor: str, name: str, project_id: str | None = None) -> str:
        """Create a new project owned by actor.

        Returns the generated 32-character hexadecimal project_id.
        """
        self._ensure_open()
        if not actor or not isinstance(actor, str) or not actor.strip():
            raise ValueError("Actor required")
        if not name or not isinstance(name, str) or not name.strip():
            raise ValueError("Project name required")

        pid = project_id.strip() if (project_id and isinstance(project_id, str) and project_id.strip()) else identifier()
        with self.transaction():
            self.db.execute(
                "INSERT INTO projects VALUES(?,?,?,'read_only',1,'[]')",
                (pid, actor.strip(), name.strip()),
            )
            self._event(pid, "project.created", pid)
        return pid

    def verify_project_ownership(self, actor: str, project_id: str) -> dict[str, Any]:
        """Verify that actor is the authoritative owner of project_id.

        Raises Denied if the project does not exist or the actor is not the project owner.
        """
        self._ensure_open()
        if not actor or not project_id or not isinstance(project_id, str):
            raise Denied("Project unavailable for this actor")

        row = self.db.execute(
            "SELECT * FROM projects WHERE id=?", (project_id,)
        ).fetchone()
        if row is None:
            raise Denied("Project unavailable for this actor")

        if row["owner"] != actor:
            raise Denied("Project unavailable for this actor: Actor is not project owner")
        return dict(row)

    def verify_project_access(self, actor: str, project_id: str) -> dict[str, Any]:
        """Verify that actor is either the owner or an authorized collaborator on project_id.

        Raises Denied if the project does not exist or is inaccessible to this actor.
        """
        self._ensure_open()
        if not actor or not project_id or not isinstance(project_id, str):
            raise Denied("Project unavailable for this actor")

        row = self.db.execute(
            "SELECT * FROM projects WHERE id=?", (project_id,)
        ).fetchone()
        if row is None:
            raise Denied("Project unavailable for this actor")

        is_owner = row["owner"] == actor
        collabs = getattr(self, "_project_collaborators", {}).get(project_id, set())
        is_collab = actor in collabs
        if not is_owner and not is_collab:
            raise Denied("Project unavailable for this actor")
        return dict(row)

    def authorize_collaborator(self, owner_actor: str, project_id: str, collaborator_actor: str) -> None:
        """Authorize a collaborator on project_id. Strictly requires owner authority."""
        self._ensure_open()
        if not owner_actor or not collaborator_actor or not project_id:
            raise Denied("Owner actor, collaborator actor, and project ID required")
        self.verify_project_ownership(owner_actor, project_id)
        if not hasattr(self, "_project_collaborators"):
            self._project_collaborators = {}
        if project_id not in self._project_collaborators:
            self._project_collaborators[project_id] = set()
        self._project_collaborators[project_id].add(collaborator_actor)

    def revoke_collaborator(self, owner_actor: str, project_id: str, collaborator_actor: str) -> None:
        """Revoke collaborator access on project_id. Strictly requires owner authority."""
        self._ensure_open()
        if not owner_actor or not collaborator_actor or not project_id:
            raise Denied("Owner actor, collaborator actor, and project ID required")
        self.verify_project_ownership(owner_actor, project_id)
        if hasattr(self, "_project_collaborators") and project_id in self._project_collaborators:
            self._project_collaborators[project_id].discard(collaborator_actor)

    def is_authorized_actor(self, actor: str, project_id: str) -> bool:
        """Check if actor is either the owner or an authorized collaborator on project_id."""
        row = self.db.execute("SELECT owner FROM projects WHERE id=?", (project_id,)).fetchone()
        if row is None:
            return False
        if row["owner"] == actor:
            return True
        collabs = getattr(self, "_project_collaborators", {}).get(project_id, set())
        return actor in collabs

    # Alias matching legacy Core contract
    _owned = verify_project_ownership

    def get_project(self, actor: str, project_id: str) -> dict[str, Any]:
        """Retrieve project metadata if actor has access (owner or collaborator)."""
        return self.verify_project_access(actor, project_id)

    def set_policy(
        self,
        actor: str,
        project_id: str,
        mode: str,
        resources: Sequence[str],
        expected_version: int | None = None,
    ) -> None:
        """Update permission mode and resource allowlist with optimistic version check."""
        self._ensure_open()
        if mode not in {"read_only", "ask", "full"}:
            raise ValueError("Unknown permission mode")
        if not isinstance(resources, (list, tuple)) or not all(
            isinstance(x, str) and x for x in resources
        ):
            raise ValueError("Explicit resource IDs required")

        with self.transaction():
            policy = self.verify_project_ownership(actor, project_id)
            if policy["owner"] != actor:
                raise Denied("Only project owner can update policy")
            if expected_version is not None and (
                not isinstance(expected_version, int)
                or expected_version != policy["version"]
            ):
                raise Conflict("Policy changed; review before updating")

            serialized_resources = canonical_encode(sorted(set(resources)))
            self.db.execute(
                "UPDATE projects SET mode=?,resources=?,version=version+1 WHERE id=?",
                (mode, serialized_resources, project_id),
            )
            self._event(project_id, "policy.updated", project_id)

    def projects(self, actor: str) -> list[dict[str, Any]]:
        """List all projects owned by actor or where actor is an authorized collaborator."""
        self._ensure_open()
        if not actor or not isinstance(actor, str):
            return []
        rows = self.db.execute(
            "SELECT id,name,mode,version,resources FROM projects WHERE owner=? ORDER BY id",
            (actor,),
        ).fetchall()
        projects_dict = {r["id"]: dict(r) for r in rows}
        if hasattr(self, "_project_collaborators"):
            for pid, collabs in self._project_collaborators.items():
                if actor in collabs and pid not in projects_dict:
                    p_row = self.db.execute(
                        "SELECT id,name,mode,version,resources FROM projects WHERE id=?",
                        (pid,),
                    ).fetchone()
                    if p_row:
                        projects_dict[pid] = dict(p_row)
        return sorted(projects_dict.values(), key=lambda x: x["id"])

    list_projects = projects

    # -------------------------------------------------------------------------
    # Conversation Contracts
    # -------------------------------------------------------------------------

    def create_conversation(self, actor: str, project_id: str, conversation_id: str | None = None) -> str:
        """Create a new conversation bound to project_id.

        Returns the generated 32-character hexadecimal conversation_id.
        """
        self._ensure_open()
        cid = conversation_id.strip() if (conversation_id and isinstance(conversation_id, str) and conversation_id.strip()) else identifier()
        with self.transaction():
            self.verify_project_access(actor, project_id)
            self.db.execute(
                "INSERT INTO conversations VALUES(?,?)",
                (cid, project_id),
            )
            self._event(project_id, "conversation.created", cid)
        return cid

    def get_conversation(self, actor: str, conversation_id: str) -> dict[str, Any]:
        """Retrieve conversation if bound project is accessible to actor."""
        project_id = self.verify_conversation(actor, conversation_id)
        return {"id": conversation_id, "project": project_id}

    def verify_conversation(self, actor: str, conversation_id: str) -> str:
        """Verify conversation access and return bound project_id.

        Raises Denied if conversation is unknown or its project is inaccessible to actor.
        """
        self._ensure_open()
        if not conversation_id or not isinstance(conversation_id, str):
            raise Denied("Conversation unavailable")

        row = self.db.execute(
            "SELECT project FROM conversations WHERE id=?", (conversation_id,)
        ).fetchone()
        if row is None:
            raise Denied("Conversation unavailable")

        project_id = row["project"]
        self.verify_project_access(actor, project_id)
        return project_id

    # Aliases matching legacy Core contract
    conversation_project = verify_conversation
    _conversation = verify_conversation

    def conversations(self, actor: str, project_id: str) -> list[dict[str, Any]]:
        """List all conversations for an accessible project."""
        self._ensure_open()
        self.verify_project_access(actor, project_id)
        rows = self.db.execute(
            "SELECT id,project FROM conversations WHERE project=? ORDER BY id",
            (project_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    list_conversations = conversations

    # -------------------------------------------------------------------------
    # Message Contracts
    # -------------------------------------------------------------------------

    def append_message(
        self,
        actor: str,
        conversation_id: str,
        role: str,
        content: str,
        request_id: str,
    ) -> int:
        """Appends a message to conversation_id with request-level idempotency.

        If request_id was previously recorded with identical role and content,
        returns the existing message id.
        If request_id was previously recorded with different role or content,
        raises Conflict.
        """
        self._ensure_open()
        if role not in {"user", "assistant", "tool"}:
            raise ValueError(f"Invalid message role: {role}")
        if not isinstance(content, str):
            raise ValueError("Message content must be a string")
        if not request_id or not isinstance(request_id, str) or not request_id.strip():
            raise ValueError("Request ID required")

        with self.transaction():
            project_id = self.verify_conversation(actor, conversation_id)
            prior = self.db.execute(
                "SELECT * FROM messages WHERE conversation=? AND request_id=?",
                (conversation_id, request_id),
            ).fetchone()
            if prior:
                if prior["role"] != role or prior["content"] != content:
                    raise Conflict("Request ID reused with different message")
                return prior["id"]

            cursor = self.db.execute(
                "INSERT INTO messages(conversation,role,content,request_id) VALUES(?,?,?,?)",
                (conversation_id, role, content, request_id),
            )
            message_id = cursor.lastrowid
            self._event(project_id, "message.appended", str(message_id))
            return message_id

    def messages(
        self,
        actor: str,
        conversation_id: str,
        after: int = 0,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Retrieve bounded, ordered messages after a cursor ID."""
        self._ensure_open()
        self.verify_conversation(actor, conversation_id)
        if not isinstance(after, int) or after < 0:
            raise ValueError("after cursor must be non-negative integer")
        if not isinstance(limit, int) or limit < 1 or limit > 1000:
            raise ValueError("limit must be between 1 and 1000")

        rows = self.db.execute(
            "SELECT id,conversation,role,content,request_id FROM messages "
            "WHERE conversation=? AND id>? ORDER BY id LIMIT ?",
            (conversation_id, after, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_message(
        self, actor: str, conversation_id: str, message_id: int
    ) -> dict[str, Any]:
        """Retrieve a single message by ID within an authorized conversation."""
        self._ensure_open()
        self.verify_conversation(actor, conversation_id)
        row = self.db.execute(
            "SELECT id,conversation,role,content,request_id FROM messages "
            "WHERE conversation=? AND id=?",
            (conversation_id, message_id),
        ).fetchone()
        if row is None:
            raise Denied("Message unavailable")
        return dict(row)

    def get_message_by_request_id(
        self, actor: str, conversation_id: str, request_id: str
    ) -> dict[str, Any] | None:
        """Retrieve a message by its request_id within an authorized conversation, or None if not found."""
        self._ensure_open()
        self.verify_conversation(actor, conversation_id)
        if not request_id or not isinstance(request_id, str):
            return None
        row = self.db.execute(
            "SELECT id,conversation,role,content,request_id FROM messages "
            "WHERE conversation=? AND request_id=?",
            (conversation_id, request_id),
        ).fetchone()
        return dict(row) if row is not None else None

    # -------------------------------------------------------------------------
    # Workspace Domain Contracts (Workspaces & Idempotent Requests)
    # -------------------------------------------------------------------------

    def register_workspace(
        self,
        actor: str,
        project_id: str,
        directory: str,
        identity: str,
        request_id: str | None = None,
        digest: str | None = None,
    ) -> dict[str, Any]:
        """Register a workspace directory for a project with strict conflict and idempotency checks.

        Contract requirements:
        - Directory path must be validated and normalized (Contract A).
        - Actor must own the target project.
        - Directory must not be registered to another owner (raises Denied).
        - Directory must not be registered to another project (raises Conflict).
        - Existing project must not have another folder binding (raises Conflict).
        - If request_id is provided, enforces idempotency:
          * Reusing request_id with identical payload returns existing workspace.
          * Reusing request_id with different project/directory/identity raises Conflict.
        - If workspace already exists for this project, validates that directory and identity match.
        """
        self._ensure_open()
        if not actor or not isinstance(actor, str) or not actor.strip():
            raise Denied("Actor is required to register a workspace")
        if not project_id or not isinstance(project_id, str) or not project_id.strip():
            raise Conflict("Project ID is required to register a workspace")
        if not directory:
            raise Conflict("Directory path cannot be empty")
        if not identity or not isinstance(identity, str) or not identity.strip():
            raise Conflict("Directory identity is required to register a workspace")

        norm_dir = normalize_directory(directory)

        # Verify actor owns the target project (raises Denied if not)
        self.verify_project_ownership(actor, project_id)

        # Calculate request digest for idempotency tracking
        if digest is None:
            digest = canonical_checksum(
                {
                    "actor": actor,
                    "project": project_id,
                    "directory": norm_dir,
                    "identity": identity,
                }
            )

        with self.transaction():
            # 1. Check request idempotency if request_id is provided
            if request_id:
                if not isinstance(request_id, str) or not request_id.strip():
                    raise ValueError("Request ID must be non-empty string")
                req_row = self.db.execute(
                    "SELECT project, digest FROM coding_workspace_requests WHERE owner = ? AND request_id = ?",
                    (actor, request_id),
                ).fetchone()
                if req_row:
                    if req_row["digest"] != digest or req_row["project"] != project_id:
                        raise Conflict("Workspace request identity already used for another review")

                    # Request matches exactly: return the registered workspace
                    ws_row = self.db.execute(
                        "SELECT project, owner, directory, identity, created FROM coding_workspaces WHERE project = ?",
                        (project_id,),
                    ).fetchone()
                    if ws_row:
                        return dict(ws_row)

            # 2. Check if the directory is already registered to ANY project/owner
            existing_dir_ws = self.db.execute(
                "SELECT project, owner, directory, identity, created FROM coding_workspaces WHERE directory = ?",
                (norm_dir,),
            ).fetchone()
            if existing_dir_ws:
                if existing_dir_ws["owner"] != actor:
                    raise Denied("Directory is already registered to another owner")
                if existing_dir_ws["project"] != project_id:
                    raise Conflict("Directory is already registered to another project")

            # 3. Check if the project already has a registered workspace
            existing_proj_ws = self.db.execute(
                "SELECT project, owner, directory, identity, created FROM coding_workspaces WHERE project = ?",
                (project_id,),
            ).fetchone()
            if existing_proj_ws:
                if existing_proj_ws["directory"] != norm_dir:
                    raise Conflict("Existing project already has another folder binding; host review required")
                if existing_proj_ws["identity"] != identity:
                    raise Conflict("Registered directory identity changed; host review required")

                # Existing workspace matches exactly
                if request_id:
                    self.db.execute(
                        "INSERT OR REPLACE INTO coding_workspace_requests (owner, request_id, digest, project) VALUES (?, ?, ?, ?)",
                        (actor, request_id, digest, project_id),
                    )
                return dict(existing_proj_ws)

            # 4. Register new workspace
            now = self.clock()
            self.db.execute(
                "INSERT INTO coding_workspaces (project, owner, directory, identity, created) VALUES (?, ?, ?, ?, ?)",
                (project_id, actor, norm_dir, identity, now),
            )

            if request_id:
                self.db.execute(
                    "INSERT INTO coding_workspace_requests (owner, request_id, digest, project) VALUES (?, ?, ?, ?)",
                    (actor, request_id, digest, project_id),
                )

            self._event(project_id, "workspace.registered", project_id)
            return {
                "project": project_id,
                "owner": actor,
                "directory": norm_dir,
                "identity": identity,
                "created": now,
            }

    def get_workspace(self, actor: str, project_id: str) -> dict[str, Any]:
        """Retrieve workspace binding for a project, enforcing actor authorization."""
        self._ensure_open()
        self.verify_project_access(actor, project_id)
        row = self.db.execute(
            "SELECT project, owner, directory, identity, created FROM coding_workspaces WHERE project = ?",
            (project_id,),
        ).fetchone()

        if not row:
            raise Conflict(f"Workspace for project '{project_id}' not found")

        return dict(row)

    def get_workspace_by_directory(self, actor: str, directory: str) -> dict[str, Any]:
        """Retrieve workspace binding for a directory, enforcing actor authorization."""
        self._ensure_open()
        norm_dir = normalize_directory(directory)
        row = self.db.execute(
            "SELECT project, owner, directory, identity, created FROM coding_workspaces WHERE directory = ?",
            (norm_dir,),
        ).fetchone()

        if not row:
            raise Conflict("Workspace for directory not found")
        if row["owner"] != actor:
            raise Denied("Workspace unavailable for this actor")

        return dict(row)

    def resolve_workspace_project(self, actor: str, directory: str) -> str | None:
        """Resolve project ID from directory if registered and accessible, or return None."""
        try:
            ws = self.get_workspace_by_directory(actor, directory)
            return ws["project"]
        except (Conflict, Denied):
            return None

    # -------------------------------------------------------------------------
    # Chat Metadata Domain Contracts (Schema Version 3)
    # -------------------------------------------------------------------------

    def get_chat(self, actor: str, conversation_id: str) -> dict[str, Any]:
        """Retrieve chat presentation metadata with actor ownership verification."""
        self._ensure_open()
        self.verify_conversation(actor, conversation_id)
        row = self.db.execute(
            "SELECT c.id, cm.title, COALESCE(cm.pinned, 0) AS pinned, "
            "COALESCE(cm.archived, 0) AS archived, COALESCE(cm.revision, 0) AS revision, "
            "(SELECT COUNT(*) FROM messages WHERE conversation=c.id) AS message_count, "
            "(SELECT substr(content, 1, 512) FROM messages WHERE conversation=c.id AND role='user' ORDER BY id LIMIT 1) AS automatic_title "
            "FROM conversations c LEFT JOIN coding_chat_metadata cm ON cm.conversation=c.id "
            "WHERE c.id=?",
            (conversation_id,),
        ).fetchone()
        if not row:
            raise Denied("Chat unavailable")

        auto_title = normalize_chat_title(row["automatic_title"] or "")
        resolved_title = row["title"] or auto_title or "New chat"
        return {
            "id": row["id"],
            "title": resolved_title,
            "custom_title": row["title"] is not None,
            "pinned": bool(row["pinned"]),
            "archived": bool(row["archived"]),
            "revision": row["revision"],
            "message_count": row["message_count"],
        }

    def list_chats(
        self,
        actor: str,
        project_id: str,
        search: str = "",
        archived: bool = False,
        limit: int = 50,
    ) -> dict[str, Any]:
        """List chat metadata for an authorized project with filtering and ordering."""
        self._ensure_open()
        if (
            not isinstance(search, str)
            or len(search) > 120
            or type(archived) is not bool
            or type(limit) is not int
            or not 1 <= limit <= 100
        ):
            raise ValueError("Bounded chat search required")

        self.verify_project_access(actor, project_id)

        rows = self.db.execute(
            "SELECT c.id FROM conversations c LEFT JOIN coding_chat_metadata cm ON cm.conversation=c.id "
            "WHERE c.project=? AND COALESCE(cm.archived,0)=? "
            "ORDER BY COALESCE(cm.pinned,0) DESC,MAX("
            "COALESCE((SELECT MAX(e.id) FROM events e WHERE e.project=c.project AND e.kind='conversation.created' AND e.subject=c.id),0),"
            "COALESCE((SELECT MAX(e.id) FROM events e JOIN messages m ON e.subject=CAST(m.id AS TEXT) WHERE e.project=c.project AND e.kind='message.appended' AND m.conversation=c.id),0)) DESC,c.rowid DESC",
            (project_id, int(archived)),
        ).fetchall()

        matches = []
        needle = search.strip().casefold()
        for row in rows:
            chat = self.get_chat(actor, row["id"])
            if needle in chat["title"].casefold():
                matches.append(chat)
                if len(matches) > limit:
                    break

        return {
            "project_id": project_id,
            "chats": matches[:limit],
            "has_more": len(matches) > limit,
        }

    def update_chat_metadata(
        self,
        actor: str,
        conversation_id: str,
        request_id: str,
        expected_revision: int,
        **changes: Any,
    ) -> dict[str, Any]:
        """Update chat metadata with revision comparison and request idempotency."""
        self._ensure_open()
        if (
            not isinstance(request_id, str)
            or not 1 <= len(request_id) <= 128
            or type(expected_revision) is not int
            or not 0 <= expected_revision <= 9007199254740991
            or not changes
            or not set(changes) <= {"title", "pinned", "archived"}
        ):
            raise ValueError("Invalid chat update")

        if "title" in changes and changes["title"] is not None:
            value = changes["title"]
            if (
                not isinstance(value, str)
                or not 1 <= len(value) <= 120
                or not value.strip()
                or any(unicodedata.category(char).startswith("C") for char in value)
            ):
                raise ValueError("Invalid chat title")
            changes["title"] = normalize_chat_title(value)

        for key in ("pinned", "archived"):
            if key in changes and type(changes[key]) is not bool:
                raise ValueError("Invalid chat flag")

        payload = canonical_encode([expected_revision, changes])
        digest = canonical_checksum(payload)

        with self.transaction():
            project_id = self.verify_conversation(actor, conversation_id)
            prior = self.db.execute(
                "SELECT digest, result FROM coding_chat_requests WHERE conversation=? AND request_id=?",
                (conversation_id, request_id),
            ).fetchone()
            if prior:
                if prior["digest"] != digest:
                    raise Conflict("Chat request identity reused")
                return json.loads(prior["result"])

            current = self.get_chat(actor, conversation_id)
            if current["revision"] != expected_revision:
                raise Conflict("Chat changed; refresh before editing")

            stored = self.db.execute(
                "SELECT title FROM coding_chat_metadata WHERE conversation=?",
                (conversation_id,),
            ).fetchone()
            values = dict(
                title=stored["title"] if stored else None,
                pinned=current["pinned"],
                archived=current["archived"],
            )
            values.update(changes)

            self.db.execute(
                "INSERT INTO coding_chat_metadata(conversation,title,pinned,archived,revision,updated) "
                "VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(conversation) DO UPDATE SET "
                "title=excluded.title,pinned=excluded.pinned,archived=excluded.archived,revision=excluded.revision,updated=excluded.updated",
                (
                    conversation_id,
                    values["title"],
                    int(values["pinned"]),
                    int(values["archived"]),
                    expected_revision + 1,
                    self.clock(),
                ),
            )

            result = self.get_chat(actor, conversation_id)
            self.db.execute(
                "INSERT INTO coding_chat_requests(conversation,request_id,digest,result) VALUES(?,?,?,?)",
                (conversation_id, request_id, digest, canonical_encode(result)),
            )
            self._event(project_id, "coding.chat_updated", conversation_id)
            return result

    def get_chat_info(
        self, actor: str, project_id: str, conversation_id: str
    ) -> dict[str, Any]:
        """Retrieve chat presentation metadata verifying both project and conversation access."""
        self._ensure_open()
        self.verify_project_access(actor, project_id)
        if self.verify_conversation(actor, conversation_id) != project_id:
            raise Denied("Chat outside project")
        return {"project_id": project_id, "chat": self.get_chat(actor, conversation_id)}

    # -------------------------------------------------------------------------
    # Model Turn Persistence Methods (Schema v4 & v5)
    # -------------------------------------------------------------------------

    def _validate_context_attachment_references(
        self,
        conversation_id: str,
        context: dict[str, Any],
    ) -> None:
        """Validate declared attachment references in model turn context inside caller's write transaction.

        Enforces:
        - Clean pass for contexts without attachment references (or empty attachments list).
        - Fail-closed on malformed declared attachment reference structures.
        - Every referenced attachment must exist in chat_attachments.
        - Every referenced attachment must belong to conversation_id.
        - Every referenced attachment must have state='ready'.
        - Atomic validation: any invalid reference rejects the entire operation.
        """
        if not isinstance(context, dict):
            raise ValueError("Context must be a dict")
        project_context = context.get("project_context")
        if project_context is None or not isinstance(project_context, dict):
            return
        if "attachments" not in project_context:
            return
        attachments = project_context["attachments"]
        if not isinstance(attachments, list):
            raise ValueError("Malformed attachment reference context: attachments must be a list")

        declared_ids: list[str] = []
        for item in attachments:
            if item is None or isinstance(item, (int, float, bool)):
                raise ValueError("Malformed attachment reference in context: item must be string ID or dict")
            if isinstance(item, str):
                att_id = item
            elif isinstance(item, dict):
                att_id = item.get("id")
                if att_id is None or not isinstance(att_id, str):
                    raise ValueError("Malformed attachment reference in context: object missing valid string 'id'")
            else:
                raise ValueError("Malformed attachment reference in context: unsupported item structure")

            if not ID_PATTERN.fullmatch(att_id):
                raise ValueError(f"Invalid attachment ID format in context: '{att_id}'")
            declared_ids.append(att_id)

        if not declared_ids:
            return

        # Validate existence, conversation ownership, and ready state for all referenced IDs
        for att_id in declared_ids:
            row = self.db.execute(
                "SELECT conversation_id, state FROM chat_attachments WHERE attachment_id = ?",
                (att_id,),
            ).fetchone()
            if row is None:
                raise Conflict(f"Referenced attachment '{att_id}' does not exist")
            if row["conversation_id"] != conversation_id:
                raise Denied("Referenced attachment belongs to a different conversation")
            if row["state"] != "ready":
                raise Conflict(f"Referenced attachment '{att_id}' is not ready (state='{row['state']}')")

    def create_model_turn(
        self,
        actor: str,
        conversation_id: str,
        content: str,
        mode: str,
        provider: str,
        model: str,
        request_id: str,
        digest: str,
        context: dict[str, Any],
        user_message: int | None = None,
    ) -> str:
        """Create a new model turn in 'planned' state after validating ownership and arguments.

        Enforces:
        - Mode validation: must be 'chat' or 'plan'
        - Non-empty strings for provider, model, request_id, digest
        - String content and dict context
        - Conversation ownership verification
        - User-message relationship: either references an existing valid user message
          in the same conversation with role='user', or creates one atomically
        - Request-level idempotency: identical replay (matching digest, provider, model,
          mode, content, user_message) returns existing turn ID without duplicate creation
        - Conflicting request ID reuse raises Conflict
        - Active-turn uniqueness: only one planned/generating turn per conversation
        - Event 'model_turn.created' emitted
        """
        self._ensure_open()
        if mode not in {"chat", "plan"}:
            raise ValueError(f"Invalid mode: {mode}")
        for param, name in [
            (provider, "provider"),
            (model, "model"),
            (request_id, "request_id"),
            (digest, "digest"),
        ]:
            if not isinstance(param, str) or not param.strip():
                raise ValueError(f"Invalid non-empty string for {name}")
        if not isinstance(content, str):
            raise ValueError("Invalid message content")
        if not isinstance(context, dict):
            raise ValueError("Context must be a dict")
        if user_message is not None and (type(user_message) is not int or user_message <= 0):
            raise ValueError("Invalid user_message: positive integer required")

        with self.transaction():
            project_id = self.verify_conversation(actor, conversation_id)

            # Idempotency barrier
            prior = self.db.execute(
                """SELECT t.id, t.digest, t.provider, t.model, t.mode, t.user_message, m.content
                   FROM model_turns t
                   JOIN messages m ON m.id = t.user_message
                   WHERE t.conversation=? AND t.request_id=?""",
                (conversation_id, request_id),
            ).fetchone()
            if prior:
                if (
                    prior["digest"] != digest
                    or prior["provider"] != provider
                    or prior["model"] != model
                    or prior["mode"] != mode
                    or (user_message is not None and prior["user_message"] != user_message)
                    or (user_message is None and prior["content"] != content)
                ):
                    raise Conflict("Request ID reused with different parameters")
                return prior["id"]

            # Active-turn uniqueness barrier
            active = self.db.execute(
                "SELECT id FROM model_turns WHERE conversation=? AND state IN ('planned', 'generating')",
                (conversation_id,),
            ).fetchone()
            if active:
                raise Conflict("Active turn already exists for conversation")

            # Validate declared attachment references before initiating messages or turn insertion
            self._validate_context_attachment_references(conversation_id, context)

            turn_id = identifier()

            # Initiating user message reference integrity
            if user_message is not None:
                msg_row = self.db.execute(
                    "SELECT conversation, role, content FROM messages WHERE id=?",
                    (user_message,),
                ).fetchone()
                if msg_row is None:
                    raise Conflict("Initiating message does not exist")
                if msg_row["conversation"] != conversation_id:
                    raise Conflict("Initiating message belongs to a different conversation")
                if msg_row["role"] != "user":
                    raise Conflict(f"Initiating message must have role 'user', found '{msg_row['role']}'")
                if content and msg_row["content"] != content:
                    raise Conflict("Initiating message content mismatch")
                user_msg_id = user_message
            else:
                user_msg_id = self.append_message(
                    actor, conversation_id, "user", content, f"model-user:{turn_id}"
                )

            serialized_context = canonical_encode(context)
            created_at = self.clock()

            self.db.execute(
                """INSERT INTO model_turns(
                    id, conversation, project, request_id, digest,
                    provider, model, mode, state, context,
                    response, usage, error, user_message, assistant_message, created
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'planned', ?, NULL, NULL, NULL, ?, NULL, ?)""",
                (
                    turn_id,
                    conversation_id,
                    project_id,
                    request_id,
                    digest,
                    provider,
                    model,
                    mode,
                    serialized_context,
                    user_msg_id,
                    created_at,
                ),
            )
            self._event(project_id, "model_turn.created", turn_id)
            return turn_id

    def get_model_turn(self, actor: str, turn_id: str) -> dict[str, Any]:
        """Retrieve model turn by ID, verifying caller ownership of the parent conversation."""
        self._ensure_open()
        row = self.db.execute(
            "SELECT * FROM model_turns WHERE id=?", (turn_id,)
        ).fetchone()
        if row is None:
            raise Denied("Turn unavailable")
        self.verify_conversation(actor, row["conversation"])
        if row["state"] not in VALID_STATES:
            raise Conflict(f"Corrupted model turn: invalid state '{row['state']}'")
        if row["mode"] not in VALID_MODES:
            raise Conflict(f"Corrupted model turn: invalid mode '{row['mode']}'")
        data = dict(row)
        for key in ("context", "response", "usage"):
            data[key] = json.loads(data[key]) if data[key] is not None else None
        data["context_sha256"] = canonical_checksum(data["context"])
        return data

    def model_turn(self, actor: str, turn_id: str) -> dict[str, Any]:
        """Backward-compatible alias for get_model_turn matching legacy Core."""
        return self.get_model_turn(actor, turn_id)

    def list_model_turns(
        self, actor: str, conversation_id: str, limit: int = 100
    ) -> list[dict[str, Any]]:
        """List model turns for a conversation in reverse chronological order."""
        self._ensure_open()
        self.verify_conversation(actor, conversation_id)
        rows = self.db.execute(
            "SELECT id, request_id, provider, model, mode, state, error, created, user_message, assistant_message "
            "FROM model_turns WHERE conversation=? ORDER BY rowid DESC LIMIT ?",
            (conversation_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def model_turns(self, actor: str, conversation_id: str) -> list[dict[str, Any]]:
        """Backward-compatible alias for list_model_turns matching legacy Core."""
        return self.list_model_turns(actor, conversation_id)

    def start_model_turn(self, actor: str, turn_id: str) -> dict[str, Any]:
        """Transition a turn from 'planned' to 'generating' state."""
        self._ensure_open()
        with self.transaction():
            data = self.get_model_turn(actor, turn_id)
            if data["state"] == "generating":
                return data
            if data["state"] != "planned":
                raise Conflict(f"Turn is in '{data['state']}' state; cannot start")

            res = self.db.execute(
                "UPDATE model_turns SET state='generating' WHERE id=? AND state='planned'",
                (turn_id,),
            )
            if res.rowcount == 0:
                raise Conflict("Turn transitioned out of planned state")

            self._event(data["project"], "model_turn.generating", turn_id)
            return self.get_model_turn(actor, turn_id)

    def complete_model_turn(
        self,
        actor: str,
        turn_id: str,
        reply: str,
        response_payload: dict[str, Any] | None = None,
        usage: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Complete a model turn, appending the assistant response message and recording usage.

        Late callback protection:
        If turn is interrupted or failed, this method fails closed:
        no assistant message is appended, no event is emitted, and Conflict is raised.

        Idempotency:
        If turn is already completed and identical reply is replayed, returns existing
        turn idempotently without duplicate message or event.
        """
        self._ensure_open()
        if not isinstance(reply, str) or not reply:
            raise ValueError("Invalid reply: non-empty string required")
        resp_obj = response_payload if isinstance(response_payload, dict) else {"reply": reply}
        safe_usage = None
        if usage is not None:
            safe_usage = canonical_encode(validate_usage(usage))

        with self.transaction():
            data = self.get_model_turn(actor, turn_id)
            if data["state"] == "completed":
                stored_reply = data["response"].get("reply") if isinstance(data["response"], dict) else data["response"]
                if stored_reply == reply and (response_payload is None or data["response"] == resp_obj):
                    return data
                raise Conflict("Turn already completed with different response")

            if data["state"] != "generating":
                raise Conflict(f"Turn is in '{data['state']}' state; cannot complete")

            # Append assistant message
            assistant_msg_id = self.append_message(
                actor, data["conversation"], "assistant", reply, f"model-assistant:{turn_id}"
            )

            res = self.db.execute(
                "UPDATE model_turns SET state='completed', response=?, usage=?, assistant_message=? WHERE id=? AND state='generating'",
                (canonical_encode(resp_obj), safe_usage, assistant_msg_id, turn_id),
            )
            if res.rowcount == 0:
                raise Conflict("Turn transitioned out of generating state during completion")

            self._event(data["project"], "model_turn.completed", turn_id)
            return self.get_model_turn(actor, turn_id)

    def fail_model_turn(
        self,
        actor: str,
        turn_id: str,
        error_code: str,
        usage: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Transition a turn to 'failed' state with sanitized error classification.

        Never records raw exception details or secrets in the persistent record.
        Idempotent on repeated failures with matching error code.
        """
        self._ensure_open()
        safe_code = sanitize_failure_code(error_code)
        safe_usage = None
        if usage is not None:
            safe_usage = canonical_encode(validate_usage(usage))

        with self.transaction():
            data = self.get_model_turn(actor, turn_id)
            if data["state"] == "failed":
                if data["error"] == safe_code:
                    return data
                raise Conflict("Turn already failed with different error")

            if data["state"] not in ("planned", "generating"):
                raise Conflict(f"Turn is in '{data['state']}' state; cannot fail")

            res = self.db.execute(
                "UPDATE model_turns SET state='failed', error=?, usage=? WHERE id=? AND state IN ('planned', 'generating')",
                (safe_code, safe_usage, turn_id),
            )
            if res.rowcount == 0:
                raise Conflict("Turn transitioned to terminal state")

            self._event(data["project"], "model_turn.failed", turn_id)
            return self.get_model_turn(actor, turn_id)

    def interrupt_model_turn(self, actor: str, turn_id: str) -> dict[str, Any]:
        """Interrupt an active turn, moving it to 'interrupted' state."""
        self._ensure_open()
        with self.transaction():
            data = self.get_model_turn(actor, turn_id)
            if not self.db.execute(
                "UPDATE model_turns SET state='interrupted' WHERE id=? AND state IN ('planned', 'generating')",
                (turn_id,),
            ).rowcount:
                raise Conflict("Turn is terminal")
            self._event(data["project"], "model_turn.interrupted", turn_id)
            return self.get_model_turn(actor, turn_id)

    def update_model_turn_context(
        self, actor: str, turn_id: str, context: dict[str, Any]
    ) -> None:
        """Update turn context while in 'planned' state before generation starts."""
        self._ensure_open()
        if not isinstance(context, dict):
            raise ValueError("Context must be a dict")
        with self.transaction():
            data = self.get_model_turn(actor, turn_id)
            if data["state"] != "planned":
                raise Conflict("Turn context can only be updated in planned state")
            self._validate_context_attachment_references(data["conversation"], context)
            self.db.execute(
                "UPDATE model_turns SET context=? WHERE id=? AND state='planned'",
                (canonical_encode(context), turn_id),
            )

    def update_model_turn_usage(
        self, actor: str, turn_id: str, usage: dict[str, Any]
    ) -> dict[str, Any]:
        """Update token usage observations on generating or interrupted turns."""
        self._ensure_open()
        validated = validate_usage(usage)
        with self.transaction():
            data = self.get_model_turn(actor, turn_id)
            if data["state"] not in ("generating", "interrupted"):
                raise Conflict("Cannot update usage; turn must be in generating or interrupted state")
            res = self.db.execute(
                "UPDATE model_turns SET usage=? WHERE id=? AND conversation=? AND state IN ('generating', 'interrupted')",
                (canonical_encode(validated), turn_id, data["conversation"]),
            )
            if res.rowcount == 0:
                raise Conflict("Cannot update usage; turn must be in generating or interrupted state")
            return self.get_model_turn(actor, turn_id)

    # --- Attachment Metadata Methods (Schema v5) ---

    def reserve_attachment(
        self,
        actor: str,
        conversation_id: str,
        original_name: str,
        size_bytes: int,
        sha256: str,
        request_id: str,
    ) -> dict[str, Any]:
        """Reserve a new attachment metadata record with request-level idempotency and conversation quota enforcement.

        Begins in 'uploading' state with 0 received bytes. Pure metadata operation; does not create physical files.
        """
        self._ensure_open()
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("Actor required")
        if not isinstance(conversation_id, str) or not ID_PATTERN.fullmatch(conversation_id):
            raise ValueError("Invalid conversation ID")
        if not isinstance(original_name, str) or not 1 <= len(original_name) <= 160:
            raise ValueError("Invalid attachment name")
        if any(ord(c) < 32 or c in '\\/:<>"|?*' for c in original_name) or original_name.endswith((" ", ".")) or original_name.startswith("."):
            raise ValueError("Invalid attachment name")
        base_name = original_name.split(".")[0].upper()
        if base_name in RESERVED_NAMES:
            raise ValueError("Invalid attachment name")
        if type(size_bytes) is not int or not 1 <= size_bytes <= ATTACHMENT_MAX_BYTES:
            raise ValueError("Invalid attachment size")
        if not isinstance(sha256, str) or not HASH_PATTERN.fullmatch(sha256):
            raise ValueError("Invalid attachment sha256")
        if not isinstance(request_id, str) or not ID_PATTERN.fullmatch(request_id):
            raise ValueError("Invalid attachment request_id")

        with self.transaction():
            project = self.verify_conversation(actor, conversation_id)
            prior = self.db.execute(
                "SELECT * FROM chat_attachments WHERE conversation_id = ? AND request_id = ?",
                (conversation_id, request_id),
            ).fetchone()
            if prior:
                if (prior["original_name"], prior["size_bytes"], prior["sha256"]) != (original_name, size_bytes, sha256):
                    raise Conflict("Attachment request changed")
                return {
                    "attachment_id": prior["attachment_id"],
                    "original_name": prior["original_name"],
                    "size_bytes": prior["size_bytes"],
                    "sha256": prior["sha256"],
                    "received_bytes": prior["received_bytes"],
                    "state": prior["state"],
                }

            # Enforce conversation-level quota inside write transaction to prevent race conditions
            used_row = self.db.execute(
                "SELECT coalesce(sum(size_bytes), 0) FROM chat_attachments WHERE conversation_id = ? AND state != 'removed'",
                (conversation_id,),
            ).fetchone()
            used = used_row[0] if used_row else 0
            if used + size_bytes > ATTACHMENT_CONVERSATION_QUOTA:
                raise ValueError("Conversation attachment quota exceeded")

            attachment_id = identifier()
            created_at = self.clock()
            self.db.execute(
                "INSERT INTO chat_attachments ("
                "attachment_id, conversation_id, original_name, size_bytes, "
                "sha256, received_bytes, state, request_id, created_at"
                ") VALUES (?, ?, ?, ?, ?, 0, 'uploading', ?, ?)",
                (
                    attachment_id,
                    conversation_id,
                    original_name,
                    size_bytes,
                    sha256,
                    request_id,
                    created_at,
                ),
            )
            self._event(project, "attachment.created", attachment_id)
            return {
                "attachment_id": attachment_id,
                "original_name": original_name,
                "size_bytes": size_bytes,
                "sha256": sha256,
                "received_bytes": 0,
                "state": "uploading",
            }

    begin_attachment = reserve_attachment

    def get_attachment(
        self,
        actor: str,
        conversation_id: str,
        attachment_id: str,
    ) -> dict[str, Any]:
        """Retrieve attachment metadata enforcing conversation ownership."""
        self._ensure_open()
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("Actor required")
        if not isinstance(conversation_id, str) or not ID_PATTERN.fullmatch(conversation_id):
            raise ValueError("Invalid conversation ID")
        if not isinstance(attachment_id, str) or not ID_PATTERN.fullmatch(attachment_id):
            raise ValueError("Invalid attachment ID")

        self.verify_conversation(actor, conversation_id)
        row = self.db.execute(
            "SELECT * FROM chat_attachments WHERE attachment_id = ? AND conversation_id = ?",
            (attachment_id, conversation_id),
        ).fetchone()
        if row is None:
            raise Denied("Attachment unavailable")
        return {
            "attachment_id": row["attachment_id"],
            "original_name": row["original_name"],
            "size_bytes": row["size_bytes"],
            "sha256": row["sha256"],
            "received_bytes": row["received_bytes"],
            "state": row["state"],
        }

    def list_attachments(
        self,
        actor: str,
        conversation_id: str,
        before: int = 0,
        limit: int = 20,
    ) -> dict[str, Any]:
        """List non-removed attachments for conversation with cursor pagination and reference status."""
        self._ensure_open()
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("Actor required")
        if not isinstance(conversation_id, str) or not ID_PATTERN.fullmatch(conversation_id):
            raise ValueError("Invalid conversation ID")
        if type(before) is not int or not 0 <= before <= 9007199254740991 or type(limit) is not int or not 1 <= limit <= 50:
            raise ValueError("Invalid attachment page")

        self.verify_conversation(actor, conversation_id)
        rows = self.db.execute(
            "SELECT rowid AS cursor, * FROM chat_attachments "
            "WHERE conversation_id = ? AND state != 'removed' AND (? = 0 OR rowid < ?) "
            "ORDER BY rowid DESC LIMIT ?",
            (conversation_id, before, before, limit + 1),
        ).fetchall()
        items = []
        for row in rows[:limit]:
            item = {
                "attachment_id": row["attachment_id"],
                "original_name": row["original_name"],
                "size_bytes": row["size_bytes"],
                "sha256": row["sha256"],
                "received_bytes": row["received_bytes"],
                "state": row["state"],
                "referenced": self.is_attachment_referenced(conversation_id, row["attachment_id"]),
            }
            items.append(item)
        more = len(rows) > limit
        return {
            "items": items,
            "has_more": more,
            "next_before": rows[limit - 1]["cursor"] if more else 0,
        }

    def record_attachment_progress(
        self,
        actor: str,
        conversation_id: str,
        attachment_id: str,
        received_bytes: int,
        state: str | None = None,
        *,
        verified: bool = False,
    ) -> dict[str, Any]:
        """Record verified byte progress and explicit state transitions.

        Transition to 'ready' requires verified=True (asserting trusted physical file verification).
        """
        self._ensure_open()
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("Actor required")
        if not isinstance(conversation_id, str) or not ID_PATTERN.fullmatch(conversation_id):
            raise ValueError("Invalid conversation ID")
        if not isinstance(attachment_id, str) or not ID_PATTERN.fullmatch(attachment_id):
            raise ValueError("Invalid attachment ID")

        with self.transaction():
            project = self.verify_conversation(actor, conversation_id)
            row = self.db.execute(
                "SELECT * FROM chat_attachments WHERE attachment_id = ? AND conversation_id = ?",
                (attachment_id, conversation_id),
            ).fetchone()
            if row is None:
                raise Denied("Attachment unavailable")
            if row["state"] == "failed":
                if state == "failed" and received_bytes == row["received_bytes"]:
                    return {
                        "attachment_id": row["attachment_id"],
                        "original_name": row["original_name"],
                        "size_bytes": row["size_bytes"],
                        "sha256": row["sha256"],
                        "received_bytes": row["received_bytes"],
                        "state": row["state"],
                    }
                raise Conflict("Attachment cannot accept data")
            if row["state"] == "removed":
                raise Conflict("Attachment cannot accept data")

            # Validate received_bytes
            if type(received_bytes) is not int or received_bytes < 0 or received_bytes > row["size_bytes"]:
                raise Conflict("Attachment offset changed")
            if received_bytes < row["received_bytes"]:
                raise Conflict("Attachment offset changed")

            if row["state"] == "ready":
                if (state is None or state == "ready") and received_bytes == row["received_bytes"]:
                    return {
                        "attachment_id": row["attachment_id"],
                        "original_name": row["original_name"],
                        "size_bytes": row["size_bytes"],
                        "sha256": row["sha256"],
                        "received_bytes": row["received_bytes"],
                        "state": row["state"],
                    }
                raise Conflict("Attachment already complete")

            target_state = state or "uploading"
            if target_state not in VALID_ATTACHMENT_STATES:
                raise Conflict(f"Invalid attachment state: {target_state}")

            if target_state == "ready":
                if received_bytes != row["size_bytes"]:
                    raise Conflict("Cannot mark attachment ready before receiving all bytes")
                if not verified:
                    raise Conflict("Attachment ready transition requires verified physical content from storage coordinator")
            elif target_state == "removed":
                raise Conflict("Cannot transition to removed via record_attachment_progress; use mark_attachment_removed")

            self.db.execute(
                "UPDATE chat_attachments SET received_bytes = ?, state = ? WHERE attachment_id = ?",
                (received_bytes, target_state, attachment_id),
            )
            if target_state != row["state"]:
                self._event(project, f"attachment.{target_state}", attachment_id)

            return {
                "attachment_id": row["attachment_id"],
                "original_name": row["original_name"],
                "size_bytes": row["size_bytes"],
                "sha256": row["sha256"],
                "received_bytes": received_bytes,
                "state": target_state,
            }

    def is_attachment_referenced(
        self,
        conversation_id: str,
        attachment_id: str,
    ) -> bool:
        """Check whether an attachment is referenced in saved model turn context within the conversation.

        Fails closed (returns True) if context JSON is corrupted or inspection fails.
        """
        self._ensure_open()
        try:
            ref_row = self.db.execute(
                "SELECT 1 FROM model_turns t, json_each(t.context, '$.project_context.attachments') a "
                "WHERE t.conversation = ? AND ("
                "(a.type = 'object' AND json_extract(a.value, '$.id') = ?) OR "
                "(a.type = 'text' AND a.value = ?)"
                ") LIMIT 1",
                (conversation_id, attachment_id, attachment_id),
            ).fetchone()
            return ref_row is not None
        except Exception:
            # Fail closed: treat as referenced to prevent deletion if inspection fails
            return True

    def mark_attachment_removed(
        self,
        actor: str,
        conversation_id: str,
        attachment_id: str,
    ) -> dict[str, Any]:
        """Mark attachment metadata as removed (tombstone) if not referenced in saved chat history.

        Pure metadata operation; physical file unlinking is managed separately.
        """
        self._ensure_open()
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("Actor required")
        if not isinstance(conversation_id, str) or not ID_PATTERN.fullmatch(conversation_id):
            raise ValueError("Invalid conversation ID")
        if not isinstance(attachment_id, str) or not ID_PATTERN.fullmatch(attachment_id):
            raise ValueError("Invalid attachment ID")

        with self.transaction():
            project = self.verify_conversation(actor, conversation_id)
            row = self.db.execute(
                "SELECT * FROM chat_attachments WHERE attachment_id = ? AND conversation_id = ?",
                (attachment_id, conversation_id),
            ).fetchone()
            if row is None:
                raise Denied("Attachment unavailable")
            if row["state"] == "removed":
                return {
                    "attachment_id": row["attachment_id"],
                    "original_name": row["original_name"],
                    "size_bytes": row["size_bytes"],
                    "sha256": row["sha256"],
                    "received_bytes": row["received_bytes"],
                    "state": "removed",
                }

            if self.is_attachment_referenced(conversation_id, attachment_id):
                raise Conflict("Attachment belongs to saved chat history")

            self.db.execute(
                "UPDATE chat_attachments SET state = 'removed' WHERE attachment_id = ?",
                (attachment_id,),
            )
            self._event(project, "attachment.removed", attachment_id)
            return {
                "attachment_id": row["attachment_id"],
                "original_name": row["original_name"],
                "size_bytes": row["size_bytes"],
                "sha256": row["sha256"],
                "received_bytes": row["received_bytes"],
                "state": "removed",
            }

    def recent_attachment_references(
        self,
        actor: str,
        conversation_id: str,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        """Retrieve recent ready attachments referenced in saved model turns for prompt prefetch."""
        self._ensure_open()
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("Actor required")
        if not isinstance(conversation_id, str) or not ID_PATTERN.fullmatch(conversation_id):
            raise ValueError("Invalid conversation ID")
        if type(limit) is not int or not 1 <= limit <= 20:
            raise ValueError("Invalid limit")

        self.verify_conversation(actor, conversation_id)
        try:
            rows = self.db.execute(
                "SELECT DISTINCT a.* FROM chat_attachments a "
                "JOIN model_turns t ON t.conversation = a.conversation_id "
                "JOIN json_each(t.context, '$.project_context.attachments') j ON ("
                "(j.type = 'object' AND json_extract(j.value, '$.id') = a.attachment_id) OR "
                "(j.type = 'text' AND j.value = a.attachment_id)"
                ") "
                "WHERE a.conversation_id = ? AND a.state = 'ready' "
                "ORDER BY a.created_at DESC LIMIT ?",
                (conversation_id, limit),
            ).fetchall()
            return [
                {
                    "id": r["attachment_id"],
                    "name": r["original_name"],
                    "size_bytes": r["size_bytes"],
                    "sha256": r["sha256"],
                    "path": "attachment:" + r["attachment_id"],
                }
                for r in rows
            ]
        except Exception:
            return []

    def get_stale_unreferenced_attachments(
        self,
        actor: str,
        conversation_id: str,
        before_timestamp: float,
    ) -> list[dict[str, Any]]:
        """Query stale unreferenced attachments in uploading/failed/removed states for cleanup review."""
        self._ensure_open()
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("Actor required")
        if not isinstance(conversation_id, str) or not ID_PATTERN.fullmatch(conversation_id):
            raise ValueError("Invalid conversation ID")
        if type(before_timestamp) not in (int, float) or before_timestamp < 0:
            raise ValueError("Invalid before timestamp")

        self.verify_conversation(actor, conversation_id)
        rows = self.db.execute(
            "SELECT * FROM chat_attachments "
            "WHERE conversation_id = ? AND state IN ('uploading', 'failed', 'removed') "
            "AND created_at <= ? ORDER BY attachment_id",
            (conversation_id, before_timestamp),
        ).fetchall()
        eligible = []
        for r in rows:
            if not self.is_attachment_referenced(conversation_id, r["attachment_id"]):
                eligible.append({
                    "attachment_id": r["attachment_id"],
                    "original_name": r["original_name"],
                    "size_bytes": r["size_bytes"],
                    "sha256": r["sha256"],
                    "received_bytes": r["received_bytes"],
                    "state": r["state"],
                    "created_at": r["created_at"],
                })
        return eligible

    # -------------------------------------------------------------------------
    # Goal Run Persistence Domain Methods (Schema v6 / C-04D-B)
    # -------------------------------------------------------------------------

    def create_goal_run(
        self,
        actor: str,
        project_id: str,
        resource: str,
        plan: Sequence[dict[str, Any]] | str,
        request_id: str | None = None,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        """Create a durable coding goal run inside an atomic transaction.

        Enforces project ownership, optional conversation binding validation,
        active-resource uniqueness, and request-idempotency.
        """
        self._ensure_open()
        if not actor or not isinstance(actor, str):
            raise Denied("Actor required")
        if not project_id or not isinstance(project_id, str):
            raise Denied("Project unavailable for this actor")

        self.verify_project_ownership(actor, project_id)

        if conversation_id is not None:
            bound_project = self.verify_conversation(actor, conversation_id)
            if bound_project != project_id:
                raise Denied("Conversation belongs to a different project")

        if not resource or not isinstance(resource, str) or len(resource) > 512:
            raise Conflict("Invalid coding run resource")

        if isinstance(plan, str):
            try:
                parsed_plan = json.loads(plan)
                if not isinstance(parsed_plan, (list, dict)):
                    raise ValueError("Plan must be a JSON array or object")
                plan_str = json.dumps(parsed_plan, sort_keys=True)
            except Exception as e:
                raise Conflict(f"Invalid plan JSON: {e}")
        elif isinstance(plan, (list, dict)):
            try:
                plan_str = json.dumps(plan, sort_keys=True)
            except Exception as e:
                raise Conflict(f"Invalid plan object: {e}")
        else:
            raise Conflict("Plan must be a valid JSON string or list/dict structure")

        if len(plan_str) > 1000000:
            raise Conflict("Plan exceeds maximum allowed size")

        if request_id is not None:
            if not isinstance(request_id, str) or not request_id or len(request_id) > 256:
                raise Conflict("Invalid request ID")

        run_id = identifier()

        with self.transaction():
            if request_id is not None:
                existing = self.db.execute(
                    "SELECT * FROM coding_runs WHERE project = ? AND request_id = ?",
                    (project_id, request_id),
                ).fetchone()
                if existing is not None:
                    if existing["plan"] != plan_str or existing["resource"] != resource:
                        raise Conflict("Run request ID reused with changed plan or resource")
                    if existing["owner"] != actor:
                        raise Denied("Run request ID belongs to a different owner")
                    # Idempotent replay: return existing run without duplicate events
                    return self.get_goal_run(actor, existing["id"])

            active_row = self.db.execute(
                "SELECT 1 FROM coding_runs WHERE project = ? AND resource = ? "
                "AND state NOT IN ('failed', 'ready_for_review', 'cancelled')",
                (project_id, resource),
            ).fetchone()
            if active_row is not None:
                raise Conflict("Resource already has an active coding run")

            self.db.execute(
                "INSERT INTO coding_runs (id, project, resource, plan, owner, state, position, task, results, request_id) "
                "VALUES (?, ?, ?, ?, ?, 'planned', 0, NULL, '[]', ?)",
                (run_id, project_id, resource, plan_str, actor, request_id),
            )
            self._event(project_id, "coding_run.created", run_id)

        return self.get_goal_run(actor, run_id)

    def get_goal_run(self, actor: str, run_id: str) -> dict[str, Any]:
        """Retrieve goal run by ID verifying caller authorization."""
        self._ensure_open()
        if not actor or not isinstance(actor, str):
            raise Denied("Actor required")
        if not run_id or not isinstance(run_id, str):
            raise Conflict("Coding run unavailable")

        row = self.db.execute("SELECT * FROM coding_runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            raise Conflict("Coding run unavailable")

        self.verify_project_ownership(actor, row["project"])

        result = dict(row)
        try:
            result["steps"] = json.loads(result["plan"])
        except Exception:
            result["steps"] = []
        try:
            result["results"] = json.loads(result["results"])
        except Exception:
            result["results"] = []
        return result

    def list_goal_runs(self, actor: str, project_id: str, limit: int = 100) -> list[dict[str, Any]]:
        """List goal runs for an owned project, newest first."""
        self._ensure_open()
        if not actor or not isinstance(actor, str):
            raise Denied("Actor required")
        self.verify_project_ownership(actor, project_id)

        if not isinstance(limit, int) or limit < 1:
            limit = 100
        limit = min(limit, 500)

        rows = self.db.execute(
            "SELECT id, project, resource, owner, state, position, task, request_id "
            "FROM coding_runs WHERE project = ? ORDER BY rowid DESC LIMIT ?",
            (project_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_active_goal_run(self, actor: str, project_id: str, resource: str) -> dict[str, Any] | None:
        """Retrieve active goal run on resource, if any."""
        self._ensure_open()
        if not actor or not isinstance(actor, str):
            raise Denied("Actor required")
        self.verify_project_ownership(actor, project_id)

        row = self.db.execute(
            "SELECT * FROM coding_runs WHERE project = ? AND resource = ? "
            "AND state NOT IN ('failed', 'ready_for_review', 'cancelled')",
            (project_id, resource),
        ).fetchone()
        if row is None:
            return None

        result = dict(row)
        try:
            result["steps"] = json.loads(result["plan"])
        except Exception:
            result["steps"] = []
        try:
            result["results"] = json.loads(result["results"])
        except Exception:
            result["results"] = []
        return result

    def transition_goal_run(
        self,
        actor: str,
        run_id: str,
        target_state: str,
        expected_state: str | None = None,
        position: int | None = None,
        task_id: str | None = None,
        results: list[dict[str, Any]] | str | None = None,
    ) -> dict[str, Any]:
        """Atomically transition goal run state and update progress/results."""
        self._ensure_open()
        if not actor or not isinstance(actor, str):
            raise Denied("Actor required")
        if not run_id or not isinstance(run_id, str):
            raise Conflict("Coding run unavailable")
        if target_state not in VALID_GOAL_RUN_STATES:
            raise Conflict(f"Invalid goal run target state: {target_state}")

        if position is not None:
            if type(position) is not int or position < 0:
                raise Conflict("Position must be a non-negative integer")

        results_str: str | None = None
        if results is not None:
            if isinstance(results, str):
                try:
                    parsed = json.loads(results)
                    if not isinstance(parsed, list):
                        raise ValueError("Results must be a JSON array")
                    results_str = results
                except Exception as e:
                    raise Conflict(f"Invalid results JSON: {e}")
            elif isinstance(results, list):
                try:
                    results_str = json.dumps(results, sort_keys=True)
                except Exception as e:
                    raise Conflict(f"Invalid results list: {e}")
            else:
                raise Conflict("Results must be a valid JSON array or list")

        with self.transaction():
            row = self.db.execute("SELECT * FROM coding_runs WHERE id = ?", (run_id,)).fetchone()
            if row is None:
                raise Conflict("Coding run unavailable")

            self.verify_project_ownership(actor, row["project"])

            current_state = row["state"]

            # Terminal state immutability / resurrection prevention
            if current_state in TERMINAL_GOAL_RUN_STATES:
                if target_state == current_state:
                    return self.get_goal_run(actor, run_id)
                raise Conflict(
                    f"Coding run is terminal (state='{current_state}'); cannot transition to '{target_state}'"
                )

            if expected_state is not None and current_state != expected_state:
                raise Conflict(f"Expected state '{expected_state}', but current state is '{current_state}'")

            # Validate state transitions
            if current_state == "cancellation_requested" and target_state != "cancelled":
                raise Conflict("Run is cancellation_requested; can only transition to 'cancelled'")

            allowed_transitions = {
                "planned": {"waiting_approval", "running", "blocked", "cancellation_requested", "cancelled", "failed"},
                "waiting_approval": {"running", "blocked", "cancellation_requested", "cancelled", "failed"},
                "running": {"planned", "ready_for_review", "waiting_approval", "blocked", "failed", "cancellation_requested", "cancelled"},
                "blocked": {"planned", "running", "waiting_approval", "failed", "cancellation_requested", "cancelled"},
                "cancellation_requested": {"cancelled"},
            }

            if target_state != current_state and target_state not in allowed_transitions.get(current_state, set()):
                raise Conflict(f"Invalid state transition from '{current_state}' to '{target_state}'")

            new_position = position if position is not None else row["position"]
            new_task = task_id if task_id is not None else (None if target_state in TERMINAL_GOAL_RUN_STATES else row["task"])
            new_results = results_str if results_str is not None else row["results"]

            self.db.execute(
                "UPDATE coding_runs SET state = ?, position = ?, task = ?, results = ? WHERE id = ?",
                (target_state, new_position, new_task, new_results, run_id),
            )

            if target_state != current_state:
                self._event(row["project"], f"coding_run.{target_state}", run_id)

        return self.get_goal_run(actor, run_id)

    def cancel_goal_run(self, actor: str, run_id: str) -> dict[str, Any]:
        """Cancel an active goal run.

        Transitions to 'cancellation_requested' if a sub-task is actively running,
        or 'cancelled' otherwise. Rejects terminal runs.
        """
        self._ensure_open()
        current = self.get_goal_run(actor, run_id)
        if current["state"] in TERMINAL_GOAL_RUN_STATES:
            raise Conflict("Coding run already terminal")

        target = "cancellation_requested" if (current["state"] == "running" and current["task"]) else "cancelled"
        return self.transition_goal_run(actor, run_id, target_state=target)

    # -------------------------------------------------------------------------
    # Code Proposal Domain Methods (Schema v7, SKYRA-C-04E-B)
    # -------------------------------------------------------------------------

    def create_code_proposal(
        self,
        actor: str,
        conversation_id: str,
        turn_id: str,
        path: str,
        source_sha256: str,
        proposed_sha256: str,
        before: str,
        after: str,
        line_ending: str = "LF",
        start_line: int = 1,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        """Create a durable, cryptographic code proposal bound to a model turn."""
        self._ensure_open()

        # 1. Validate caller ownership of conversation and resolve project
        project_id = self.verify_conversation(actor, conversation_id)

        # 2. Validate turn_id format and provenance
        if not isinstance(turn_id, str) or not ID_PATTERN.fullmatch(turn_id):
            raise Conflict("Invalid turn identity format")

        turn_row = self.db.execute(
            "SELECT conversation, project, state FROM model_turns WHERE id = ?",
            (turn_id,),
        ).fetchone()
        if turn_row is None:
            raise Denied("Turn unavailable")
        if turn_row["conversation"] != conversation_id:
            raise Conflict("Turn does not belong to conversation")
        if turn_row["project"] != project_id:
            raise Conflict("Turn does not belong to project")
        if turn_row["state"] not in ("planned", "generating", "completed"):
            raise Conflict(f"Turn state '{turn_row['state']}' is ineligible for proposals")

        # 3. Validate relative file path
        if not isinstance(path, str) or not path.strip() or len(path) > 512:
            raise Conflict("Invalid proposal path")
        norm_path = path.replace("\\", "/")
        if ".." in norm_path.split("/") or norm_path.startswith("/"):
            raise Conflict("Path traversal or absolute path rejected in proposal")

        # 4. Validate source and proposed SHA-256 hashes
        if not isinstance(source_sha256, str) or not HASH_PATTERN.fullmatch(source_sha256):
            raise Conflict("Invalid source SHA-256 hash")
        if not isinstance(proposed_sha256, str) or not HASH_PATTERN.fullmatch(proposed_sha256):
            raise Conflict("Invalid proposed SHA-256 hash")

        # 5. Validate text replacements
        if not isinstance(before, str) or not before:
            raise Conflict("Proposal 'before' text cannot be empty")
        if len(before) > 4000 or "\r" in before or "\0" in before:
            raise Conflict("Proposal 'before' text exceeds limit or contains invalid characters")
        if not isinstance(after, str):
            raise Conflict("Proposal 'after' text must be a string")
        if len(after) > 4000 or "\r" in after or "\0" in after:
            raise Conflict("Proposal 'after' text exceeds limit or contains invalid characters")
        if before == after:
            raise Conflict("Proposal replacement text cannot be identical to target text")

        # 6. Validate line ending and start line
        if line_ending not in VALID_LINE_ENDINGS:
            raise Conflict(f"Invalid line ending: {line_ending}")
        if not isinstance(start_line, int) or start_line < 1:
            raise Conflict("Start line must be positive integer")

        # 7. Validate optional request_id
        if request_id is not None:
            if not isinstance(request_id, str) or not request_id.strip() or len(request_id) > 128:
                raise Conflict("Invalid request ID")
            request_id = request_id.strip()

        # 8. Compute canonical identity and proposal_id
        identity = {
            "after": after,
            "before": before,
            "path": path,
            "proposed_sha256": proposed_sha256,
            "source_sha256": source_sha256,
            "turn_id": turn_id,
        }
        proposal_id = canonical_checksum(identity)[:32]
        now = self.clock()

        with self.transaction():
            # Check request-level idempotency if request_id is provided
            if request_id:
                req_row = self.db.execute(
                    "SELECT * FROM coding_proposals WHERE conversation = ? AND request_id = ?",
                    (conversation_id, request_id),
                ).fetchone()
                if req_row is not None:
                    if req_row["id"] != proposal_id:
                        raise Conflict("Mismatched proposal request digest")
                    return self._format_proposal(req_row)

            # Check primary key deduplication
            existing_row = self.db.execute(
                "SELECT * FROM coding_proposals WHERE id = ?",
                (proposal_id,),
            ).fetchone()
            if existing_row is not None:
                # If existing record matches, handle idempotently
                if request_id and existing_row["request_id"] is not None and existing_row["request_id"] != request_id:
                    raise Conflict("Proposal already registered under different request_id")
                return self._format_proposal(existing_row)

            # Insert the durable proposal record
            self.db.execute(
                """INSERT INTO coding_proposals (
                    id, project, conversation, turn_id, path,
                    source_sha256, proposed_sha256, before, after,
                    line_ending, start_line, state, request_id, created
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'proposed', ?, ?)""",
                (
                    proposal_id,
                    project_id,
                    conversation_id,
                    turn_id,
                    path,
                    source_sha256,
                    proposed_sha256,
                    before,
                    after,
                    line_ending,
                    start_line,
                    request_id,
                    now,
                ),
            )

            # Emit durable event
            self._event(project_id, "coding.proposal_created", proposal_id)

            inserted_row = self.db.execute(
                "SELECT * FROM coding_proposals WHERE id = ?", (proposal_id,)
            ).fetchone()
            return self._format_proposal(inserted_row)

    def get_code_proposal(
        self,
        actor: str,
        conversation_id: str,
        proposal_id: str,
    ) -> dict[str, Any] | None:
        """Retrieve code proposal by ID, verifying caller ownership and conversation scope."""
        self._ensure_open()
        project_id = self.verify_conversation(actor, conversation_id)

        if not isinstance(proposal_id, str) or not ID_PATTERN.fullmatch(proposal_id):
            return None

        row = self.db.execute(
            "SELECT * FROM coding_proposals WHERE id = ? AND conversation = ?",
            (proposal_id, conversation_id),
        ).fetchone()
        if row is None:
            # Check for cross-conversation or cross-project probe
            other = self.db.execute(
                "SELECT conversation, project FROM coding_proposals WHERE id = ?",
                (proposal_id,),
            ).fetchone()
            if other is not None:
                raise Denied("Proposal does not belong to conversation")
            return None

        return self._format_proposal(row)

    def list_code_proposals(
        self,
        actor: str,
        conversation_id: str,
        turn_id: str | None = None,
        state: str | None = None,
        path: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """List proposals in a conversation with optional turn_id, state, and path filters."""
        self._ensure_open()
        project_id = self.verify_conversation(actor, conversation_id)

        query = "SELECT * FROM coding_proposals WHERE conversation = ?"
        params: list[Any] = [conversation_id]

        if turn_id is not None:
            if not isinstance(turn_id, str) or not ID_PATTERN.fullmatch(turn_id):
                raise Conflict("Invalid turn identity format")
            query += " AND turn_id = ?"
            params.append(turn_id)

        if state is not None:
            if state not in VALID_PROPOSAL_STATES:
                raise Conflict(f"Invalid proposal state filter: {state}")
            query += " AND state = ?"
            params.append(state)

        if path is not None:
            if not isinstance(path, str) or not path.strip():
                raise Conflict("Invalid proposal path filter")
            query += " AND path = ?"
            params.append(path.strip().replace("\\", "/"))

        query += " ORDER BY created ASC, rowid ASC LIMIT ?"
        params.append(max(1, min(limit, 500)))

        rows = self.db.execute(query, tuple(params)).fetchall()
        return [self._format_proposal(r) for r in rows]

    def withdraw_code_proposal(
        self,
        actor: str,
        conversation_id: str,
        proposal_id: str,
    ) -> dict[str, Any]:
        """Withdraw a proposed code proposal, preserving audit history."""
        self._ensure_open()
        project_id = self.verify_conversation(actor, conversation_id)

        if not isinstance(proposal_id, str) or not ID_PATTERN.fullmatch(proposal_id):
            raise Conflict("Invalid proposal identity")

        with self.transaction():
            row = self.db.execute(
                "SELECT * FROM coding_proposals WHERE id = ? AND conversation = ?",
                (proposal_id, conversation_id),
            ).fetchone()
            if row is None:
                other = self.db.execute(
                    "SELECT conversation FROM coding_proposals WHERE id = ?",
                    (proposal_id,),
                ).fetchone()
                if other is not None:
                    raise Denied("Proposal does not belong to conversation")
                raise Conflict("Proposal unavailable")

            if row["state"] == "withdrawn":
                return self._format_proposal(row)

            if row["state"] == "superseded":
                raise Conflict("Superseded proposal cannot be withdrawn")

            self.db.execute(
                "UPDATE coding_proposals SET state = 'withdrawn' WHERE id = ?",
                (proposal_id,),
            )
            self._event(project_id, "coding.proposal_withdrawn", proposal_id)

            updated = self.db.execute(
                "SELECT * FROM coding_proposals WHERE id = ?", (proposal_id,)
            ).fetchone()
            return self._format_proposal(updated)

    def supersede_code_proposal(
        self,
        actor: str,
        conversation_id: str,
        proposal_id: str,
        superseded_by_id: str,
    ) -> dict[str, Any]:
        """Mark a code proposal as superseded by a subsequent proposal."""
        self._ensure_open()
        project_id = self.verify_conversation(actor, conversation_id)

        if not isinstance(proposal_id, str) or not ID_PATTERN.fullmatch(proposal_id):
            raise Conflict("Invalid proposal identity")
        if not isinstance(superseded_by_id, str) or not ID_PATTERN.fullmatch(superseded_by_id):
            raise Conflict("Invalid superseding proposal identity")
        if proposal_id == superseded_by_id:
            raise Conflict("Proposal cannot supersede itself")

        with self.transaction():
            target_row = self.db.execute(
                "SELECT * FROM coding_proposals WHERE id = ? AND conversation = ?",
                (proposal_id, conversation_id),
            ).fetchone()
            if target_row is None:
                other = self.db.execute(
                    "SELECT conversation FROM coding_proposals WHERE id = ?",
                    (proposal_id,),
                ).fetchone()
                if other is not None:
                    raise Denied("Proposal does not belong to conversation")
                raise Conflict("Target proposal unavailable")

            superseding_row = self.db.execute(
                "SELECT * FROM coding_proposals WHERE id = ? AND conversation = ?",
                (superseded_by_id, conversation_id),
            ).fetchone()
            if superseding_row is None:
                other = self.db.execute(
                    "SELECT conversation FROM coding_proposals WHERE id = ?",
                    (superseded_by_id,),
                ).fetchone()
                if other is not None:
                    raise Denied("Proposal does not belong to conversation")
                raise Conflict("Superseding proposal unavailable")

            # Validate same-project, same-conversation, and same-file invariants
            if target_row["project"] != superseding_row["project"]:
                raise Conflict("Cross-project supersession prohibited")
            if target_row["conversation"] != superseding_row["conversation"]:
                raise Conflict("Cross-conversation supersession prohibited")
            if target_row["path"] != superseding_row["path"]:
                raise Conflict("Superseding proposal must target the same file path")

            # Validate superseding proposal is active (in 'proposed' state)
            if superseding_row["state"] != "proposed":
                raise Conflict(f"Superseding proposal must be in 'proposed' state; found '{superseding_row['state']}'")

            # Validate target proposal state
            if target_row["state"] == "withdrawn":
                raise Conflict("Withdrawn proposal cannot be superseded")

            if target_row["state"] == "superseded":
                # Check if it was already superseded by the exact same successor (idempotent replay)
                # or a different successor (competing / conflicting supersession)
                ev_rows = self.db.execute(
                    "SELECT subject FROM events WHERE project = ? AND kind = 'coding.proposal_superseded' ORDER BY id DESC",
                    (project_id,),
                ).fetchall()
                prior_successor = None
                for ev in ev_rows:
                    try:
                        payload = json.loads(ev["subject"])
                        if payload.get("proposal_id") == proposal_id:
                            prior_successor = payload.get("superseded_by")
                            break
                    except Exception:
                        continue

                if prior_successor == superseded_by_id:
                    return self._format_proposal(target_row)
                raise Conflict("Proposal already superseded by another proposal")

            self.db.execute(
                "UPDATE coding_proposals SET state = 'superseded' WHERE id = ?",
                (proposal_id,),
            )
            event_payload = canonical_encode({
                "proposal_id": proposal_id,
                "superseded_by": superseded_by_id,
            })
            self._event(project_id, "coding.proposal_superseded", event_payload)

            updated = self.db.execute(
                "SELECT * FROM coding_proposals WHERE id = ?", (proposal_id,)
            ).fetchone()
            return self._format_proposal(updated)

    def _format_proposal(self, row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
        # Enforce on-read cryptographic checksum integrity against direct row tampering
        identity = {
            "after": row["after"],
            "before": row["before"],
            "path": row["path"],
            "proposed_sha256": row["proposed_sha256"],
            "source_sha256": row["source_sha256"],
            "turn_id": row["turn_id"],
        }
        expected_id = canonical_checksum(identity)[:32]
        if row["id"] != expected_id:
            raise Conflict("Persisted proposal integrity violation: content hash mismatch")

        return {
            "id": row["id"],
            "proposal_id": row["id"],
            "project": row["project"],
            "conversation": row["conversation"],
            "turn_id": row["turn_id"],
            "path": row["path"],
            "source_sha256": row["source_sha256"],
            "proposed_sha256": row["proposed_sha256"],
            "before": row["before"],
            "after": row["after"],
            "line_ending": row["line_ending"],
            "start_line": row["start_line"],
            "state": row["state"],
            "request_id": row["request_id"],
            "created": row["created"],
        }

    # -------------------------------------------------------------------------
    # Proposal Review Management (Schema v8)
    # -------------------------------------------------------------------------

    def create_proposal_review(
        self,
        actor: str,
        conversation_id: str,
        proposal_id: str,
        reviewer: str,
        role: str,
        request_id: str,
        review_sha256: str,
        plan: dict[str, Any] | str,
        state: str = "approved",
    ) -> dict[str, Any]:
        """Record an independent proposal review record in Schema v8 under strict controller authority.

        Idempotent on (conversation_id, request_id).
        """
        self._ensure_open()
        if not isinstance(actor, str) or not actor:
            raise Denied("Actor required")
        if not isinstance(conversation_id, str) or not ID_PATTERN.match(conversation_id):
            raise Denied("Invalid conversation identifier")
        if not isinstance(proposal_id, str) or not ID_PATTERN.match(proposal_id):
            raise Conflict("Invalid proposal identifier")
        if not isinstance(reviewer, str) or not reviewer.strip():
            raise Denied("Reviewer required")
        if role not in VALID_REVIEWER_ROLES:
            raise Denied(f"Invalid reviewer role: {role}; must be one of {sorted(VALID_REVIEWER_ROLES)}")
        if not isinstance(request_id, str) or not request_id.strip() or len(request_id) > 128:
            raise Conflict("Invalid request identifier")
        if not isinstance(review_sha256, str) or not HASH_PATTERN.match(review_sha256):
            raise Conflict("Invalid review SHA-256 digest")
        if state not in VALID_INITIAL_REVIEW_STATES:
            raise Conflict(f"Invalid initial review state: {state}; must be one of {sorted(VALID_INITIAL_REVIEW_STATES)}")

        # Serialize / validate plan
        if isinstance(plan, dict):
            plan_str = canonical_encode(plan)
            plan_dict = plan
        elif isinstance(plan, str):
            if len(plan.encode("utf-8")) > 65536:
                raise Conflict("Plan exceeds maximum allowed size")
            try:
                plan_dict = json.loads(plan)
                if not isinstance(plan_dict, dict):
                    raise ValueError
                plan_str = canonical_encode(plan_dict)
            except Exception:
                raise Conflict("Plan must be a valid JSON object")
        else:
            raise Conflict("Plan must be a dictionary or JSON string")

        if len(plan_str.encode("utf-8")) > 65536:
            raise Conflict("Canonical plan exceeds maximum allowed size of 64KB")

        with self.transaction():
            # 1. Authorize actor via project ownership or controller verification
            project_id = self.conversation_project(actor, conversation_id)

            # Validate reviewer identity consistency with caller
            # In controller role: actor must match reviewer or have project ownership
            # In goal_verification_policy role: caller must be authorized on project
            if role == "controller" and reviewer != actor:
                # If actor is not reviewer, verify whether actor owns project
                self.verify_project_ownership(actor, project_id)

            # 2. Check idempotency on (conversation, request_id)
            existing_by_req = self.db.execute(
                "SELECT * FROM coding_proposal_reviews WHERE conversation = ? AND request_id = ?",
                (conversation_id, request_id),
            ).fetchone()
            if existing_by_req is not None:
                # Replay verification across all material inputs
                if (
                    existing_by_req["proposal_id"] != proposal_id
                    or existing_by_req["review_sha256"] != review_sha256
                    or existing_by_req["reviewer"] != reviewer
                    or existing_by_req["role"] != role
                    or existing_by_req["plan"] != plan_str
                    or existing_by_req["state"] != state
                ):
                    raise Conflict("Idempotency conflict: request_id already used with different review parameters")
                return self._format_proposal_review(existing_by_req)

            # 3. Retrieve and validate target proposal
            prop_row = self.db.execute(
                "SELECT * FROM coding_proposals WHERE id = ? AND conversation = ?",
                (proposal_id, conversation_id),
            ).fetchone()
            if prop_row is None:
                other_prop = self.db.execute(
                    "SELECT conversation FROM coding_proposals WHERE id = ?", (proposal_id,)
                ).fetchone()
                if other_prop is not None:
                    raise Denied("Proposal belongs to another conversation")
                raise Conflict("Proposal unavailable")

            # Cross-record project consistency
            if prop_row["project"] != project_id:
                raise Conflict("Proposal project mismatch")

            # Validate proposal integrity on read
            _ = self._format_proposal(prop_row)

            # Check proposal lifecycle state
            if prop_row["state"] == "withdrawn":
                raise Conflict("Cannot review withdrawn proposal")
            if prop_row["state"] == "superseded":
                raise Conflict("Cannot review superseded proposal")
            if prop_row["state"] != "proposed":
                raise Conflict(f"Proposal is in invalid state for review: {prop_row['state']}")

            # 4. Validate turn reference & cross-record consistency
            turn_id = prop_row["turn_id"]
            turn_row = self.db.execute(
                "SELECT * FROM model_turns WHERE id = ? AND conversation = ?",
                (turn_id, conversation_id),
            ).fetchone()
            if turn_row is None:
                raise Conflict("Associated model turn unavailable")
            if turn_row["project"] != project_id:
                raise Conflict("Associated model turn project mismatch")
            if turn_row["state"] != "completed":
                raise Conflict(f"Cannot review proposal from turn in state '{turn_row['state']}'; turn must be 'completed'")

            # 5. Insert review record
            review_id = identifier()
            created_at = time.time()
            self.db.execute(
                """INSERT INTO coding_proposal_reviews(
                    id, project, conversation, proposal_id, turn_id,
                    reviewer, role, request_id, review_sha256, plan, state, created
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    review_id,
                    project_id,
                    conversation_id,
                    proposal_id,
                    turn_id,
                    reviewer,
                    role,
                    request_id,
                    review_sha256,
                    plan_str,
                    state,
                    created_at,
                ),
            )

            # 6. Audit event
            event_payload = canonical_encode({
                "review_id": review_id,
                "proposal_id": proposal_id,
                "turn_id": turn_id,
                "reviewer": reviewer,
                "role": role,
                "state": state,
                "review_sha256": review_sha256,
            })
            self._event(project_id, "coding.proposal_reviewed", event_payload)

            inserted = self.db.execute(
                "SELECT * FROM coding_proposal_reviews WHERE id = ?", (review_id,)
            ).fetchone()
            return self._format_proposal_review(inserted)

    def get_proposal_review(
        self, actor: str, conversation_id: str, review_id: str
    ) -> dict[str, Any]:
        """Retrieve a proposal review by id with scoped authorization."""
        self._ensure_open()
        if not isinstance(actor, str) or not actor:
            raise Denied("Actor required")
        if not isinstance(conversation_id, str) or not ID_PATTERN.match(conversation_id):
            raise Denied("Invalid conversation identifier")
        if not isinstance(review_id, str) or not ID_PATTERN.match(review_id):
            raise Conflict("Invalid review identifier")

        # Verify conversation access
        self.conversation_project(actor, conversation_id)

        row = self.db.execute(
            "SELECT * FROM coding_proposal_reviews WHERE id = ? AND conversation = ?",
            (review_id, conversation_id),
        ).fetchone()
        if row is None:
            other = self.db.execute(
                "SELECT conversation FROM coding_proposal_reviews WHERE id = ?", (review_id,)
            ).fetchone()
            if other is not None:
                raise Denied("Proposal review belongs to another conversation")
            raise Conflict("Proposal review unavailable")

        return self._format_proposal_review(row)

    def list_proposal_reviews(
        self,
        actor: str,
        conversation_id: str,
        proposal_id: str | None = None,
        state: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """List proposal reviews for a conversation with optional filters."""
        self._ensure_open()
        if not isinstance(actor, str) or not actor:
            raise Denied("Actor required")
        if not isinstance(conversation_id, str) or not ID_PATTERN.match(conversation_id):
            raise Denied("Invalid conversation identifier")

        self.conversation_project(actor, conversation_id)

        query = "SELECT * FROM coding_proposal_reviews WHERE conversation = ?"
        params: list[Any] = [conversation_id]

        if proposal_id is not None:
            if not isinstance(proposal_id, str) or not ID_PATTERN.match(proposal_id):
                raise Conflict("Invalid proposal identifier filter")
            query += " AND proposal_id = ?"
            params.append(proposal_id)

        if state is not None:
            if state not in VALID_REVIEW_STATES:
                raise Conflict(f"Invalid review state filter: {state}")
            query += " AND state = ?"
            params.append(state)

        clamped_limit = min(max(1, limit), 500)
        query += " ORDER BY created ASC, id ASC LIMIT ?"
        params.append(clamped_limit)

        rows = self.db.execute(query, params).fetchall()
        return [self._format_proposal_review(r) for r in rows]

    def _format_proposal_review(self, row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
        """Format and validate on-read integrity for a proposal review record."""
        plan_raw = row["plan"]
        try:
            plan_obj = json.loads(plan_raw)
        except Exception:
            raise Conflict("Persisted review plan JSON corrupted")

        return {
            "id": row["id"],
            "review_id": row["id"],
            "project": row["project"],
            "conversation": row["conversation"],
            "proposal_id": row["proposal_id"],
            "turn_id": row["turn_id"],
            "reviewer": row["reviewer"],
            "role": row["role"],
            "request_id": row["request_id"],
            "review_sha256": row["review_sha256"],
            "plan": plan_obj,
            "state": row["state"],
            "created": row["created"],
        }

    # -------------------------------------------------------------------------
    # Task Queue, Durable Leasing & Execution Attempt Operations (Schema v9)
    # -------------------------------------------------------------------------

    def create_coding_task(
        self,
        actor: str,
        project_id: str,
        action: str,
        resource: str,
        payload: dict[str, Any],
        request_id: str | None = None,
        conversation_id: str | None = None,
    ) -> str:
        """Create a coding task record with request deduplication and canonical digest."""
        if not actor or not isinstance(actor, str) or not actor.strip():
            raise ValueError("Actor required")
        if not project_id or not isinstance(project_id, str) or not project_id.strip():
            raise ValueError("Project ID required")
        if action not in VALID_TASK_ACTIONS:
            raise ValueError("Invalid action/resource")
        if not isinstance(resource, str) or not resource.strip():
            raise ValueError("Invalid action/resource")
        if not isinstance(payload, dict):
            raise ValueError("Task payload must be an object")
        if request_id is not None and (not isinstance(request_id, str) or not request_id.strip()):
            raise ValueError("Request ID must be nonempty")

        serialized_payload = canonical_encode(payload)
        if len(serialized_payload.encode("utf-8")) > 1048576:
            raise Conflict("Task payload exceeds 1MB limit")

        digest = canonical_checksum([project_id, actor, action, resource, payload])
        task_id = identifier()

        with self.transaction():
            p = self._owned(actor, project_id)
            if conversation_id is not None:
                conv_row = self.db.execute(
                    "SELECT project FROM conversations WHERE id = ?", (conversation_id,)
                ).fetchone()
                if conv_row is None:
                    raise Denied("Conversation unavailable")
                if conv_row["project"] != project_id:
                    raise Conflict("Conversation belongs to another project")

            if request_id is not None:
                previous = self.db.execute(
                    "SELECT digest, task FROM coding_task_requests WHERE project = ? AND request_id = ?",
                    (project_id, request_id),
                ).fetchone()
                if previous:
                    if previous["digest"] != digest:
                        raise Conflict("Request ID reused with different action")
                    return previous["task"]

            now = self.clock()
            self.db.execute(
                """INSERT INTO coding_tasks(
                    id, project, conversation, action, resource, payload,
                    digest, state, policy_version, created, updated
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?)""",
                (
                    task_id,
                    project_id,
                    conversation_id,
                    action,
                    resource,
                    serialized_payload,
                    digest,
                    p["version"],
                    now,
                    now,
                ),
            )
            if request_id is not None:
                self.db.execute(
                    "INSERT INTO coding_task_requests(project, request_id, digest, task) VALUES (?, ?, ?, ?)",
                    (project_id, request_id, digest, task_id),
                )
            self._event(project_id, "task.created", task_id)
            return task_id

    def create_task(
        self,
        actor: str,
        project: str,
        action: str,
        resource: str,
        payload: dict[str, Any],
        request_id: str | None = None,
        conversation_id: str | None = None,
    ) -> str:
        """Legacy-compatible alias for create_coding_task."""
        return self.create_coding_task(
            actor=actor,
            project_id=project,
            action=action,
            resource=resource,
            payload=payload,
            request_id=request_id,
            conversation_id=conversation_id,
        )

    def _task_row(self, actor: str, task: str) -> sqlite3.Row:
        """Internal helper to retrieve task row and verify project authorization."""
        row = self.db.execute("SELECT * FROM coding_tasks WHERE id = ?", (task,)).fetchone()
        if row is None:
            raise Denied("Task unavailable")
        self._owned(actor, row["project"])
        return row

    def _task(self, actor: str, task: str) -> sqlite3.Row:
        """Legacy-compatible row fetcher."""
        return self._task_row(actor, task)

    def task(self, actor: str, task: str) -> dict[str, Any]:
        """Legacy-compatible dict fetcher returning raw row dictionary."""
        return dict(self._task_row(actor, task))

    def get_coding_task(
        self, actor: str, task_id: str, include_token: bool = False
    ) -> dict[str, Any]:
        """Retrieve a formatted coding task record."""
        row = self._task_row(actor, task_id)
        return self._format_coding_task(row, include_token=include_token)

    def list_coding_tasks(
        self,
        actor: str,
        project_id: str,
        state: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """List coding tasks for a project with optional state filtering."""
        self._owned(actor, project_id)
        query = "SELECT * FROM coding_tasks WHERE project = ?"
        params: list[Any] = [project_id]

        if state is not None:
            if state not in VALID_TASK_STATES:
                raise Conflict(f"Invalid task state filter: {state}")
            query += " AND state = ?"
            params.append(state)

        clamped_limit = min(max(1, limit), 200)
        query += " ORDER BY created ASC, id ASC LIMIT ?"
        params.append(clamped_limit)

        rows = self.db.execute(query, params).fetchall()
        return [self._format_coding_task(r) for r in rows]

    def start_coding_task(
        self, actor: str, task_id: str, lease_seconds: float = 60.0
    ) -> dict[str, Any]:
        """Atomically lease a task to a worker and transition state to 'running'."""
        if not 1 <= lease_seconds <= 300:
            raise ValueError("Lease must be 1..300 seconds")

        with self.transaction():
            t = self._task_row(actor, task_id)
            if t["state"] in TERMINAL_TASK_STATES:
                raise Conflict("Task cannot start in its current state")
            if t["state"] not in {"queued", "waiting_approval"}:
                raise Conflict("Task cannot start in its current state")
            p = self._owned(actor, t["project"])

            resources = json.loads(p["resources"]) if p["resources"] else []
            if t["resource"] not in resources:
                raise Denied("Resource outside scope")
            if p["mode"] == "read_only" and t["action"] != "read":
                raise Denied("Read-only policy")
            if p["mode"] == "ask" and t["action"] != "read":
                approval = self.db.execute(
                    """SELECT * FROM coding_approvals
                       WHERE task = ? AND version = ? AND digest = ? AND expires > ? AND state IN ('pending', 'approved')
                       ORDER BY rowid DESC LIMIT 1""",
                    (task_id, p["version"], t["digest"], self.clock()),
                ).fetchone()
                if approval is None:
                    aid = identifier()
                    now = self.clock()
                    self.db.execute(
                        """INSERT INTO coding_approvals(
                            id, task, project, version, digest, expires, state, decided_by, created, updated
                        ) VALUES (?, ?, ?, ?, ?, ?, 'pending', NULL, ?, ?)""",
                        (aid, task_id, t["project"], p["version"], t["digest"], now + 300.0, now, now),
                    )
                    self.db.execute(
                        "UPDATE coding_tasks SET state = 'waiting_approval', updated = ? WHERE id = ?",
                        (now, task_id),
                    )
                    self._event(t["project"], "approval.requested", aid)
                    return {"state": "waiting_approval", "approval_id": aid}
                if approval["state"] == "pending":
                    return {"state": "waiting_approval", "approval_id": approval["id"]}
                now = self.clock()
                self.db.execute(
                    "UPDATE coding_approvals SET state = 'consumed', updated = ? WHERE id = ?",
                    (now, approval["id"]),
                )

            token = identifier()
            now = self.clock()
            self.db.execute(
                """UPDATE coding_tasks
                   SET state = 'running', lease_token = ?, lease_until = ?, policy_version = ?, updated = ?
                   WHERE id = ?""",
                (token, now + lease_seconds, p["version"], now, task_id),
            )
            self._event(t["project"], "task.started", task_id)
            return {"state": "running", "lease_token": token}

    def start(self, actor: str, task: str, lease_seconds: float = 60.0) -> dict[str, Any]:
        """Legacy-compatible alias for start_coding_task."""
        return self.start_coding_task(actor, task, lease_seconds)

    def _verify_task_lease(self, actor: str, task_id: str, lease_token: str) -> sqlite3.Row:
        """Internal helper validating current lease holder authority and policy freshness."""
        t = self._task_row(actor, task_id)
        p = self._owned(actor, t["project"])
        if (
            t["state"] != "running"
            or t["lease_token"] != lease_token
            or t["lease_until"] is None
            or t["lease_until"] <= self.clock()
        ):
            raise Conflict("Lease expired or ownership lost")
        if p["version"] != t["policy_version"]:
            raise Denied("Policy changed; reconcile task before continuing")
        return t

    def _lease(self, actor: str, task: str, token: str) -> sqlite3.Row:
        """Legacy-compatible alias for _verify_task_lease."""
        return self._verify_task_lease(actor, task, token)

    def heartbeat_coding_task(
        self, actor: str, task_id: str, lease_token: str, extension_seconds: float = 60.0
    ) -> None:
        """Extend the lease deadline for an active task held by the caller."""
        if not 1 <= extension_seconds <= 300:
            raise ValueError("Extension must be 1..300 seconds")

        with self.transaction():
            self._verify_task_lease(actor, task_id, lease_token)
            now = self.clock()
            self.db.execute(
                "UPDATE coding_tasks SET lease_until = ?, updated = ? WHERE id = ?",
                (now + extension_seconds, now, task_id),
            )

    def heartbeat(self, actor: str, task: str, token: str) -> None:
        """Legacy-compatible alias for heartbeat_coding_task."""
        self.heartbeat_coding_task(actor, task, token)

    def begin_task_execution(
        self, actor: str, task_id: str, lease_token: str
    ) -> dict[str, Any]:
        """Record the start of an execution attempt under an active lease."""
        with self.transaction():
            intent = dict(self._verify_task_lease(actor, task_id, lease_token))
            if self.db.execute(
                "SELECT 1 FROM coding_execution_attempts WHERE task = ? AND token = ?",
                (task_id, lease_token),
            ).fetchone():
                raise Conflict("Execution already dispatched; reconcile before retry")
            now = self.clock()
            self.db.execute(
                "INSERT INTO coding_execution_attempts(task, token, started_at) VALUES (?, ?, ?)",
                (task_id, lease_token, now),
            )
            self._event(intent["project"], "execution.dispatched", task_id)
            return intent

    def begin_execution(self, actor: str, task: str, token: str) -> dict[str, Any]:
        """Legacy-compatible alias for begin_task_execution."""
        return self.begin_task_execution(actor, task, token)

    def complete_coding_task(
        self,
        actor: str,
        task_id: str,
        lease_token: str,
        evidence: Sequence[str] | list[str],
        success: bool = True,
    ) -> None:
        """Complete task execution, transition state, and record evidence."""
        if (
            type(success) is not bool
            or not isinstance(evidence, (list, tuple))
            or not evidence
            or not all(isinstance(x, str) and x.strip() for x in evidence)
        ):
            raise ValueError("Nonempty evidence references and boolean outcome required")

        with self.transaction():
            t = self._verify_task_lease(actor, task_id, lease_token)
            state = "succeeded" if success else "failed"
            now = self.clock()
            self.db.execute(
                """UPDATE coding_tasks
                   SET state = ?, evidence = ?, lease_token = NULL, lease_until = NULL, updated = ?
                   WHERE id = ?""",
                (state, canonical_encode(list(evidence)), now, task_id),
            )
            self._event(t["project"], "task." + state, task_id)

    def complete(
        self,
        actor: str,
        task: str,
        token: str,
        evidence: Sequence[str] | list[str],
        success: bool = True,
    ) -> None:
        """Legacy-compatible alias for complete_coding_task."""
        self.complete_coding_task(actor, task, token, evidence, success)

    def perform_guarded(
        self,
        actor: str,
        task: str,
        token: str,
        operation: Callable[[dict[str, Any]], dict[str, Any]],
    ) -> dict[str, Any]:
        """Short trusted file operations only; serialize policy checks and dispatch."""
        with self.transaction():
            intent = dict(self._verify_task_lease(actor, task, token))
            result = operation(intent)
            state = "succeeded" if result["success"] else "failed"
            now = self.clock()
            self.db.execute(
                """UPDATE coding_tasks
                   SET state = ?, evidence = ?, lease_token = NULL, lease_until = NULL, updated = ?
                   WHERE id = ?""",
                (state, canonical_encode(result["evidence"]), now, task),
            )
            self._event(intent["project"], "task." + state, task)
            return result

    def settle_task_execution(
        self,
        actor: str,
        task_id: str,
        lease_token: str,
        evidence: Sequence[str] | list[str],
        passed: bool,
        cleanup_confirmed: bool,
    ) -> str:
        """Settle an external execution attempt with verification and cleanup confirmation."""
        if (
            not isinstance(evidence, (list, tuple))
            or not evidence
            or not all(isinstance(x, str) and x.strip() for x in evidence)
        ):
            raise ValueError("Nonempty evidence references required")

        with self.transaction():
            intent = self._task_row(actor, task_id)
            project = self._owned(actor, intent["project"])
            if (
                intent["lease_token"] != lease_token
                or intent["state"] not in {"running", "cancellation_requested"}
            ):
                raise Conflict("Execution ownership lost; reconciliation required")

            now = self.clock()
            if (
                not cleanup_confirmed
                or (intent["lease_until"] is not None and intent["lease_until"] <= now)
                or project["version"] != intent["policy_version"]
            ):
                state = (
                    "cancellation_unconfirmed"
                    if intent["state"] == "cancellation_requested"
                    else "interrupted"
                )
            elif intent["state"] == "cancellation_requested":
                state = "cancelled"
            else:
                state = "succeeded" if passed else "failed"

            self.db.execute(
                """UPDATE coding_tasks
                   SET state = ?, evidence = ?, lease_token = NULL, lease_until = NULL, updated = ?
                   WHERE id = ?""",
                (state, canonical_encode(list(evidence)), now, task_id),
            )
            self._event(intent["project"], "execution." + state, task_id)
            return state

    def settle_execution(
        self,
        actor: str,
        task: str,
        token: str,
        evidence: Sequence[str] | list[str],
        passed: bool,
        cleanup_confirmed: bool,
    ) -> str:
        """Legacy-compatible alias for settle_task_execution."""
        return self.settle_task_execution(actor, task, token, evidence, passed, cleanup_confirmed)

    def cancel_coding_task(self, actor: str, task_id: str) -> None:
        """Cancel a queued or running task with safe in-flight confirmation semantics."""
        with self.transaction():
            t = self._task_row(actor, task_id)
            if t["state"] in TERMINAL_TASK_STATES:
                raise Conflict("Task already terminal")
            if t["state"] in {"interrupted", "cancellation_unconfirmed"}:
                raise Conflict("Reconcile uncertain effects before cancellation")

            state = (
                "cancellation_requested"
                if t["state"] in {"running", "cancellation_requested"}
                else "cancelled"
            )
            now = self.clock()
            self.db.execute(
                "UPDATE coding_tasks SET state = ?, updated = ? WHERE id = ?",
                (state, now, task_id),
            )
            self._event(t["project"], "task." + state, task_id)

    def cancel(self, actor: str, task: str) -> None:
        """Legacy-compatible alias for cancel_coding_task."""
        self.cancel_coding_task(actor, task)

    def recover_expired_tasks(self, actor: str, project_id: str) -> int:
        """Recover tasks whose worker lease has expired into uncertain/interrupted states."""
        with self.transaction():
            self._owned(actor, project_id)
            now = self.clock()
            rows = self.db.execute(
                """SELECT id, state FROM coding_tasks
                   WHERE project = ? AND state IN ('running', 'cancellation_requested') AND lease_until <= ?""",
                (project_id, now),
            ).fetchall()
            for row in rows:
                state = (
                    "cancellation_unconfirmed"
                    if row["state"] == "cancellation_requested"
                    else "interrupted"
                )
                self.db.execute(
                    """UPDATE coding_tasks
                       SET state = ?, lease_token = NULL, lease_until = NULL, updated = ?
                       WHERE id = ?""",
                    (state, now, row["id"]),
                )
                self._event(project_id, "task." + state, row["id"])
            return len(rows)

    def recover_expired(self, actor: str, project: str) -> int:
        """Legacy-compatible alias for recover_expired_tasks."""
        return self.recover_expired_tasks(actor, project)

    def reconcile_coding_task(
        self,
        actor: str,
        task_id: str,
        outcome: str,
        evidence: Sequence[str] | list[str],
    ) -> None:
        """Reconcile an interrupted task after external manual or supervisor inspection."""
        if outcome not in {"retry", "succeeded", "failed", "cancelled"}:
            raise ValueError("Unknown reconciliation outcome")
        if (
            not isinstance(evidence, (list, tuple))
            or not evidence
            or not all(isinstance(x, str) and x.strip() for x in evidence)
        ):
            raise ValueError("Reconciliation evidence required")

        with self.transaction():
            t = self._task_row(actor, task_id)
            if t["state"] not in {"interrupted", "cancellation_unconfirmed"}:
                raise Conflict("Task is not awaiting reconciliation")
            if outcome == "retry" and t["state"] == "cancellation_unconfirmed":
                raise Conflict("Cancelled work cannot automatically restart")

            state = "queued" if outcome == "retry" else outcome
            now = self.clock()
            self.db.execute(
                "UPDATE coding_tasks SET state = ?, evidence = ?, updated = ? WHERE id = ?",
                (state, canonical_encode(list(evidence)), now, task_id),
            )
            self._event(t["project"], "task.reconciled." + state, task_id)

    def reconcile(
        self,
        actor: str,
        task: str,
        outcome: str,
        evidence: Sequence[str] | list[str],
    ) -> None:
        """Legacy-compatible alias for reconcile_coding_task."""
        self.reconcile_coding_task(actor, task, outcome, evidence)

    def _format_coding_task(
        self, row: sqlite3.Row | dict[str, Any], include_token: bool = False
    ) -> dict[str, Any]:
        """Format and validate on-read integrity for a coding task record."""
        payload_raw = row["payload"]
        try:
            payload_obj = json.loads(payload_raw) if payload_raw else {}
        except Exception:
            raise Conflict("Persisted task payload JSON corrupted")

        evidence_raw = row["evidence"]
        evidence_obj = None
        if evidence_raw:
            try:
                evidence_obj = json.loads(evidence_raw)
            except Exception:
                raise Conflict("Persisted task evidence JSON corrupted")

        data: dict[str, Any] = {
            "id": row["id"],
            "task_id": row["id"],
            "project": row["project"],
            "conversation": row["conversation"],
            "action": row["action"],
            "resource": row["resource"],
            "payload": payload_obj,
            "digest": row["digest"],
            "state": row["state"],
            "policy_version": row["policy_version"],
            "lease_until": row["lease_until"],
            "evidence": evidence_obj,
            "created": row["created"],
            "updated": row["updated"],
        }
        if include_token and row["lease_token"] is not None:
            data["lease_token"] = row["lease_token"]
        return data

    def request_coding_approval(
        self, actor: str, task_id: str, ttl_seconds: float = 300.0
    ) -> dict[str, Any]:
        """Request human approval for a coding task. Idempotent for identical task and digest."""
        if not actor or not isinstance(actor, str) or not actor.strip():
            raise ValueError("Actor required")
        if not task_id or not isinstance(task_id, str) or not task_id.strip():
            raise ValueError("Task ID required")
        if not 1 <= ttl_seconds <= 86400:
            raise ValueError("TTL must be between 1 and 86400 seconds")

        with self.transaction():
            t = self._task_row(actor, task_id)
            p = self._owned(actor, t["project"])

            if t["state"] in TERMINAL_TASK_STATES:
                raise Conflict("Task cannot request approval in its current state")
            if t["state"] not in {"queued", "waiting_approval"}:
                raise Conflict("Task cannot request approval in its current state")

            now = self.clock()
            existing = self.db.execute(
                """SELECT * FROM coding_approvals
                   WHERE task = ? AND version = ? AND digest = ? AND expires > ? AND state IN ('pending', 'approved')
                   ORDER BY rowid DESC LIMIT 1""",
                (task_id, p["version"], t["digest"], now),
            ).fetchone()
            if existing:
                return self._format_coding_approval(existing)

            aid = identifier()
            expires = now + ttl_seconds
            self.db.execute(
                """INSERT INTO coding_approvals(
                    id, task, project, version, digest, expires, state, decided_by, created, updated
                ) VALUES (?, ?, ?, ?, ?, ?, 'pending', NULL, ?, ?)""",
                (aid, task_id, t["project"], p["version"], t["digest"], expires, now, now),
            )
            self.db.execute(
                "UPDATE coding_tasks SET state = 'waiting_approval', updated = ? WHERE id = ?",
                (now, task_id),
            )
            self._event(t["project"], "approval.requested", aid)
            row = self.db.execute("SELECT * FROM coding_approvals WHERE id = ?", (aid,)).fetchone()
            return self._format_coding_approval(row)

    def get_coding_approval(self, actor: str, approval_id: str) -> dict[str, Any]:
        """Retrieve a formatted coding approval record with lazy expiration."""
        if not actor or not isinstance(actor, str) or not actor.strip():
            raise ValueError("Actor required")
        if not approval_id or not isinstance(approval_id, str) or not approval_id.strip():
            raise ValueError("Approval ID required")

        row = self.db.execute("SELECT * FROM coding_approvals WHERE id = ?", (approval_id,)).fetchone()
        if row is None:
            raise Denied("Approval unavailable")
        self._owned(actor, row["project"])

        now = self.clock()
        if row["state"] == "pending" and row["expires"] <= now:
            with self.transaction():
                self.db.execute(
                    "UPDATE coding_approvals SET state = 'expired', updated = ? WHERE id = ? AND state = 'pending'",
                    (now, approval_id),
                )
                row = self.db.execute("SELECT * FROM coding_approvals WHERE id = ?", (approval_id,)).fetchone()

        return self._format_coding_approval(row)

    def approval(self, actor: str, approval_id: str) -> dict[str, Any]:
        """Legacy-compatible alias returning dict with 'approval' and 'task'."""
        row = self.db.execute("SELECT * FROM coding_approvals WHERE id = ?", (approval_id,)).fetchone()
        if row is None:
            raise Denied("Approval unavailable")
        task = dict(self._task_row(actor, row["task"]))
        task.pop("lease_token", None)
        return {"approval": dict(row), "task": task}

    def list_coding_approvals(
        self,
        actor: str,
        project_id: str,
        state: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """List coding approvals for a project with optional state filtering."""
        self._owned(actor, project_id)
        query = "SELECT * FROM coding_approvals WHERE project = ?"
        params: list[Any] = [project_id]

        if state is not None:
            if state not in VALID_APPROVAL_STATES:
                raise Conflict(f"Invalid approval state filter: {state}")
            query += " AND state = ?"
            params.append(state)

        clamped_limit = min(max(1, limit), 200)
        query += " ORDER BY created ASC, id ASC LIMIT ?"
        params.append(clamped_limit)

        rows = self.db.execute(query, params).fetchall()
        return [self._format_coding_approval(r) for r in rows]

    def decide_coding_approval(
        self,
        actor: str,
        approval_id: str,
        approve: bool,
        decided_by: str | None = None,
    ) -> None:
        """Atomically record an authorized human decision on a pending approval."""
        if type(approve) is not bool:
            raise ValueError("Decision must be boolean")
        if not actor or not isinstance(actor, str) or not actor.strip():
            raise ValueError("Actor required")

        # Authenticated decider verification
        principal = decided_by if decided_by is not None else actor
        if not isinstance(principal, str) or not principal.strip():
            raise ValueError("Authenticated decider principal required")
        p_lower = principal.strip().lower()
        if (
            p_lower.startswith(("worker:", "model:", "bot:", "agent:"))
            or p_lower in {"automated", "worker", "model", "self", "ai"}
        ):
            raise Denied("Automated workers and models cannot approve mutating execution consents")

        with self.transaction():
            a = self.db.execute("SELECT * FROM coding_approvals WHERE id = ?", (approval_id,)).fetchone()
            if a is None:
                raise Denied("Approval unavailable")
            t = self._task_row(actor, a["task"])
            p = self._owned(actor, t["project"])

            now = self.clock()
            if (
                a["state"] != "pending"
                or a["expires"] <= now
                or a["version"] != p["version"]
                or a["digest"] != t["digest"]
                or t["state"] != "waiting_approval"
            ):
                raise Conflict("Approval is stale or already decided")

            new_state = "approved" if approve else "rejected"
            self.db.execute(
                "UPDATE coding_approvals SET state = ?, decided_by = ?, updated = ? WHERE id = ?",
                (new_state, principal.strip(), now, approval_id),
            )
            if not approve:
                self.db.execute(
                    "UPDATE coding_tasks SET state = 'cancelled', updated = ? WHERE id = ?",
                    (now, t["id"]),
                )
            self._event(
                t["project"],
                "approval.approved" if approve else "approval.rejected",
                approval_id,
            )

    def decide(
        self,
        actor: str,
        approval_id: str,
        approve: bool,
        decided_by: str | None = None,
    ) -> None:
        """Legacy-compatible alias for decide_coding_approval."""
        self.decide_coding_approval(actor, approval_id, approve, decided_by=decided_by)

    def _format_coding_approval(
        self, row: sqlite3.Row | dict[str, Any]
    ) -> dict[str, Any]:
        """Format and validate on-read integrity for a coding approval record."""
        return {
            "id": row["id"],
            "approval_id": row["id"],
            "task": row["task"],
            "task_id": row["task"],
            "project": row["project"],
            "project_id": row["project"],
            "version": row["version"],
            "digest": row["digest"],
            "expires": row["expires"],
            "state": row["state"],
            "decided_by": row["decided_by"],
            "created": row["created"],
            "updated": row["updated"],
        }

    # -------------------------------------------------------------------------
    # Delivery Domain Contracts (Schema Version 11)
    # -------------------------------------------------------------------------

    def create_delivery(
        self,
        actor: str,
        project_id: str,
        task_id: str,
        approval_id: str,
        request_id: str,
        delivery_sha256: str,
        files: list[dict[str, Any]],
        workspace: str,
        conversation_id: str | None = None,
        journal_path: str | None = None,
    ) -> dict[str, Any]:
        """Create a durable delivery intent record in prepared state."""
        self._ensure_open()
        if not actor or not isinstance(actor, str) or not actor.strip():
            raise ValueError("Actor required")
        if not project_id or not isinstance(project_id, str) or not project_id.strip():
            raise ValueError("Project ID required")
        if not task_id or not isinstance(task_id, str) or not task_id.strip():
            raise ValueError("Task ID required")
        if not approval_id or not isinstance(approval_id, str) or not approval_id.strip():
            raise ValueError("Approval ID required")
        if not request_id or not isinstance(request_id, str) or not ID_PATTERN.fullmatch(request_id):
            raise ValueError("Stable delivery intent request ID (32 hex) required")
        if not delivery_sha256 or not isinstance(delivery_sha256, str) or not HASH_PATTERN.fullmatch(delivery_sha256):
            raise ValueError("Valid 64-character hex delivery checksum required")
        if not isinstance(files, (list, tuple)) or not files:
            raise ValueError("Non-empty file change list required")

        with self.transaction():
            self._owned(actor, project_id)
            t = self._task_row(actor, task_id)
            if t["project"] != project_id:
                raise Denied("Task outside project")
            if t["action"] != "write":
                raise Conflict("Delivery task must have write action")
            if t["state"] not in {"waiting_approval", "running"}:
                raise Conflict("Task cannot create delivery in its current state")

            # Validate approval
            app_row = self.db.execute("SELECT * FROM coding_approvals WHERE id = ?", (approval_id,)).fetchone()
            if not app_row:
                raise Denied("Approval unavailable")
            if app_row["task"] != task_id or app_row["project"] != project_id:
                raise Conflict("Approval does not match delivery task and project")
            if app_row["state"] not in {"approved", "consumed"}:
                raise Conflict("Delivery requires approved or active consumed human consent")

            # Check idempotency replay on (project, request_id)
            prior = self.db.execute(
                "SELECT * FROM coding_deliveries WHERE project = ? AND request_id = ?",
                (project_id, request_id),
            ).fetchone()
            if prior:
                if (
                    prior["task"] != task_id
                    or prior["approval"] != approval_id
                    or prior["delivery_sha256"] != delivery_sha256
                ):
                    raise Conflict("Delivery intent request ID reused with different parameters")
                return self.get_delivery(actor, prior["id"])

            # Find matching proposal & review
            payload = json.loads(t["payload"]) if t["payload"] else {}
            proposal_id = payload.get("proposal_id")
            if not proposal_id:
                raise Conflict("Delivery task payload missing proposal_id")
            prop_row = self.db.execute("SELECT * FROM coding_proposals WHERE id = ?", (proposal_id,)).fetchone()
            if not prop_row:
                raise Conflict("Referenced proposal not found")
            if prop_row["project"] != project_id:
                raise Conflict("Proposal project mismatch")
            if prop_row["state"] != "proposed":
                raise Conflict(f"Proposal cannot be delivered in '{prop_row['state']}' state")

            # Review verification
            rev_row = self.db.execute(
                "SELECT * FROM coding_proposal_reviews WHERE proposal_id = ? AND state = 'approved' ORDER BY rowid DESC LIMIT 1",
                (proposal_id,),
            ).fetchone()
            if not rev_row:
                raise Conflict("Proposal must possess an approved review before delivery")

            # Verify files
            source_baseline: dict[str, str] = {}
            target_hashes: dict[str, str] = {}
            validated_files: list[tuple[str, str, str]] = []
            for item in files:
                if not isinstance(item, dict):
                    raise ValueError("Each file must be a dict")
                path = item.get("path")
                before_sha256 = item.get("before_sha256")
                proposed_sha256 = item.get("proposed_sha256") or item.get("sha256")
                if not path or not isinstance(path, str):
                    raise ValueError("File path required")
                if not before_sha256 or (before_sha256 != "absent" and not HASH_PATTERN.fullmatch(before_sha256)):
                    raise ValueError("Valid before_sha256 ('absent' or 64-hex) required")
                if not proposed_sha256 or not HASH_PATTERN.fullmatch(proposed_sha256):
                    raise ValueError("Valid proposed_sha256 (64-hex) required")
                source_baseline[path] = before_sha256
                target_hashes[path] = proposed_sha256
                validated_files.append((path, before_sha256, proposed_sha256))

            delivery_id = identifier()
            now = self.clock()
            self.db.execute(
                """INSERT INTO coding_deliveries (
                    id, project, workspace, conversation, proposal, review, task, approval,
                    request_id, delivery_sha256, source_baseline, target_hashes, state,
                    written, journal_path, recovery_record, failure, created, updated
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'prepared', '[]', ?, NULL, NULL, ?, ?)""",
                (
                    delivery_id,
                    project_id,
                    workspace,
                    conversation_id,
                    proposal_id,
                    rev_row["id"],
                    task_id,
                    approval_id,
                    request_id,
                    delivery_sha256,
                    json.dumps(source_baseline, sort_keys=True),
                    json.dumps(target_hashes, sort_keys=True),
                    journal_path,
                    now,
                    now,
                ),
            )

            for path, before_sha256, proposed_sha256 in validated_files:
                self.db.execute(
                    """INSERT INTO coding_delivery_files (
                        delivery, path, before_sha256, proposed_sha256, state, written_at
                    ) VALUES (?, ?, ?, ?, 'pending', NULL)""",
                    (delivery_id, path, before_sha256, proposed_sha256),
                )

            self._event(project_id, "coding_delivery.prepared", delivery_id)
            return self.get_delivery(actor, delivery_id)

    def get_delivery(self, actor: str, delivery_id: str) -> dict[str, Any]:
        """Retrieve a formatted delivery record with file status."""
        self._ensure_open()
        row = self.db.execute("SELECT * FROM coding_deliveries WHERE id = ?", (delivery_id,)).fetchone()
        if not row:
            raise Denied("Delivery unavailable")
        self._owned(actor, row["project"])
        files = self.db.execute(
            "SELECT path, before_sha256, proposed_sha256, state, written_at FROM coding_delivery_files WHERE delivery = ? ORDER BY path ASC",
            (delivery_id,),
        ).fetchall()
        return self._format_delivery(row, files)

    def get_delivery_by_task(self, actor: str, task_id: str) -> dict[str, Any] | None:
        """Retrieve delivery associated with a task ID."""
        self._ensure_open()
        row = self.db.execute("SELECT * FROM coding_deliveries WHERE task = ? ORDER BY rowid DESC LIMIT 1", (task_id,)).fetchone()
        if not row:
            return None
        self._owned(actor, row["project"])
        files = self.db.execute(
            "SELECT path, before_sha256, proposed_sha256, state, written_at FROM coding_delivery_files WHERE delivery = ? ORDER BY path ASC",
            (row["id"],),
        ).fetchall()
        return self._format_delivery(row, files)

    def get_delivery_by_proposal(self, actor: str, proposal_id: str) -> dict[str, Any] | None:
        """Retrieve delivery associated with a proposal ID."""
        self._ensure_open()
        row = self.db.execute("SELECT * FROM coding_deliveries WHERE proposal = ? ORDER BY rowid DESC LIMIT 1", (proposal_id,)).fetchone()
        if not row:
            return None
        self._owned(actor, row["project"])
        files = self.db.execute(
            "SELECT path, before_sha256, proposed_sha256, state, written_at FROM coding_delivery_files WHERE delivery = ? ORDER BY path ASC",
            (row["id"],),
        ).fetchall()
        return self._format_delivery(row, files)

    def list_deliveries(
        self,
        actor: str,
        project_id: str,
        state: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """List deliveries for a project."""
        self._ensure_open()
        self._owned(actor, project_id)
        query = "SELECT * FROM coding_deliveries WHERE project = ?"
        params: list[Any] = [project_id]
        if state is not None:
            if state not in VALID_DELIVERY_STATES:
                raise Conflict(f"Invalid delivery state filter: {state}")
            query += " AND state = ?"
            params.append(state)
        query += " ORDER BY created ASC, id ASC LIMIT ?"
        params.append(min(max(1, limit), 200))
        rows = self.db.execute(query, params).fetchall()
        return [self.get_delivery(actor, r["id"]) for r in rows]

    def update_delivery_applying(
        self,
        actor: str,
        delivery_id: str,
        lease_token: str,
        current_path: str,
    ) -> None:
        """Update delivery state to 'applying' and set file to backed_up/applying."""
        self._ensure_open()
        with self.transaction():
            deliv = self.db.execute("SELECT * FROM coding_deliveries WHERE id = ?", (delivery_id,)).fetchone()
            if not deliv:
                raise Denied("Delivery unavailable")
            self._verify_task_lease(actor, deliv["task"], lease_token)
            if deliv["state"] not in {"prepared", "applying"}:
                raise Conflict(f"Cannot transition delivery from '{deliv['state']}' to 'applying'")
            now = self.clock()
            self.db.execute(
                "UPDATE coding_deliveries SET state = 'applying', updated = ? WHERE id = ?",
                (now, delivery_id),
            )
            self.db.execute(
                "UPDATE coding_delivery_files SET state = 'backed_up' WHERE delivery = ? AND path = ? AND state = 'pending'",
                (delivery_id, current_path),
            )
            self._event(deliv["project"], "coding_delivery.applying", delivery_id)

    def record_delivery_file_written(
        self,
        actor: str,
        delivery_id: str,
        lease_token: str,
        path: str,
    ) -> None:
        """Record successful write of an individual file in delivery."""
        self._ensure_open()
        with self.transaction():
            deliv = self.db.execute("SELECT * FROM coding_deliveries WHERE id = ?", (delivery_id,)).fetchone()
            if not deliv:
                raise Denied("Delivery unavailable")
            self._verify_task_lease(actor, deliv["task"], lease_token)
            if deliv["state"] != "applying":
                raise Conflict("Delivery must be in applying state to record written files")
            now = self.clock()
            written = json.loads(deliv["written"]) if deliv["written"] else []
            if path not in written:
                written.append(path)
            self.db.execute(
                "UPDATE coding_deliveries SET written = ?, updated = ? WHERE id = ?",
                (json.dumps(written), now, delivery_id),
            )
            self.db.execute(
                "UPDATE coding_delivery_files SET state = 'written', written_at = ? WHERE delivery = ? AND path = ?",
                (now, delivery_id, path),
            )

    def complete_delivery(
        self,
        actor: str,
        delivery_id: str,
        lease_token: str,
        success: bool,
        failure: dict[str, Any] | None = None,
        recovery_record: str | None = None,
    ) -> dict[str, Any]:
        """Atomically transition delivery to terminal state (delivered, blocked_or_partial, or failed)."""
        self._ensure_open()
        with self.transaction():
            deliv = self.db.execute("SELECT * FROM coding_deliveries WHERE id = ?", (delivery_id,)).fetchone()
            if not deliv:
                raise Denied("Delivery unavailable")
            self._verify_task_lease(actor, deliv["task"], lease_token)
            if deliv["state"] in TERMINAL_DELIVERY_STATES:
                raise Conflict("Delivery already terminal")

            now = self.clock()
            new_state = "delivered" if success else "blocked_or_partial"
            fail_str = json.dumps(failure) if failure else None
            self.db.execute(
                """UPDATE coding_deliveries
                   SET state = ?, failure = ?, recovery_record = ?, updated = ?
                   WHERE id = ?""",
                (new_state, fail_str, recovery_record, now, delivery_id),
            )
            self._event(deliv["project"], "coding_delivery." + new_state, delivery_id)
            return self.get_delivery(actor, delivery_id)

    def record_delivery_reconciliation(
        self,
        actor: str,
        delivery_id: str,
        outcome: str,
        classification: str,
        evidence: Sequence[str] | list[str],
    ) -> dict[str, Any]:
        """Record non-destructive reconciliation outcome for uncertain delivery."""
        self._ensure_open()
        if outcome not in {"delivered", "not_applied", "cancelled"}:
            raise ValueError("Invalid reconciliation outcome")
        if classification not in {"tested_version", "baseline_version", "partially_delivered", "source_diverged", "evidence_unavailable"}:
            raise ValueError("Invalid recovery classification")
        if not evidence:
            raise ValueError("Evidence required for reconciliation")

        with self.transaction():
            deliv = self.db.execute("SELECT * FROM coding_deliveries WHERE id = ?", (delivery_id,)).fetchone()
            if not deliv:
                raise Denied("Delivery unavailable")
            self._owned(actor, deliv["project"])
            now = self.clock()
            final_state = "delivered" if outcome == "delivered" else ("cancelled" if outcome == "cancelled" else "failed")
            self.db.execute(
                """UPDATE coding_deliveries
                   SET state = ?, recovery_record = ?, updated = ?
                   WHERE id = ?""",
                (final_state, classification, now, delivery_id),
            )
            self._event(deliv["project"], f"coding_delivery.reconciled.{outcome}", delivery_id)
            return self.get_delivery(actor, delivery_id)

    def _format_delivery(
        self,
        row: sqlite3.Row | dict[str, Any],
        files: Sequence[sqlite3.Row] | None = None,
    ) -> dict[str, Any]:
        """Format and validate on-read integrity for a delivery record."""
        source_baseline = json.loads(row["source_baseline"]) if row["source_baseline"] else {}
        target_hashes = json.loads(row["target_hashes"]) if row["target_hashes"] else {}
        written = json.loads(row["written"]) if row["written"] else []
        failure = json.loads(row["failure"]) if row["failure"] else None
        file_list = []
        if files is not None:
            for f in files:
                file_list.append({
                    "path": f["path"],
                    "before_sha256": f["before_sha256"],
                    "proposed_sha256": f["proposed_sha256"],
                    "state": f["state"],
                    "written_at": f["written_at"],
                })
        return {
            "id": row["id"],
            "delivery_id": row["id"],
            "project": row["project"],
            "project_id": row["project"],
            "workspace": row["workspace"],
            "conversation": row["conversation"],
            "proposal": row["proposal"],
            "proposal_id": row["proposal"],
            "review": row["review"],
            "review_id": row["review"],
            "task": row["task"],
            "task_id": row["task"],
            "approval": row["approval"],
            "approval_id": row["approval"],
            "request_id": row["request_id"],
            "delivery_sha256": row["delivery_sha256"],
            "source_baseline": source_baseline,
            "target_hashes": target_hashes,
            "state": row["state"],
            "written": written,
            "journal_path": row["journal_path"],
            "recovery_record": row["recovery_record"],
            "failure": failure,
            "files": file_list,
            "created": row["created"],
            "updated": row["updated"],
        }


VALID_STATES = {"planned", "generating", "completed", "failed", "interrupted"}
VALID_MODES = {"chat", "plan"}

SAFE_FAILURE_CODES = {
    "generation_failed",
    "output_limited",
    "invalid_model_response",
    "dispatch_failed",
    "timeout",
    "provider_timeout",
    "provider_connection_failed",
    "context_budget_exceeded",
    "turn_interrupted",
}


def sanitize_failure_code(code: Any) -> str:
    """Sanitize failure error code to prevent leakage of secrets or internal stack traces."""
    if isinstance(code, str):
        cleaned = code.strip()
        if cleaned in SAFE_FAILURE_CODES:
            return cleaned
        if cleaned.startswith("provider_http_") and len(cleaned) <= 30 and cleaned[14:].isdigit():
            return cleaned
    return "generation_failed"


def normalize_chat_title(value: str) -> str:
    """Normalize chat title by removing control chars and collapsing whitespace."""
    if not isinstance(value, str):
        return ""
    cleaned = "".join(
        char for char in value
        if not unicodedata.category(char).startswith("C") or char.isspace()
    )
    return " ".join(cleaned.split())[:120]


__all__ = [
    "CodingStore",
    "SCHEMA_VERSION",
    "SAFE_FAILURE_CODES",
    "VALID_MODES",
    "VALID_STATES",
    "VALID_GOAL_RUN_STATES",
    "TERMINAL_GOAL_RUN_STATES",
    "ACTIVE_GOAL_RUN_STATES",
    "VALID_PROPOSAL_STATES",
    "VALID_LINE_ENDINGS",
    "VALID_REVIEW_STATES",
    "VALID_INITIAL_REVIEW_STATES",
    "VALID_REVIEWER_ROLES",
    "VALID_TASK_STATES",
    "TERMINAL_TASK_STATES",
    "ACTIVE_TASK_STATES",
    "VALID_TASK_ACTIONS",
    "VALID_APPROVAL_STATES",
    "ACTIVE_APPROVAL_STATES",
    "TERMINAL_APPROVAL_STATES",
    "VALID_DELIVERY_STATES",
    "TERMINAL_DELIVERY_STATES",
    "ACTIVE_DELIVERY_STATES",
    "VALID_DELIVERY_FILE_STATES",
    "identifier",
    "normalize_directory",
    "normalize_chat_title",
    "sanitize_failure_code",
]
