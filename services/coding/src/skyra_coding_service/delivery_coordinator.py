"""Isolated Delivery and Recovery Coordinator for Skyra Coding Agent.

Provides filesystem delivery, pre-write journaling, atomic file replacement,
workspace escape security, and non-destructive crash recovery inspection
without dependencies on legacy Jarvis Core daemons.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile
from typing import Any, Sequence

from .canonical import canonical_checksum, canonical_encode
from .errors import Conflict, Denied
from .store.coding_store import (
    CodingStore,
    RESERVED_NAMES,
    TERMINAL_DELIVERY_STATES,
)


def compute_file_digest(path: Path) -> str:
    """Compute SHA-256 digest of file content, or return 'absent' if file does not exist."""
    if not path.is_file():
        return "absent"
    hasher = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def validate_workspace_path(root: Path | str, relative_path: str) -> Path:
    """Validate relative target path ensuring it strictly resides within workspace root.

    Rejects:
    - Path traversal ('..')
    - Absolute paths, drive prefixes, and UNC paths
    - Windows reserved device names
    - Protected .git and .skyra paths
    - Symlinks or junctions escaping workspace root
    """
    if not relative_path or not isinstance(relative_path, str) or not relative_path.strip():
        raise Conflict("Path cannot be empty")

    cleaned = relative_path.strip().replace("\\", "/")
    if cleaned.startswith(("/", "\\")):
        raise Conflict("Absolute paths are not permitted for workspace files")

    # Reject Windows drive prefix (e.g. C:file)
    if len(cleaned) >= 2 and cleaned[1] == ":":
        raise Conflict("Drive-relative paths are not permitted")

    # Reject UNC paths
    if cleaned.startswith("//"):
        raise Conflict("UNC paths are not permitted")

    parts = Path(cleaned).parts
    if any(p == ".." for p in parts):
        raise Conflict("Directory traversal components ('..') are strictly prohibited")

    # Reject protected metadata paths
    for part in parts:
        p_clean = part.strip().lower()
        if p_clean in {".git", ".skyra"}:
            raise Denied(f"Access to protected system directory '{part}' is denied")
        # Check reserved Windows device names
        base_name = p_clean.split(".")[0].upper()
        if base_name in RESERVED_NAMES:
            raise Conflict(f"Reserved device name '{part}' is not permitted")

    root_resolved = Path(root).resolve()
    target_candidate = (root_resolved / cleaned).resolve()

    # Verify boundary confinement
    try:
        target_candidate.relative_to(root_resolved)
    except ValueError:
        raise Conflict(f"Target path '{relative_path}' escapes workspace boundary")

    return target_candidate


def check_source_baseline(root: Path, baseline: dict[str, str]) -> None:
    """Verify actual workspace source files match declared baseline hashes.

    Fails closed if any file differs from baseline or unexpectedly exists/is absent.
    """
    for rel_path, expected_sha in baseline.items():
        target = validate_workspace_path(root, rel_path)
        actual_sha = compute_file_digest(target)
        if actual_sha != expected_sha:
            if expected_sha == "absent":
                raise Conflict(f"Source file '{rel_path}' unexpectedly exists before delivery")
            if actual_sha == "absent":
                raise Conflict(f"Source file '{rel_path}' missing from workspace baseline")
            raise Conflict(
                f"Source file '{rel_path}' has diverged from verified baseline (expected {expected_sha}, found {actual_sha})"
            )


class DeliveryCoordinator:
    """Coordinates durable filesystem delivery, journaling, and recovery inspection."""

    def __init__(self, store: CodingStore, evidence_root: Path | str) -> None:
        self.store = store
        self.evidence_root = Path(evidence_root).resolve()
        self.evidence_root.mkdir(parents=True, exist_ok=True)

    def prepare_delivery(
        self,
        actor: str,
        project_id: str,
        task_id: str,
        approval_id: str,
        request_id: str,
        workspace_root: Path | str,
        changes: list[dict[str, Any]],
        workspace_id: str,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        """Prepare durable delivery intent, initialize journal, and stage pre-write backups."""
        ws_root = Path(workspace_root).resolve()
        if not ws_root.is_dir():
            raise Conflict("Workspace root must be an existing directory")

        # 1. Validate all paths
        for change in changes:
            validate_workspace_path(ws_root, change["path"])

        # 2. Check source baseline against current disk content
        baseline = {c["path"]: c["before_sha256"] for c in changes}
        check_source_baseline(ws_root, baseline)

        # 3. Canonical delivery checksum
        delivery_manifest = {
            "project": project_id,
            "workspace": str(ws_root),
            "changes": changes,
        }
        delivery_sha256 = canonical_checksum(canonical_encode(delivery_manifest))

        # 4. Create database delivery record
        delivery = self.store.create_delivery(
            actor=actor,
            project_id=project_id,
            task_id=task_id,
            approval_id=approval_id,
            request_id=request_id,
            delivery_sha256=delivery_sha256,
            files=changes,
            workspace=workspace_id,
            conversation_id=conversation_id,
            journal_path=f"delivery-{request_id}",
        )
        delivery_id = delivery["id"]

        # 5. Initialize physical delivery journal directory
        journal_dir = self.evidence_root / f"delivery-{delivery_id}"
        journal_dir.mkdir(exist_ok=True)

        journal_record = {
            "delivery_id": delivery_id,
            "task_id": task_id,
            "approval_id": approval_id,
            "request_id": request_id,
            "manifest_sha256": delivery_sha256,
            "state": "prepared",
            "written": [],
            "next": None,
            "changes": changes,
        }

        # 6. Preserve pre-write backups for every existing file being modified
        before_dir = journal_dir / "before"
        for change in changes:
            if change["before_sha256"] != "absent":
                src_file = ws_root / change["path"]
                dst_file = before_dir / change["path"]
                dst_file.parent.mkdir(parents=True, exist_ok=True)
                with src_file.open("rb") as s, dst_file.open("wb") as d:
                    content = s.read()
                    d.write(content)
                    d.flush()
                    os.fsync(d.fileno())

        self._save_journal(journal_dir, journal_record)
        return delivery

    def apply_delivery(
        self,
        actor: str,
        delivery_id: str,
        lease_token: str,
        workspace_root: Path | str,
        changes: list[dict[str, Any]],
        fail_at_file_index: int | None = None,
    ) -> dict[str, Any]:
        """Apply approved delivery changes to workspace files with atomic replacement and journal tracking."""
        ws_root = Path(workspace_root).resolve()
        deliv = self.store.get_delivery(actor, delivery_id)
        if deliv["state"] in TERMINAL_DELIVERY_STATES:
            raise Conflict("Delivery is already terminal")

        # Verify active worker lease
        self.store._verify_task_lease(actor, deliv["task"], lease_token)

        journal_dir = self.evidence_root / f"delivery-{delivery_id}"
        journal_record = self._load_journal(journal_dir)
        written: list[str] = list(journal_record.get("written", []))

        try:
            for idx, change in enumerate(changes):
                rel_path = change["path"]
                if rel_path in written:
                    continue

                # Simulated failure injection for crash point testing
                if fail_at_file_index is not None and idx == fail_at_file_index:
                    raise RuntimeError(f"Simulated crash at file index {idx}: {rel_path}")

                # Re-verify active task lease before each mutating file write
                self.store._verify_task_lease(actor, deliv["task"], lease_token)

                # Re-verify source baseline before modifying this specific file
                target = validate_workspace_path(ws_root, rel_path)
                check_source_baseline(ws_root, {rel_path: change["before_sha256"]})

                # Mark applying in store and journal
                self.store.update_delivery_applying(actor, delivery_id, lease_token, rel_path)
                journal_record["state"] = "applying"
                journal_record["next"] = rel_path
                self._save_journal(journal_dir, journal_record)

                # Write content to staging file in target directory, then atomic rename
                content = change["content"]
                if isinstance(content, str):
                    raw_bytes = content.encode("utf-8")
                else:
                    raw_bytes = bytes(content)

                target.parent.mkdir(parents=True, exist_ok=True)
                fd, temp_path = tempfile.mkstemp(prefix=".delivery-tmp-", dir=target.parent)
                try:
                    with os.fdopen(fd, "wb") as f:
                        f.write(raw_bytes)
                        f.flush()
                        os.fsync(f.fileno())

                    # Check source again before replace
                    check_source_baseline(ws_root, {rel_path: change["before_sha256"]})
                    os.replace(temp_path, target)
                finally:
                    if os.path.exists(temp_path):
                        try:
                            os.unlink(temp_path)
                        except OSError:
                            pass

                # Verify written file matches proposed hash
                actual_sha = compute_file_digest(target)
                expected_sha = change.get("proposed_sha256") or change.get("sha256")
                if actual_sha != expected_sha:
                    raise Conflict(f"Written file '{rel_path}' hash mismatch: expected {expected_sha}, got {actual_sha}")

                written.append(rel_path)
                journal_record["written"] = list(written)
                journal_record["next"] = None
                self._save_journal(journal_dir, journal_record)
                self.store.record_delivery_file_written(actor, delivery_id, lease_token, rel_path)

            # All files applied successfully
            journal_record["state"] = "delivered"
            self._save_journal(journal_dir, journal_record)

            final_deliv = self.store.complete_delivery(
                actor=actor,
                delivery_id=delivery_id,
                lease_token=lease_token,
                success=True,
                recovery_record=journal_dir.name,
            )
            self.store.complete_coding_task(
                actor=actor,
                task_id=deliv["task"],
                lease_token=lease_token,
                evidence=[journal_dir.name],
                success=True,
            )
            return {
                "passed": True,
                "state": "delivered",
                "written": written,
                "delivery": final_deliv,
                "recovery_record": journal_dir.name,
            }

        except Exception as error:
            # Multi-file partial failure: do not silently rollback or replay
            failure_info = {
                "error_type": type(error).__name__,
                "message": str(error),
            }
            journal_record["state"] = "blocked_or_partial"
            journal_record["failure"] = failure_info
            journal_record["written"] = list(written)
            try:
                self._save_journal(journal_dir, journal_record)
            except OSError:
                pass

            try:
                self.store.complete_delivery(
                    actor=actor,
                    delivery_id=delivery_id,
                    lease_token=lease_token,
                    success=False,
                    failure=failure_info,
                    recovery_record=journal_dir.name,
                )
            except Exception:
                pass

            return {
                "passed": False,
                "state": "blocked_or_partial",
                "written": written,
                "failure": failure_info,
                "recovery_record": journal_dir.name,
            }

    def inspect_recovery(
        self,
        actor: str,
        delivery_id: str,
        workspace_root: Path | str,
    ) -> dict[str, Any]:
        """Inspect workspace disk, journal, and backups to non-destructively classify interrupted delivery state."""
        ws_root = Path(workspace_root).resolve()
        deliv = self.store.get_delivery(actor, delivery_id)
        journal_dir = self.evidence_root / f"delivery-{delivery_id}"

        if not journal_dir.is_dir():
            return {
                "delivery_id": delivery_id,
                "classification": "evidence_unavailable",
                "reason": "Journal directory missing",
            }

        journal_file = journal_dir / "journal.json"
        if not journal_file.is_file():
            return {
                "delivery_id": delivery_id,
                "classification": "evidence_unavailable",
                "reason": "journal.json missing",
            }

        try:
            journal_record = json.loads(journal_file.read_text(encoding="utf-8"))
        except Exception:
            return {
                "delivery_id": delivery_id,
                "classification": "evidence_unavailable",
                "reason": "journal.json corrupted",
            }

        baseline = deliv["source_baseline"]
        targets = deliv["target_hashes"]
        all_paths = sorted(set(list(baseline.keys()) + list(targets.keys())))

        match_target_count = 0
        match_baseline_count = 0
        diverged_count = 0

        for path in all_paths:
            target_file = validate_workspace_path(ws_root, path)
            actual_sha = compute_file_digest(target_file)
            expected_target = targets.get(path)
            expected_baseline = baseline.get(path)

            if actual_sha == expected_target:
                match_target_count += 1
            elif actual_sha == expected_baseline:
                match_baseline_count += 1
            else:
                diverged_count += 1

        total = len(all_paths)
        if diverged_count > 0:
            classification = "source_diverged"
        elif match_target_count == total:
            classification = "tested_version"
        elif match_baseline_count == total:
            classification = "baseline_version"
        else:
            classification = "partially_delivered"

        return {
            "delivery_id": delivery_id,
            "classification": classification,
            "total_files": total,
            "matches_target": match_target_count,
            "matches_baseline": match_baseline_count,
            "diverged": diverged_count,
            "journal_state": journal_record.get("state"),
            "written_files": journal_record.get("written", []),
            "recovery_record": journal_dir.name,
        }

    def reconcile_delivery(
        self,
        actor: str,
        delivery_id: str,
        outcome: str,
        classification: str,
        evidence: Sequence[str] | list[str],
    ) -> dict[str, Any]:
        """Perform non-destructive reconciliation without automatically rolling back or replaying source files."""
        return self.store.record_delivery_reconciliation(
            actor=actor,
            delivery_id=delivery_id,
            outcome=outcome,
            classification=classification,
            evidence=evidence,
        )

    def _save_journal(self, journal_dir: Path, record: dict[str, Any]) -> None:
        """Atomically persist journal.json with fsync durability."""
        data = json.dumps(record, sort_keys=True, indent=2).encode("utf-8")
        fd, temp = tempfile.mkstemp(prefix=".journal-tmp-", dir=journal_dir)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp, journal_dir / "journal.json")
        finally:
            if os.path.exists(temp):
                try:
                    os.unlink(temp)
                except OSError:
                    pass

    def _load_journal(self, journal_dir: Path) -> dict[str, Any]:
        """Load journal.json record."""
        journal_file = journal_dir / "journal.json"
        if not journal_file.is_file():
            raise Conflict("Delivery journal not found")
        try:
            return json.loads(journal_file.read_text(encoding="utf-8"))
        except Exception:
            raise Conflict("Delivery journal is corrupted")


__all__ = [
    "DeliveryCoordinator",
    "compute_file_digest",
    "validate_workspace_path",
    "check_source_baseline",
]
