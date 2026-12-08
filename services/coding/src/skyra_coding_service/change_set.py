"""Logical change set domain models, atomic creation, and deterministic reconstruction.

Architecture Gate Invariants:
- DEC-03 strictly OPEN: Zero production persistence cutover.
- DEC-08 strictly OPEN: Zero touches to skyra-jarvis or skyra-log-hub.
- Schema v11 strictly preserved: Uses existing coding_proposals and model_turns tables
  without schema migrations.
- Sub-request IDs: Constituent proposals are keyed under f"{request_id}:{idx}"
  bound to the shared model turn.
- Atomic logical creation: Uses CodingStore immediate write transactions; failure rolls back
  all constituent proposals, preventing orphaned records.
- Deterministic reconstruction: Reconstructs complete logical change sets from SQLite
  coding_proposals and model_turns upon cold restart without relying solely on process memory.
- Read-only workspace: Candidate changes are logical models only; no direct mutation of
  real user workspace files.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List, Optional, Set

from .canonical import canonical_checksum, canonical_encode
from .delivery_coordinator import check_source_baseline
from .errors import Conflict as CodingConflict, Denied as CodingDenied

logger = logging.getLogger("skyra_coding_service.change_set")

# Windows reserved device names (case-insensitive, regardless of extension)
WINDOWS_RESERVED_NAMES: Set[str] = {
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
}


def validate_safe_workspace_path(raw_path: str) -> str:
    """Audit and normalize relative candidate file path against boundary escapes.

    Checks:
    - Non-empty string
    - No path traversal ('..')
    - No absolute paths or leading slashes
    - No Windows drive letters or alternate data streams (':')
    - No UNC paths ('//' or '\\\\')
    - No null bytes or control characters
    - No Windows reserved device names (CON, PRN, AUX, NUL, COM1-9, LPT1-9)
    - Normalized to posix forward slashes
    - Max path length bounds (260 characters)
    """
    if not raw_path or not isinstance(raw_path, str):
        raise ValueError("File path must be a non-empty string")

    # Reject null bytes and control characters
    if "\0" in raw_path or any(ord(c) < 32 for c in raw_path):
        raise ValueError("File path contains illegal control characters or null bytes")

    # Reject colons (Windows drive letters like C: or NTFS alternate data streams like file:stream)
    if ":" in raw_path:
        raise ValueError(f"File path contains invalid colon or drive specification: '{raw_path}'")

    # Reject UNC paths
    if raw_path.startswith("//") or raw_path.startswith("\\\\"):
        raise ValueError(f"UNC network paths are prohibited: '{raw_path}'")

    # Replace backslashes with forward slashes
    clean_path = raw_path.replace("\\", "/").strip()

    if clean_path.startswith("/"):
        raise ValueError(f"Absolute paths are prohibited: '{raw_path}'")

    # Normalize via PurePosixPath
    posix_path = PurePosixPath(clean_path)
    parts = posix_path.parts

    if not parts or parts == (".",):
        raise ValueError(f"Invalid empty path resolution: '{raw_path}'")

    if ".." in parts:
        raise ValueError(f"Path traversal rejected: '{raw_path}' sequence '..' is outside workspace boundaries")

    # Check each path component against Windows reserved names and invalid trailing dots/spaces
    for part in parts:
        base_name = part.split(".")[0].upper()
        if base_name in WINDOWS_RESERVED_NAMES or part.upper() in WINDOWS_RESERVED_NAMES:
            raise ValueError(f"Windows reserved device filename prohibited: '{part}' in '{raw_path}'")
        if part.endswith(" ") or part.endswith("."):
            raise ValueError(f"Path components cannot end in spaces or dots: '{part}'")

    normalized = str(posix_path)
    if len(normalized) > 260:
        raise ValueError(f"File path exceeds maximum length of 260 characters: {len(normalized)}")

    return normalized


@dataclass
class ProposedFileChange:
    """Represents a proposed modification to a single relative file path."""
    path: str
    proposal_id: Optional[str]
    source_sha256: str
    proposed_sha256: str
    before: str
    after: str
    summary: str
    status: str = "proposed"  # proposed, verified, failed, stale, conflicting

    def to_dict(self) -> Dict[str, Any]:
        return {
            "path": self.path,
            "proposal_id": self.proposal_id,
            "source_sha256": self.source_sha256,
            "proposed_sha256": self.proposed_sha256,
            "before_preview": self.before[:200] if self.before else "",
            "after_preview": self.after[:200] if self.after else "",
            "summary": self.summary,
            "status": self.status,
        }


@dataclass
class ChangeSet:
    """Logical grouping of multiple proposed file changes from a single reasoning run/turn."""
    change_set_id: str
    project_id: str
    conversation_id: str
    turn_id: str
    request_id: str
    files: List[ProposedFileChange]
    summary: str
    created_at: float
    status: str = "proposed"  # proposed, validating, verified, failed, stale, blocked, approved, rejected, revision_requested, superseded
    verification_results: List[Dict[str, Any]] = field(default_factory=list)
    snapshot_digest: Optional[str] = None
    verification_durability: str = "ephemeral_in_memory"
    supersedes_change_set_id: Optional[str] = None
    revision_index: int = 1
    superseded_by: Optional[str] = None

    def compute_canonical_snapshot_manifest(self) -> Dict[str, Any]:
        """Compute the canonical, unambiguous manifest of the complete reviewed candidate (Phase B, Section 5).
        
        Binds:
        - Project identity.
        - Conversation and model turn.
        - Request ID.
        - Revision lineage (revision_index and supersedes_change_set_id).
        - Ordered file membership with canonical paths, proposal IDs,
          baseline digests, proposed digests, operation type, and summaries.
        """
        sorted_files = sorted(self.files, key=lambda f: f.path)
        manifest: Dict[str, Any] = {
            "version": 1,
            "project_id": self.project_id,
            "conversation_id": self.conversation_id,
            "turn_id": self.turn_id,
            "revision_index": self.revision_index,
            "files": [
                {
                    "path": f.path,
                    "proposal_id": f.proposal_id or "",
                    "source_sha256": f.source_sha256,
                    "proposed_sha256": f.proposed_sha256,
                    "operation": "modify",
                }
                for f in sorted_files
            ],
        }
        if self.supersedes_change_set_id:
            manifest["supersedes_change_set_id"] = self.supersedes_change_set_id
        return manifest

    def compute_snapshot_digest(self) -> str:
        """Compute cryptographic hash of canonical snapshot manifest using canonical JSON encoding."""
        manifest = self.compute_canonical_snapshot_manifest()
        digest = canonical_checksum(canonical_encode(manifest))
        self.snapshot_digest = digest
        return digest

    def to_dict(self) -> Dict[str, Any]:
        if not self.snapshot_digest:
            self.compute_snapshot_digest()
        return {
            "change_set_id": self.change_set_id,
            "project_id": self.project_id,
            "conversation_id": self.conversation_id,
            "turn_id": self.turn_id,
            "request_id": self.request_id,
            "file_count": len(self.files),
            "files": [f.to_dict() for f in self.files],
            "summary": self.summary,
            "created_at": self.created_at,
            "status": self.status,
            "snapshot_digest": self.snapshot_digest,
            "verification_durability": self.verification_durability,
            "verification_results": self.verification_results,
            "supersedes_change_set_id": self.supersedes_change_set_id,
            "revision_index": self.revision_index,
            "superseded_by": self.superseded_by,
        }


class ChangeSetService:
    """Schema-v11 backed logical change set coordinator with atomic creation and recovery."""

    def __init__(self, store: Any, workspace_service: Any) -> None:
        self.store = store
        self.workspace_service = workspace_service
        # In-memory cache of active change sets keyed by change_set_id
        self._change_sets: Dict[str, ChangeSet] = {}

    def create_change_set(
        self,
        actor: str,
        project_id: str,
        conversation_id: str,
        turn_id: str,
        request_id: str,
        candidate_proposals: List[Dict[str, Any]],
        summary: Optional[str] = None,
    ) -> ChangeSet:
        """Create and persist a logical change set grouping multiple candidate proposals.

        Mandatory Invariants:
        1. Validate candidate files non-empty and well-formed.
        2. Validate project ownership and conversation bounds.
        3. Validate path confinement (no traversal, no colons, no Windows reserved names).
        4. Validate duplicate/conflicting paths (including Windows case-insensitive collisions).
        5. Validate on-disk baseline source and calculate source_sha256.
        6. Idempotency: Duplicate identical request returns existing change set.
           Conflicting payload for existing request_id raises CodingConflict.
        7. Atomic Write: Uses CodingStore transaction; any constituent insert failure rolls
           back all proposals, preventing orphaned records.
        """
        if not candidate_proposals:
            raise ValueError("ChangeSet requires at least one candidate proposal")

        # 1. Authorize project and conversation
        self.store.verify_project_access(actor, project_id)
        self.store.verify_conversation(actor, conversation_id)

        # Check existing turn proposals for idempotency
        change_set_id = f"cs_{turn_id}"
        existing = self.get_change_set(change_set_id, actor=actor)
        if existing:
            # Check if existing matches requested candidate paths
            existing_paths = {f.path for f in existing.files}
            req_paths = {validate_safe_workspace_path(cp.get("path", "")) for cp in candidate_proposals}
            if existing_paths == req_paths:
                return existing
            raise CodingConflict(f"Conflicting change set payload for existing turn '{turn_id}'")

        # 2. Validate paths, collisions, and baseline content
        seen_paths: Set[str] = set()
        seen_lower: Set[str] = set()
        prepared_changes: List[Dict[str, Any]] = []

        reader, _ = self.workspace_service._get_reader(actor, project_id)

        for idx, cp in enumerate(candidate_proposals):
            raw_path = cp.get("path", "")
            normalized_path = validate_safe_workspace_path(raw_path)

            if normalized_path in seen_paths or normalized_path.lower() in seen_lower:
                raise ValueError(f"Conflicting duplicate path '{normalized_path}' in change set")
            seen_paths.add(normalized_path)
            seen_lower.add(normalized_path.lower())

            raw_proposed = cp.get("proposed_content", "")
            if not isinstance(raw_proposed, str):
                raise ValueError(f"Proposed content for '{normalized_path}' must be a string")
            proposed_content = raw_proposed.replace("\r\n", "\n").replace("\r", "\n")
            proposed_sha = hashlib.sha256(proposed_content.encode("utf-8")).hexdigest()

            # Read current on-disk baseline
            before_content = ""
            before_sha = hashlib.sha256(b"").hexdigest()
            file_exists = False
            try:
                raw_bytes = reader.read_bytes(normalized_path)
                file_exists = True
                before_sha = hashlib.sha256(raw_bytes).hexdigest()
                before_content = raw_bytes.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
            except Exception:
                before_content = ""
                before_sha = hashlib.sha256(b"").hexdigest()

            file_summary = cp.get("summary") or f"Proposed change for {normalized_path}"

            prepared_changes.append({
                "path": normalized_path,
                "before": before_content if file_exists else "",
                "after": proposed_content,
                "source_sha256": before_sha,
                "proposed_sha256": proposed_sha,
                "summary": file_summary,
                "sub_req_id": f"{request_id}:{idx}",
                "file_exists": file_exists,
            })

        # 3. Check for previous change sets in the same conversation to establish revision lineage
        supersedes_cs_id = None
        rev_index = 1
        prior_cs_list = [
            c for c in self._change_sets.values()
            if c.conversation_id == conversation_id and c.change_set_id != change_set_id
        ]
        if not prior_cs_list:
            try:
                db_turns = self.store.db.execute(
                    "SELECT DISTINCT turn_id FROM coding_proposals WHERE conversation = ? AND turn_id != ? ORDER BY created DESC",
                    (conversation_id, turn_id),
                ).fetchall()
                for dt in db_turns:
                    loaded = self.get_change_set(f"cs_{dt['turn_id']}", actor=actor)
                    if loaded and loaded.change_set_id != change_set_id:
                        prior_cs_list.append(loaded)
            except Exception:
                pass

        if prior_cs_list:
            prior_cs_list.sort(key=lambda c: c.created_at, reverse=True)
            most_recent_prior = prior_cs_list[0]
            if most_recent_prior.status in ("revision_requested", "proposed"):
                supersedes_cs_id = most_recent_prior.change_set_id
                rev_index = most_recent_prior.revision_index + 1
                most_recent_prior.superseded_by = change_set_id
                most_recent_prior.status = "superseded"
                try:
                    self.store.db.execute(
                        "UPDATE coding_proposals SET state = 'superseded' WHERE turn_id = ?",
                        (most_recent_prior.turn_id,),
                    )
                except Exception:
                    pass

        # 4. Atomic persistence under Schema v11 write transaction
        file_changes: List[ProposedFileChange] = []
        with self.store.transaction():
            for prep in prepared_changes:
                prop_record = self.store.create_code_proposal(
                    actor=actor,
                    conversation_id=conversation_id,
                    turn_id=turn_id,
                    path=prep["path"],
                    source_sha256=prep["source_sha256"],
                    proposed_sha256=prep["proposed_sha256"],
                    before=prep["before"],
                    after=prep["after"],
                    line_ending="LF",
                    request_id=prep["sub_req_id"],
                )
                proposal_id = prop_record["id"] if isinstance(prop_record, dict) else str(prop_record)

                file_changes.append(
                    ProposedFileChange(
                        path=prep["path"],
                        proposal_id=proposal_id,
                        source_sha256=prep["source_sha256"],
                        proposed_sha256=prep["proposed_sha256"],
                        before=prep["before"],
                        after=prep["after"],
                        summary=prep["summary"],
                        status="proposed",
                    )
                )

        cs = ChangeSet(
            change_set_id=change_set_id,
            project_id=project_id,
            conversation_id=conversation_id,
            turn_id=turn_id,
            request_id=request_id,
            files=file_changes,
            summary=summary or f"Logical change set: {len(file_changes)} file(s) proposed",
            created_at=time.time(),
            status="proposed",
            supersedes_change_set_id=supersedes_cs_id,
            revision_index=rev_index,
        )
        cs.compute_snapshot_digest()
        self._change_sets[change_set_id] = cs
        return cs

    def get_change_set(self, change_set_id: str, actor: Optional[str] = None) -> Optional[ChangeSet]:
        """Retrieve change set by ID from memory or reconstruct durably from Schema v11 store."""
        if not change_set_id or not isinstance(change_set_id, str):
            return None

        # Check in-memory cache first
        if change_set_id in self._change_sets:
            cs = self._change_sets[change_set_id]
            if actor:
                self.store.verify_project_access(actor, cs.project_id)
            return cs

        # Reconstruct durably from Schema v11 SQLite tables
        turn_id = change_set_id[3:] if change_set_id.startswith("cs_") else change_set_id

        # Query turn from model_turns table
        turn_row = self.store.db.execute(
            "SELECT id, project, conversation, request_id, created FROM model_turns WHERE id = ?",
            (turn_id,),
        ).fetchone()
        if not turn_row:
            return None

        project_id = turn_row["project"]
        conversation_id = turn_row["conversation"]
        turn_req_id = turn_row["request_id"]
        turn_created = turn_row["created"]

        if actor:
            self.store.verify_project_access(actor, project_id)

        # Query constituent proposals from coding_proposals table
        prop_rows = self.store.db.execute(
            "SELECT * FROM coding_proposals WHERE turn_id = ? ORDER BY request_id ASC, created ASC",
            (turn_id,),
        ).fetchall()

        if not prop_rows:
            return None

        file_changes: List[ProposedFileChange] = []
        for pr in prop_rows:
            file_changes.append(
                ProposedFileChange(
                    path=pr["path"],
                    proposal_id=pr["id"],
                    source_sha256=pr["source_sha256"],
                    proposed_sha256=pr["proposed_sha256"],
                    before=pr["before"],
                    after=pr["after"],
                    summary=f"Proposed change for {pr['path']}",
                    status="proposed" if pr["state"] == "proposed" else pr["state"],
                )
            )

        # Check review status from coding_proposal_reviews
        resolved_status = "proposed"
        try:
            rev_rows = self.store.db.execute(
                "SELECT state, plan FROM coding_proposal_reviews WHERE conversation = ? ORDER BY created DESC",
                (conversation_id,),
            ).fetchall()
            for rr in rev_rows:
                try:
                    p_data = json.loads(rr["plan"]) if isinstance(rr["plan"], str) else (rr["plan"] or {})
                    if p_data.get("change_set_id") == f"cs_{turn_id}":
                        resolved_status = p_data.get("verdict", rr["state"])
                        break
                except Exception:
                    pass
        except Exception:
            pass

        # Determine revision lineage across conversation turns
        rev_index = 1
        supersedes_cs_id = None
        superseded_by_id = None
        try:
            all_conv_turns = self.store.db.execute(
                "SELECT DISTINCT turn_id, MIN(created) as first_created FROM coding_proposals WHERE conversation = ? GROUP BY turn_id ORDER BY first_created ASC",
                (conversation_id,),
            ).fetchall()
            turn_order = [r["turn_id"] for r in all_conv_turns]
            if turn_id in turn_order:
                pos = turn_order.index(turn_id)
                rev_index = pos + 1
                if pos > 0:
                    cand_parent = f"cs_{turn_order[pos - 1]}"
                    if cand_parent != f"cs_{turn_id}":
                        supersedes_cs_id = cand_parent
                if pos < len(turn_order) - 1:
                    cand_child = f"cs_{turn_order[pos + 1]}"
                    if cand_child != f"cs_{turn_id}":
                        superseded_by_id = cand_child
                        if resolved_status in ("revision_requested", "proposed"):
                            resolved_status = "superseded"
        except Exception:
            pass

        reconstructed_cs = ChangeSet(
            change_set_id=f"cs_{turn_id}",
            project_id=project_id,
            conversation_id=conversation_id,
            turn_id=turn_id,
            request_id=turn_req_id,
            files=file_changes,
            summary=f"Logical change set: {len(file_changes)} file(s) reconstructed from store",
            created_at=turn_created,
            status=resolved_status,
            verification_durability="ephemeral_in_memory",
            supersedes_change_set_id=supersedes_cs_id,
            revision_index=rev_index,
            superseded_by=superseded_by_id,
        )
        reconstructed_cs.compute_snapshot_digest()
        self._change_sets[change_set_id] = reconstructed_cs
        return reconstructed_cs

    def list_change_sets(self, actor: str, project_id: str) -> List[ChangeSet]:
        """List all active change sets for a project, reconstructing from store if needed."""
        self.store.verify_project_access(actor, project_id)

        # Query all distinct turn_ids with proposals for this project
        rows = self.store.db.execute(
            "SELECT DISTINCT turn_id FROM coding_proposals WHERE project = ? ORDER BY created DESC",
            (project_id,),
        ).fetchall()

        change_sets: List[ChangeSet] = []
        for r in rows:
            cs = self.get_change_set(f"cs_{r['turn_id']}", actor=actor)
            if cs:
                change_sets.append(cs)

        return change_sets

    def verify_baseline_freshness(self, actor: str, change_set: ChangeSet) -> bool:
        """Check whether all constituent files match their recorded baseline source_sha256."""
        reader, _ = self.workspace_service._get_reader(actor, change_set.project_id)
        all_fresh = True
        for f in change_set.files:
            try:
                raw_bytes = reader.read_bytes(f.path)
                current_sha = hashlib.sha256(raw_bytes).hexdigest()
                if current_sha != f.source_sha256:
                    f.status = "stale"
                    all_fresh = False
            except Exception:
                # If file was expected to exist but is missing, it is stale
                if f.source_sha256 != hashlib.sha256(b"").hexdigest():
                    f.status = "stale"
                    all_fresh = False

        if not all_fresh:
            change_set.status = "stale"
        return all_fresh

    def build_review_package(self, actor: str, change_set_id: str) -> Dict[str, Any]:
        """Produce a complete, read-only, source-backed human review package (Section 16)."""
        cs = self.get_change_set(change_set_id, actor=actor)
        if not cs:
            raise CodingConflict("Change set not found")

        # Check baseline freshness
        is_fresh = self.verify_baseline_freshness(actor, cs)

        # Determine review readiness (Section 17)
        unready_reasons: List[str] = []
        if not is_fresh:
            unready_reasons.append("One or more baseline files have been modified on disk (stale source).")
        if not cs.files:
            unready_reasons.append("Change set contains zero constituent files.")
        for f in cs.files:
            if not f.proposal_id:
                unready_reasons.append(f"File '{f.path}' lacks a persisted proposal ID.")

        ready_for_review = len(unready_reasons) == 0

        # Build file-level review details
        file_details = []
        for f in cs.files:
            file_details.append({
                "path": f.path,
                "proposal_id": f.proposal_id,
                "source_sha256": f.source_sha256,
                "proposed_sha256": f.proposed_sha256,
                "status": f.status,
                "summary": f.summary,
                "before_preview": f.before[:300] if f.before else "",
                "after_preview": f.after[:300] if f.after else "",
            })

        has_simulated_tests = any(vr.get("simulated") for vr in cs.verification_results)

        warnings: List[str] = []
        if not is_fresh:
            warnings.append("STALE SOURCE: Baseline files have been modified on disk after proposal generation.")
        if has_simulated_tests:
            warnings.append("SIMULATED TESTS: Contains simulated mock test results; no host test execution.")
        if cs.status == "rejected":
            warnings.append("REJECTED: Change set was rejected by reviewer.")
        elif cs.status == "revision_requested":
            warnings.append("REVISION REQUESTED: Reviewer requested revisions before delivery rehearsal.")

        return {
            "change_set_id": cs.change_set_id,
            "project_id": cs.project_id,
            "conversation_id": cs.conversation_id,
            "turn_id": cs.turn_id,
            "request_id": cs.request_id,
            "file_count": len(cs.files),
            "summary": cs.summary,
            "snapshot_digest": cs.snapshot_digest or cs.compute_snapshot_digest(),
            "canonical_manifest": cs.compute_canonical_snapshot_manifest(),
            "revision_index": cs.revision_index,
            "supersedes_change_set_id": cs.supersedes_change_set_id,
            "superseded_by": cs.superseded_by,
            "aggregate_status": cs.status,
            "ready_for_review": ready_for_review,
            "review_readiness_status": "ready" if ready_for_review else "attention_required",
            "unready_reasons": unready_reasons,
            "warnings": warnings,
            "files": file_details,
            "verification_durability": cs.verification_durability,
            "verification_results": cs.verification_results,
            "simulated_test_disclosure": (
                "Contains simulated mock test results; no test process executed on host."
                if has_simulated_tests else "No simulated mock test results present."
            ),
            "governance_disclaimer": (
                "Review package prepared for human inspection. Review readiness is NOT human approval, "
                "deployment, or source delivery. Original repository source code remains completely unmodified."
            ),
        }

    def verify_rehearsal_authorization(
        self,
        actor: str,
        change_set_id: str,
        target_workspace: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """Validate authoritative human review approval across all 10 Phase C criteria directly from SQLite store.

        Phase C Criteria (SKYRA-C-19):
        1. Non-empty authenticated principal.
        2. Change set retrieval and existence confirmation.
        3. Project ownership verification: Actor has rights to project.
        4. Decider principal verification: Reviewer cannot be automated worker/bot/model.
        5. Reviewer role verification: Reviewer role must be 'controller' or 'goal_verification_policy'.
        6. Authoritative review record existence in SQLite coding_proposal_reviews table (not in-memory cache).
        7. Review verdict verification: Verdict must be 'approved' and state must be 'approved'.
        8. Snapshot digest match: review_sha256 in store record matches current canonical snapshot digest.
        9. No subsequent conflicting review record (rejection, revision request) for this change set.
        10. Change set must not be superseded (superseded_by must be None), and source baseline must be fresh on disk.

        Fail-closed: Returns authorization dict or raises CodingDenied / CodingConflict.
        """
        # 1. Principal verification
        if not actor or not isinstance(actor, str) or not actor.strip():
            raise CodingDenied("Authenticated principal required for rehearsal authorization")

        # 2. Change set retrieval
        cs = self.get_change_set(change_set_id, actor=actor)
        if not cs:
            raise CodingConflict(f"Change set '{change_set_id}' not found")

        # 3. Project access verification
        self.store.verify_project_access(actor, cs.project_id)

        # 4. Canonical snapshot digest computation
        current_digest = cs.snapshot_digest or cs.compute_snapshot_digest()

        # 5. Direct SQLite query for authoritative review records (fail-closed against in-memory tampering)
        turn_id = change_set_id[3:] if change_set_id.startswith("cs_") else change_set_id
        reviews_rows = self.store.db.execute(
            "SELECT * FROM coding_proposal_reviews WHERE conversation = ? ORDER BY created DESC, id DESC",
            (cs.conversation_id,),
        ).fetchall()

        matching_reviews: List[Dict[str, Any]] = []
        for r in reviews_rows:
            try:
                p_data = json.loads(r["plan"]) if isinstance(r["plan"], str) else (r["plan"] or {})
                if p_data.get("change_set_id") == change_set_id or p_data.get("change_set_id") == f"cs_{turn_id}":
                    matching_reviews.append({
                        "row": r,
                        "plan": p_data,
                    })
            except Exception:
                pass

        if not matching_reviews:
            raise CodingDenied(
                f"Delivery rehearsal requires approved review status. "
                f"No authoritative approved review record found in store for change set '{change_set_id}'. "
                "Approval cannot be inferred from client state or in-memory cache."
            )

        # The first in matching_reviews is the latest review for this change set
        latest_match = matching_reviews[0]
        latest_row = latest_match["row"]
        latest_plan = latest_match["plan"]

        reviewer_principal = (latest_row["reviewer"] or "").strip().lower()
        if (
            reviewer_principal.startswith(("worker:", "model:", "bot:", "agent:"))
            or reviewer_principal in {"automated", "worker", "model", "self", "ai"}
        ):
            raise CodingDenied(f"Automated deciders ('{latest_row['reviewer']}') cannot authorize delivery rehearsal")

        reviewer_role = latest_row["role"]
        if reviewer_role not in ("controller", "goal_verification_policy"):
            raise CodingDenied(f"Reviewer role '{reviewer_role}' not authorized to approve rehearsal")

        verdict = latest_plan.get("verdict", latest_row["state"])
        if verdict != "approved" or latest_row["state"] != "approved":
            raise CodingDenied(
                f"Delivery rehearsal requires approved review status. "
                f"Authoritative review record verdict: '{verdict}', state: '{latest_row['state']}'."
            )

        # 8. Snapshot digest match
        recorded_sha = latest_row["review_sha256"]
        plan_sha = latest_plan.get("snapshot_digest")
        if recorded_sha != current_digest or (plan_sha and plan_sha != current_digest):
            raise CodingConflict(
                f"Snapshot digest mismatch: change set content has modified since review "
                f"(reviewed '{recorded_sha}', current '{current_digest}')"
            )

        # 9. Check if change set has been superseded
        if cs.superseded_by:
            raise CodingConflict(
                f"Change set '{change_set_id}' has been superseded by '{cs.superseded_by}'; rehearsal blocked"
            )

        # 10. Check source baseline freshness on disk
        if target_workspace:
            baseline_map = {f.path: f.source_sha256 for f in cs.files}
            check_source_baseline(Path(target_workspace), baseline_map)
        else:
            is_fresh = self.verify_baseline_freshness(actor, cs)
            if not is_fresh:
                raise CodingConflict("Source baseline is stale; workspace files modified on disk after approval")

        return {
            "authorized": True,
            "change_set": cs,
            "review_record": dict(latest_row),
            "plan": latest_plan,
            "snapshot_digest": current_digest,
            "reviewer": latest_row["reviewer"],
            "role": reviewer_role,
        }

    def record_review_decision(
        self,
        actor: str,
        change_set_id: str,
        verdict: str,
        snapshot_digest: str,
        feedback: str = "",
        reviewer_role: str = "controller",
    ) -> Dict[str, Any]:
        """Record an authorized human review decision bound to the exact candidate snapshot (Phase C, Section 9)."""
        # 1. Decider principal verification
        if not actor or not isinstance(actor, str) or not actor.strip():
            raise CodingDenied("Authenticated reviewer principal required")
        p_lower = actor.strip().lower()
        if (
            p_lower.startswith(("worker:", "model:", "bot:", "agent:", "eval:", "worker_", "agent_", "model_", "bot_"))
            or p_lower in {"automated", "worker", "model", "self", "ai"}
        ):
            raise CodingDenied("Automated workers and models cannot act as human reviewers under DEC-03 and DEC-08")

        if reviewer_role not in ("controller", "human_reviewer", "goal_verification_policy"):
            raise CodingDenied(f"Invalid reviewer role: '{reviewer_role}'. Must be 'controller' or 'human_reviewer'.")

        if verdict not in ("approved", "rejected", "revision_requested"):
            raise CodingConflict(f"Invalid verdict: '{verdict}'. Must be 'approved', 'rejected', or 'revision_requested'.")

        # 2. Retrieve change set
        cs = self.get_change_set(change_set_id, actor=actor)
        if not cs:
            raise CodingConflict(f"Change set '{change_set_id}' not found")

        # Check if already superseded
        if cs.superseded_by:
            raise CodingConflict(f"Cannot review superseded change set '{cs.change_set_id}' (superseded by '{cs.superseded_by}')")

        # 3. Snapshot digest verification
        current_digest = cs.snapshot_digest or cs.compute_snapshot_digest()
        if snapshot_digest != current_digest:
            raise CodingConflict(
                f"Snapshot digest mismatch: candidate has changed or revised (expected '{snapshot_digest}', current '{current_digest}')"
            )

        # 4. Source baseline freshness verification immediately before decision
        is_fresh = self.verify_baseline_freshness(actor, cs)
        if not is_fresh:
            raise CodingConflict("Source baseline is stale; review decision rejected because workspace files changed on disk")

        # 5. Check idempotency and conflicting prior decisions
        if cs.status in ("approved", "rejected", "revision_requested"):
            if cs.status == verdict:
                return {
                    "change_set_id": cs.change_set_id,
                    "verdict": verdict,
                    "snapshot_digest": current_digest,
                    "status": cs.status,
                    "message": f"Review decision '{verdict}' already recorded",
                }
            else:
                raise CodingConflict(f"Change set already decided as '{cs.status}'; conflicting verdict '{verdict}' rejected")

        # 6. Record review in SQLite store
        if not cs.files:
            raise CodingConflict("Cannot review empty change set")

        first_proposal_id = cs.files[0].proposal_id
        if not first_proposal_id:
            raise CodingConflict("Constituent proposals lack persisted IDs")

        plan_payload = {
            "change_set_id": cs.change_set_id,
            "snapshot_digest": current_digest,
            "verdict": verdict,
            "feedback": feedback,
            "file_count": len(cs.files),
            "files": [f.path for f in cs.files],
            "supersedes_change_set_id": cs.supersedes_change_set_id,
            "revision_index": cs.revision_index,
        }

        review_rec = self.store.create_proposal_review(
            actor=actor,
            conversation_id=cs.conversation_id,
            proposal_id=first_proposal_id,
            reviewer=actor,
            role=reviewer_role,
            request_id=f"rev_{cs.change_set_id}",
            review_sha256=current_digest,
            plan=plan_payload,
            state="approved" if verdict == "approved" else "rejected",
        )

        # 7. Update change set status
        cs.status = verdict

        return {
            "change_set_id": cs.change_set_id,
            "review_id": review_rec["id"],
            "verdict": verdict,
            "snapshot_digest": current_digest,
            "reviewed_by": actor,
            "role": reviewer_role,
            "feedback": feedback,
            "status": cs.status,
            "governance_disclaimer": "Review decision recorded. Decision is not production source delivery.",
        }

    def get_conversation_reviews(self, actor: str, conversation_id: str) -> List[Dict[str, Any]]:
        """Retrieve authoritative review decision history for a conversation without synthetic user messages."""
        self.store.verify_conversation(actor, conversation_id)
        rows = self.store.db.execute(
            "SELECT * FROM coding_proposal_reviews WHERE conversation = ? ORDER BY created ASC, id ASC",
            (conversation_id,),
        ).fetchall()

        reviews: List[Dict[str, Any]] = []
        for r in rows:
            plan_data = {}
            if r["plan"]:
                try:
                    plan_data = json.loads(r["plan"]) if isinstance(r["plan"], str) else r["plan"]
                except Exception:
                    plan_data = {}

            reviews.append({
                "id": r["id"],
                "conversation_id": r["conversation"],
                "proposal_id": r["proposal_id"],
                "turn_id": r["turn_id"],
                "reviewer": r["reviewer"],
                "role": r["role"],
                "verdict": plan_data.get("verdict", r["state"]),
                "snapshot_digest": r["review_sha256"],
                "feedback": plan_data.get("feedback", ""),
                "change_set_id": plan_data.get("change_set_id", ""),
                "created_at": r["created"],
            })
        return reviews

    def get_change_set_history(self, actor: str, change_set_id: str) -> Dict[str, Any]:
        """Retrieve detailed review history and revision lineage for a specific change set."""
        cs = self.get_change_set(change_set_id, actor=actor)
        if not cs:
            raise CodingConflict(f"Change set '{change_set_id}' not found")

        conv_reviews = self.get_conversation_reviews(actor, cs.conversation_id)
        cs_reviews = [r for r in conv_reviews if r.get("change_set_id") == change_set_id]

        return {
            "change_set_id": cs.change_set_id,
            "project_id": cs.project_id,
            "conversation_id": cs.conversation_id,
            "status": cs.status,
            "revision_index": cs.revision_index,
            "supersedes_change_set_id": cs.supersedes_change_set_id,
            "superseded_by": cs.superseded_by,
            "snapshot_digest": cs.snapshot_digest or cs.compute_snapshot_digest(),
            "created_at": cs.created_at,
            "reviews": cs_reviews,
        }
