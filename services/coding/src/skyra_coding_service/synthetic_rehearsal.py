"""Synthetic Delivery Rehearsal and Failure Recovery Service for Skyra Coding Agent.

Mandatory Architecture Gates:
- DEC-03 strictly OPEN: Zero production persistence cutover.
- DEC-08 strictly OPEN: Zero touches to skyra-jarvis or skyra-log-hub.
- Strictly isolated to disposable synthetic workspaces; real user repositories are
  strictly rejected and remain 100% unmutated.
- Staged execution: pre-write backup -> staging -> staged digest check -> replacement -> verification.
- Controlled crash injection and divergence-safe, non-destructive rollback recovery.
- Zero client-controlled bypasses: approval required unconditionally.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from .canonical import canonical_checksum, canonical_encode
from .change_set import ChangeSet, ChangeSetService, validate_safe_workspace_path
from .delivery_coordinator import (
    DeliveryCoordinator,
    check_source_baseline,
    compute_file_digest,
    validate_workspace_path,
)
from .errors import Conflict as CodingConflict, Denied as CodingDenied

logger = logging.getLogger("skyra_coding_service.synthetic_rehearsal")


class SyntheticRehearsalService:
    """Orchestrates staged delivery rehearsals and crash-consistent recovery in synthetic workspaces."""

    def __init__(
        self,
        store: Any,
        change_set_service: ChangeSetService,
        delivery_coordinator: DeliveryCoordinator,
        synthetic_root: Path | str,
    ) -> None:
        self.store = store
        self.change_set_service = change_set_service
        self.delivery_coordinator = delivery_coordinator
        self.synthetic_root = Path(synthetic_root).resolve()
        self.evidence_root = Path(delivery_coordinator.evidence_root).resolve()
        self.evidence_root.mkdir(parents=True, exist_ok=True)

    def _verify_synthetic_destination(self, target_workspace: Path | str) -> Path:
        """Verify target workspace strictly resides within authorized synthetic root (DEC-03/DEC-08).

        Rejects:
        - Non-existent directories.
        - The synthetic root itself (must be an isolated project subfolder).
        - UNC paths, drive-relative paths, null bytes, traversal components.
        - Symlinks, junctions, reparse points on the directory or any parent.
        - Paths outside synthetic_workspace_root under case-insensitive resolution.
        """
        if not target_workspace:
            raise CodingDenied("Synthetic rehearsal target workspace must be non-empty")

        raw_str = str(target_workspace).strip()
        if raw_str.startswith(("//", "\\\\")):
            raise CodingDenied("UNC and network share paths are strictly prohibited for synthetic rehearsal")
        if "\0" in raw_str:
            raise CodingDenied("Null bytes prohibited in workspace path")

        ws_path = Path(raw_str).resolve()

        if not self.synthetic_root:
            raise CodingDenied("Synthetic workspace root is not configured; synthetic rehearsal prohibited.")

        # Ensure target is strictly inside synthetic root, not the synthetic root itself
        if ws_path == self.synthetic_root:
            raise CodingDenied("Synthetic rehearsal target cannot be the root synthetic container itself")

        try:
            ws_path.relative_to(self.synthetic_root)
        except ValueError:
            raise CodingDenied(
                f"Synthetic delivery rehearsal prohibited: target workspace '{ws_path}' "
                f"is outside authorized synthetic root '{self.synthetic_root}' under DEC-03 and DEC-08."
            )

        # Cross-platform case-normalized containment check
        norm_target = os.path.normcase(str(ws_path))
        norm_root = os.path.normcase(str(self.synthetic_root))
        if not norm_target.startswith(norm_root + os.sep) and norm_target != norm_root:
            raise CodingDenied("Synthetic rehearsal target path traversal / casing collision detected")

        # Symlink and junction escape check on directory and parents up to synthetic root
        curr = ws_path
        while curr != self.synthetic_root and curr != curr.parent:
            is_junc = hasattr(curr, "is_junction") and curr.is_junction()
            is_reparse = bool(getattr(curr.lstat(), "st_file_attributes", 0) & 0x400)
            if os.path.islink(curr) or is_junc or is_reparse:
                raise CodingDenied(f"Symlinks and junctions are prohibited in synthetic workspace: '{curr}'")
            curr = curr.parent

        if not ws_path.is_dir():
            raise CodingConflict(f"Target synthetic workspace '{ws_path}' does not exist or is not a directory.")

        return ws_path

    def rehearse(
        self,
        actor: str,
        change_set_id: str,
        target_workspace: Path | str,
        fail_at_file_index: Optional[int] = None,
        simulate_corrupt_staging: bool = False,
        simulate_stale_baseline: bool = False,
    ) -> Dict[str, Any]:
        """Execute a staged synthetic delivery rehearsal with full journal tracking and failure injection.

        Mandatory Security Invariant (Section 4):
        Zero client-controlled bypasses. Delivery rehearsal unconditionally requires approved review status.
        """
        # 1. Destination boundary verification
        ws_root = self._verify_synthetic_destination(target_workspace)

        # 2. Authoritative approval verification directly against SQLite store (SKYRA-C-19 Phase C)
        auth_info = self.change_set_service.verify_rehearsal_authorization(
            actor=actor,
            change_set_id=change_set_id,
            target_workspace=ws_root,
        )
        cs = auth_info["change_set"]
        current_digest = auth_info["snapshot_digest"]

        # 3. Source baseline verification immediately before rehearsal
        baseline_map = {f.path: f.source_sha256 for f in cs.files}
        if simulate_stale_baseline:
            raise CodingConflict("Source baseline is stale: simulated concurrent modification detected")
        try:
            check_source_baseline(ws_root, baseline_map)
        except Exception as e:
            raise CodingConflict(f"Baseline verification failed: {e}")

        # 5. Initialize rehearsal journal directory
        journal_dir = self.evidence_root / f"rehearsal-{change_set_id}"
        journal_dir.mkdir(parents=True, exist_ok=True)
        before_dir = journal_dir / "before"
        before_dir.mkdir(parents=True, exist_ok=True)

        journal_record: Dict[str, Any] = {
            "rehearsal_id": f"reh_{change_set_id}",
            "change_set_id": change_set_id,
            "project_id": cs.project_id,
            "conversation_id": cs.conversation_id,
            "snapshot_digest": current_digest,
            "state": "prepared",
            "files": [f.path for f in cs.files],
            "staged": [],
            "written": [],
            "backups": {},
            "failed_at": None,
            "failure_reason": None,
            "is_synthetic_rehearsal": True,
            "governance_disclaimer": "Synthetic rehearsal executed on disposable workspace. Zero real project modification.",
        }
        self._save_journal(journal_dir, journal_record)

        # 6. Preserve pre-write backups with cryptographic verification
        journal_record["state"] = "staging"
        for f in cs.files:
            validate_safe_workspace_path(f.path)
            target_file = validate_workspace_path(ws_root, f.path)
            if target_file.is_file():
                backup_file = before_dir / f.path
                backup_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target_file, backup_file)
                backup_sha = compute_file_digest(backup_file)
                if backup_sha != f.source_sha256:
                    raise CodingConflict(
                        f"Pre-write backup hash mismatch for '{f.path}': expected {f.source_sha256}, got {backup_sha}"
                    )
                journal_record["backups"][f.path] = {
                    "source_sha256": f.source_sha256,
                    "backup_sha256": backup_sha,
                    "rel_path": str(Path("before") / f.path).replace("\\", "/"),
                }
            else:
                journal_record["backups"][f.path] = {
                    "source_sha256": "absent",
                    "backup_sha256": None,
                    "rel_path": None,
                }
        self._save_journal(journal_dir, journal_record)

        # 7. File staging step
        staging_dir = ws_root / ".skyra-rehearsal-staging"
        staging_dir.mkdir(parents=True, exist_ok=True)
        staged_files: List[Dict[str, Any]] = []

        try:
            for idx, f in enumerate(cs.files):
                staged_path = staging_dir / f.path
                staged_path.parent.mkdir(parents=True, exist_ok=True)

                content = f.after
                if simulate_corrupt_staging:
                    content = "# CORRUPTED CONTENT #"

                # Write raw bytes to avoid Windows CRLF translation drift
                staged_path.write_bytes(content.encode("utf-8"))
                staged_digest = compute_file_digest(staged_path)

                if staged_digest != f.proposed_sha256:
                    raise CodingConflict(
                        f"Staging digest mismatch for '{f.path}': expected {f.proposed_sha256}, got {staged_digest}"
                    )

                staged_files.append({"path": f.path, "staged_file": staged_path, "sha256": staged_digest})
                journal_record["staged"].append(f.path)
                self._save_journal(journal_dir, journal_record)

            journal_record["state"] = "staged"
            self._save_journal(journal_dir, journal_record)

            # 8. Replacement step with simulated failure injection
            journal_record["state"] = "replacing"
            self._save_journal(journal_dir, journal_record)

            written_paths: List[str] = []
            for idx, item in enumerate(staged_files):
                rel_path = item["path"]
                staged_file = item["staged_file"]

                # Failure injection point
                if fail_at_file_index is not None and idx == fail_at_file_index:
                    journal_record["state"] = "partially_applied"
                    journal_record["failed_at"] = rel_path
                    journal_record["failure_reason"] = f"Simulated crash at file index {idx}: {rel_path}"
                    self._save_journal(journal_dir, journal_record)
                    raise RuntimeError(f"Simulated rehearsal crash at file index {idx}: {rel_path}")

                target_file = validate_workspace_path(ws_root, rel_path)
                target_file.parent.mkdir(parents=True, exist_ok=True)

                # Recheck baseline before write
                expected_before = baseline_map.get(rel_path)
                if expected_before and expected_before != "absent":
                    check_source_baseline(ws_root, {rel_path: expected_before})

                # Atomic replacement on same volume via os.replace
                tmp_replace_target = target_file.parent / f".tmp_{target_file.name}.rehearse"
                shutil.copy2(staged_file, tmp_replace_target)
                os.replace(tmp_replace_target, target_file)

                # Post-write hash verification
                written_digest = compute_file_digest(target_file)
                if written_digest != item["sha256"]:
                    raise CodingConflict(
                        f"Post-write hash mismatch for '{rel_path}': expected {item['sha256']}, got {written_digest}"
                    )

                written_paths.append(rel_path)
                journal_record["written"].append(rel_path)
                self._save_journal(journal_dir, journal_record)

            # 9. Successful completion
            journal_record["state"] = "delivered"
            self._save_journal(journal_dir, journal_record)

            # Cleanup staging directory
            shutil.rmtree(staging_dir, ignore_errors=True)

            return {
                "rehearsal_id": journal_record["rehearsal_id"],
                "change_set_id": change_set_id,
                "state": "delivered",
                "display_status": "rehearsal_completed",
                "user_facing_summary": "Synthetic rehearsal completed — original source files unchanged.",
                "source_files_modified": False,
                "staged_count": len(staged_files),
                "written_files": written_paths,
                "verified": True,
                "journal_record": journal_dir.name,
                "disclaimer": "Rehearsal completed inside synthetic workspace. Real user source code untouched.",
            }

        except Exception as exc:
            logger.warning(f"Rehearsal error or injected crash: {exc}")
            shutil.rmtree(staging_dir, ignore_errors=True)
            if journal_record["state"] != "partially_applied":
                journal_record["state"] = "failed"
                journal_record["failure_reason"] = str(exc)
            self._save_journal(journal_dir, journal_record)
            raise

    def inspect_rehearsal_recovery(
        self,
        actor: str,
        change_set_id: str,
        target_workspace: Path | str,
    ) -> Dict[str, Any]:
        """Non-destructively inspect workspace state, pre-write backups, and journal to classify interrupted rehearsal."""
        ws_root = self._verify_synthetic_destination(target_workspace)
        cs = self.change_set_service.get_change_set(change_set_id, actor=actor)
        if not cs:
            raise CodingConflict(f"Change set '{change_set_id}' not found")

        journal_dir = self.evidence_root / f"rehearsal-{change_set_id}"
        if not journal_dir.is_dir():
            return {
                "change_set_id": change_set_id,
                "classification": "evidence_unavailable",
                "reason": "Rehearsal journal directory missing",
            }

        journal_file = journal_dir / "journal.json"
        if not journal_file.is_file():
            return {
                "change_set_id": change_set_id,
                "classification": "evidence_unavailable",
                "reason": "journal.json missing",
            }

        try:
            journal_record = json.loads(journal_file.read_text(encoding="utf-8"))
        except Exception:
            return {
                "change_set_id": change_set_id,
                "classification": "evidence_unavailable",
                "reason": "journal.json corrupted",
            }

        before_dir = journal_dir / "before"
        baseline_map = {f.path: f.source_sha256 for f in cs.files}
        target_map = {f.path: f.proposed_sha256 for f in cs.files}
        all_paths = sorted(set(list(baseline_map.keys()) + list(target_map.keys())))

        match_target = 0
        match_baseline = 0
        diverged_paths: List[str] = []
        corrupted_backups: List[str] = []

        file_inspections: Dict[str, Any] = {}

        for path in all_paths:
            target_file = validate_workspace_path(ws_root, path)
            actual_sha = compute_file_digest(target_file)
            expected_target = target_map.get(path)
            expected_baseline = baseline_map.get(path)

            # Check backup integrity for this file
            backup_file = before_dir / path
            backup_intact = True
            if expected_baseline and expected_baseline != "absent":
                if not backup_file.is_file():
                    backup_intact = False
                    corrupted_backups.append(path)
                else:
                    backup_sha = compute_file_digest(backup_file)
                    if backup_sha != expected_baseline:
                        backup_intact = False
                        corrupted_backups.append(path)

            file_status = "unknown"
            if actual_sha == expected_target:
                match_target += 1
                file_status = "tested_version"
            elif actual_sha == expected_baseline:
                match_baseline += 1
                file_status = "baseline_version"
            else:
                diverged_paths.append(path)
                file_status = "source_diverged"

            file_inspections[path] = {
                "current_sha256": actual_sha,
                "expected_baseline": expected_baseline,
                "expected_target": expected_target,
                "file_status": file_status,
                "backup_intact": backup_intact,
            }

        total = len(all_paths)
        if len(diverged_paths) > 0:
            classification = "source_diverged"
        elif len(corrupted_backups) > 0:
            classification = "evidence_unavailable"
        elif match_target == total:
            classification = "tested_version"
        elif match_baseline == total:
            classification = "baseline_version"
        else:
            classification = "partially_delivered"

        return {
            "change_set_id": change_set_id,
            "classification": classification,
            "total_files": total,
            "matches_target": match_target,
            "matches_baseline": match_baseline,
            "diverged": len(diverged_paths),
            "diverged_files": diverged_paths,
            "corrupted_backups": corrupted_backups,
            "file_inspections": file_inspections,
            "journal_state": journal_record.get("state"),
            "written_files": journal_record.get("written", []),
            "failed_at": journal_record.get("failed_at"),
            "failure_reason": journal_record.get("failure_reason"),
            "recovery_record": journal_dir.name,
        }

    def recover(
        self,
        actor: str,
        change_set_id: str,
        target_workspace: Path | str,
    ) -> Dict[str, Any]:
        """Safely restore synthetic workspace back to pre-write baseline using backups.

        CRITICAL REQUIREMENT (Section 15):
        Rollback must NEVER overwrite unknown, diverged changes!
        Before restoring a backup, check current disk content identity. If a destination file
        has diverged independently from both the proposed change and baseline, recovery is
        BLOCKED, preserving the diverged file and evidence for manual review.
        """
        ws_root = self._verify_synthetic_destination(target_workspace)
        inspection = self.inspect_rehearsal_recovery(actor, change_set_id, ws_root)

        journal_dir = self.evidence_root / f"rehearsal-{change_set_id}"
        before_dir = journal_dir / "before"
        journal_record = self._load_journal(journal_dir)

        # 1. Divergence Check: If any file has diverged independently, block automated rollback
        if inspection["diverged"] > 0:
            journal_record["state"] = "recovery_blocked"
            journal_record["blocked_reason"] = (
                f"Source files {inspection['diverged_files']} diverged independently after rehearsal crash. "
                "Automated overwrite blocked to prevent data loss."
            )
            self._save_journal(journal_dir, journal_record)
            return {
                "change_set_id": change_set_id,
                "recovery_status": "recovery_blocked",
                "classification": "source_diverged",
                "diverged_files": inspection["diverged_files"],
                "reason": "Source file diverged independently; automated rollback blocked under Section 15.",
                "manual_intervention_required": True,
            }

        # 2. Corrupt Backup Check: If backups are corrupted, block automated rollback
        if inspection.get("corrupted_backups"):
            journal_record["state"] = "recovery_blocked"
            journal_record["blocked_reason"] = (
                f"Pre-write backups {inspection['corrupted_backups']} corrupted or missing. "
                "Automated rollback blocked to prevent invalid restoration."
            )
            self._save_journal(journal_dir, journal_record)
            return {
                "change_set_id": change_set_id,
                "recovery_status": "recovery_blocked",
                "classification": "evidence_unavailable",
                "corrupted_backups": inspection["corrupted_backups"],
                "reason": "Pre-write backup integrity verification failed.",
                "manual_intervention_required": True,
            }

        restored_files: List[str] = []

        if inspection["classification"] in ("partially_delivered", "tested_version"):
            journal_record["state"] = "recovering"
            self._save_journal(journal_dir, journal_record)

            # Roll back written files using verified before backups
            for rel_path in journal_record.get("written", []):
                backup_file = before_dir / rel_path
                target_file = validate_workspace_path(ws_root, rel_path)

                if backup_file.is_file():
                    # Re-verify backup digest before restoring
                    backup_sha = compute_file_digest(backup_file)
                    cs = self.change_set_service.get_change_set(change_set_id, actor=actor)
                    base_sha = next((f.source_sha256 for f in cs.files if f.path == rel_path), None)
                    if base_sha and backup_sha != base_sha:
                        raise CodingConflict(f"Corrupt backup for '{rel_path}': expected {base_sha}, got {backup_sha}")

                    shutil.copy2(backup_file, target_file)
                    restored_files.append(rel_path)
                elif not backup_file.exists() and target_file.exists():
                    # If file was newly created during rehearsal, remove it
                    target_file.unlink(missing_ok=True)
                    restored_files.append(rel_path)

            journal_record["state"] = "recovered"
            journal_record["restored_files"] = restored_files
            self._save_journal(journal_dir, journal_record)

            return {
                "change_set_id": change_set_id,
                "recovery_status": "recovered_to_baseline",
                "restored_files": restored_files,
                "previous_classification": inspection["classification"],
                "journal_record": journal_dir.name,
                "manual_intervention_required": False,
            }
        elif inspection["classification"] == "baseline_version":
            return {
                "change_set_id": change_set_id,
                "recovery_status": "already_at_baseline",
                "restored_files": [],
                "previous_classification": "baseline_version",
                "manual_intervention_required": False,
            }
        else:
            return {
                "change_set_id": change_set_id,
                "recovery_status": "manual_intervention_required",
                "classification": inspection["classification"],
                "reason": inspection.get("reason", "Evidence unavailable or recovery blocked"),
                "manual_intervention_required": True,
            }

    def _save_journal(self, journal_dir: Path, record: Dict[str, Any]) -> None:
        """Atomically persist journal record with flush and fsync for durability (Section 14)."""
        journal_file = journal_dir / "journal.json"
        tmp_file = journal_dir / ".journal.json.tmp"
        with open(tmp_file, "w", encoding="utf-8") as f:
            f.write(json.dumps(record, indent=2))
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass  # Fallback for systems where fsync is unsupported on temp files
        os.replace(tmp_file, journal_file)

    def _load_journal(self, journal_dir: Path) -> Dict[str, Any]:
        journal_file = journal_dir / "journal.json"
        if not journal_file.is_file():
            raise CodingConflict("Rehearsal journal file not found")
        return json.loads(journal_file.read_text(encoding="utf-8"))
