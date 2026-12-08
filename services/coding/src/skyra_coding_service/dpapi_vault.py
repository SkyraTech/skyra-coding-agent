"""Windows DPAPI Credential Vault and Safe Local Skyra Credential Importer.

Implements SKYRA-C-53 Part A:
- User-scoped Windows DPAPI encryption (CryptProtectData / CryptUnprotectData)
  stored independently of CodingStore SQLite Schema v11 (DEC-03 remains OPEN).
- Zero plaintext API keys on disk, in SQLite, in browser storage, or in logs.
- Safe read-only discovery & import of existing developer-owned credentials
  from Skyra project .env files and Windows User environment variables.
"""
from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

CRYPTPROTECT_UI_FORBIDDEN = 0x01


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def dpapi_protect(plaintext: bytes) -> bytes:
    """Encrypt bytes using current Windows user's DPAPI logon credentials."""
    if os.name != "nt":
        raise RuntimeError("Windows DPAPI is only available on Windows hosts")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(plaintext, len(plaintext))
    in_blob = _DATA_BLOB(len(plaintext), buf)
    out_blob = _DATA_BLOB()
    if not crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    ):
        raise OSError(f"CryptProtectData failed with error {ctypes.GetLastError()}")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def dpapi_unprotect(ciphertext: bytes) -> bytes:
    """Decrypt DPAPI-protected bytes for the current Windows user."""
    if os.name != "nt":
        raise RuntimeError("Windows DPAPI is only available on Windows hosts")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(ciphertext, len(ciphertext))
    in_blob = _DATA_BLOB(len(ciphertext), buf)
    out_blob = _DATA_BLOB()
    if not crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    ):
        raise OSError(f"CryptUnprotectData failed with error {ctypes.GetLastError()}")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def default_vault_path() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local_app_data) / "SkyraTech" / "CodingAgent" / "vault.dpapi.json"


class DPAPICredentialVault:
    """Independent, user-scoped DPAPI-encrypted credential vault.

    Stores encrypted credential entries outside CodingStore SQLite Schema v11.
    """

    def __init__(
        self,
        vault_path: Optional[Path] = None,
        protect_fn: Callable[[bytes], bytes] = dpapi_protect,
        unprotect_fn: Callable[[bytes], bytes] = dpapi_unprotect,
    ):
        self.vault_path = Path(vault_path) if vault_path else default_vault_path()
        self._protect = protect_fn
        self._unprotect = unprotect_fn
        self._lock = threading.RLock()

    def _read_raw(self) -> Dict[str, Any]:
        if not self.vault_path.exists():
            return {"schema_version": 1, "entries": []}
        try:
            data = json.loads(self.vault_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
                return {"schema_version": 1, "entries": []}
            return data
        except Exception as exc:
            logger.warning("Vault file unreadable or corrupted (%s); failing closed.", type(exc).__name__)
            return {"schema_version": 1, "entries": [], "corrupted": True}

    def _write_raw(self, data: Dict[str, Any]) -> None:
        self.vault_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.vault_path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp_path.replace(self.vault_path)

    def store_secret(
        self,
        *,
        actor: str,
        provider: str,
        label: str,
        api_key: str,
        source_category: str = "manual_entry",
        priority: int = 0,
        quota_scope: str = "project",
        enabled: bool = True,
    ) -> Tuple[Dict[str, Any], str]:
        """Encrypt and persist a credential. Returns (non_secret_metadata, status: 'imported'|'updated'|'duplicate')."""
        clean_actor = (actor or "default").strip()
        prov = provider.lower().strip()
        clean_label = label.strip()
        clean_key = api_key.strip()
        if not clean_actor or not prov or not clean_label or not clean_key:
            raise ValueError("Actor, provider, label, and API key must be non-empty")

        key_hash = hashlib.sha256(clean_key.encode("utf-8")).hexdigest()
        envelope = json.dumps(
            {"actor": clean_actor, "provider": prov, "label": clean_label, "api_key": clean_key},
            separators=(",", ":"),
        ).encode("utf-8")
        ciphertext_b64 = base64.b64encode(self._protect(envelope)).decode("ascii")
        now = time.time()

        with self._lock:
            data = self._read_raw()
            entries = data["entries"]

            # Deduplicate identical secret value for same (actor, provider)
            for existing in entries:
                if (
                    existing.get("actor") == clean_actor
                    and existing.get("provider") == prov
                    and existing.get("key_sha256") == key_hash
                ):
                    return self._to_metadata(existing), "duplicate"

            # Reconcile duplicate label deterministically without silent overwrite if different secret
            candidate_label = clean_label
            existing_labels = {
                e.get("label")
                for e in entries
                if e.get("actor") == clean_actor and e.get("provider") == prov
            }
            if candidate_label in existing_labels:
                if source_category == "manual_entry":
                    # Explicit manual rotation updates the label entry
                    for existing in entries:
                        if (
                            existing.get("actor") == clean_actor
                            and existing.get("provider") == prov
                            and existing.get("label") == candidate_label
                        ):
                            existing["ciphertext_b64"] = ciphertext_b64
                            existing["key_sha256"] = key_hash
                            existing["priority"] = priority
                            existing["quota_scope"] = quota_scope
                            existing["enabled"] = enabled
                            existing["imported_at"] = now
                            self._write_raw(data)
                            return self._to_metadata(existing), "updated"
                else:
                    suffix = 2
                    while f"{clean_label}_{suffix}" in existing_labels:
                        suffix += 1
                    candidate_label = f"{clean_label}_{suffix}"

            record = {
                "actor": clean_actor,
                "provider": prov,
                "label": candidate_label,
                "key_sha256": key_hash,
                "ciphertext_b64": ciphertext_b64,
                "source_category": source_category,
                "imported_at": now,
                "priority": priority,
                "quota_scope": quota_scope,
                "enabled": enabled,
            }
            entries.append(record)
            self._write_raw(data)
            return self._to_metadata(record), "imported"

    def load_actor_secrets(self, actor: str) -> List[Dict[str, Any]]:
        """Decrypt and return credential records strictly owned by `actor`."""
        clean_actor = (actor or "default").strip()
        results: List[Dict[str, Any]] = []
        with self._lock:
            data = self._read_raw()
            for entry in data.get("entries", []):
                if entry.get("actor") != clean_actor:
                    continue
                try:
                    raw = base64.b64decode(entry["ciphertext_b64"])
                    opened = json.loads(self._unprotect(raw).decode("utf-8"))
                    if (
                        opened.get("actor") != clean_actor
                        or opened.get("provider") != entry.get("provider")
                        or hashlib.sha256(opened.get("api_key", "").encode("utf-8")).hexdigest() != entry.get("key_sha256")
                    ):
                        continue
                    results.append({
                        "provider": entry["provider"],
                        "label": entry["label"],
                        "api_key": opened["api_key"],
                        "priority": int(entry.get("priority", 0)),
                        "quota_scope": entry.get("quota_scope", "project"),
                        "enabled": bool(entry.get("enabled", True)),
                        "source_category": entry.get("source_category", "vault"),
                        "imported_at": entry.get("imported_at"),
                    })
                except Exception:
                    logger.warning("Skipping unreadable vault entry for provider=%s label=%s", entry.get("provider"), entry.get("label"))
                    continue
        return results

    def update_metadata(
        self,
        *,
        actor: str,
        provider: str,
        label: str,
        enabled: Optional[bool] = None,
        priority: Optional[int] = None,
    ) -> bool:
        clean_actor = (actor or "default").strip()
        prov = provider.lower().strip()
        with self._lock:
            data = self._read_raw()
            updated = False
            for entry in data.get("entries", []):
                if entry.get("actor") == clean_actor and entry.get("provider") == prov:
                    if entry.get("label") == label:
                        if enabled is not None:
                            entry["enabled"] = enabled
                        if priority is not None:
                            entry["priority"] = priority
                        updated = True
                    elif priority == 0 and entry.get("priority") == 0:
                        entry["priority"] = 1
            if updated:
                self._write_raw(data)
            return updated

    def remove_entry(self, *, actor: str, provider: str, label: str) -> bool:
        clean_actor = (actor or "default").strip()
        prov = provider.lower().strip()
        with self._lock:
            data = self._read_raw()
            entries = data.get("entries", [])
            remaining = [
                e for e in entries
                if not (e.get("actor") == clean_actor and e.get("provider") == prov and e.get("label") == label)
            ]
            if len(remaining) == len(entries):
                return False
            data["entries"] = remaining
            self._write_raw(data)
            return True

    @staticmethod
    def _to_metadata(entry: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "actor": entry["actor"],
            "provider": entry["provider"],
            "label": entry["label"],
            "source_category": entry.get("source_category", "unknown"),
            "imported_at": entry.get("imported_at"),
            "priority": entry.get("priority", 0),
            "quota_scope": entry.get("quota_scope", "project"),
            "enabled": entry.get("enabled", True),
        }


# -----------------------------------------------------------------------------
# Safe Local Skyra Credential Discovery & Import
# -----------------------------------------------------------------------------

ENV_VAR_RULES: List[Tuple[re.Pattern[str], str, str]] = [
    (re.compile(r"^GEMINI_API_KEY(?:_(\d+))?$"), "gemini", "project"),
    (re.compile(r"^GOOGLE_API_KEY(?:_(\d+))?$"), "gemini", "project"),
    (re.compile(r"^GROQ_API_KEY(?:_(\d+))?$"), "groq", "organization"),
    (re.compile(r"^(?:XAI|GROK)_API_KEY(?:_(\d+))?$"), "xai_grok", "organization"),
    (re.compile(r"^(?:NVIDIA_API_KEY|nvidia_key)(?:_(\d+))?$", re.IGNORECASE), "nvidia", "key"),
]


def _classify_env_var(var_name: str) -> Optional[Tuple[str, str, str]]:
    """Return (provider, non_secret_label, quota_scope) or None if not an approved provider key."""
    for pattern, provider, default_scope in ENV_VAR_RULES:
        m = pattern.match(var_name.strip())
        if m:
            idx = m.group(1)
            label = f"{provider}_key_{idx}" if idx else f"{provider}_primary"
            return provider, label, default_scope
    return None


def _parse_env_file(path: Path) -> Dict[str, str]:
    parsed: Dict[str, str] = {}
    if not path.exists() or not path.is_file():
        return parsed
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and v and len(v) >= 8 and not any(c.isspace() for c in v):
            parsed[k] = v
    return parsed


def discover_and_import_skyra_credentials(
    *,
    actor: str,
    vault: DPAPICredentialVault,
    apps_root: Optional[Path] = None,
    include_os_env: bool = True,
) -> Dict[str, Any]:
    """Safely inspect approved Skyra .env files and user env vars, importing into DPAPI vault.

    Never modifies original .env files, never prints raw keys, and deduplicates cleanly.
    """
    root = apps_root or Path(__file__).resolve().parents[5]
    sources: List[Tuple[str, Dict[str, str]]] = []

    for repo_name, category in [
        ("skyra-jarvis", "skyra_jarvis_env"),
        ("skyra-coding-agent", "skyra_coding_env"),
    ]:
        repo_dir = root / repo_name
        if repo_dir.exists() and repo_dir.is_dir():
            for env_file in (".env", ".env.local", ".env.development"):
                p = repo_dir / env_file
                if p.exists():
                    sources.append((category, _parse_env_file(p)))

    if include_os_env:
        os_vars = {
            k: v for k, v in os.environ.items()
            if v and len(v.strip()) >= 8 and _classify_env_var(k) is not None
        }
        if os_vars:
            sources.append(("windows_user_env", os_vars))

    imported: List[Dict[str, Any]] = []
    skipped_duplicates: int = 0
    by_provider: Dict[str, int] = {}

    for category, kv_map in sources:
        for var_name, secret_val in sorted(kv_map.items()):
            classified = _classify_env_var(var_name)
            if not classified:
                continue
            provider, label, quota_scope = classified
            priority = by_provider.get(provider, 0)
            meta, status = vault.store_secret(
                actor=actor,
                provider=provider,
                label=f"{label}_{category.split('_')[1]}" if category != "windows_user_env" else f"{label}_env",
                api_key=secret_val,
                source_category=category,
                priority=priority,
                quota_scope=quota_scope,
            )
            if status == "duplicate":
                skipped_duplicates += 1
            else:
                by_provider[provider] = priority + 1
                imported.append(meta)

    return {
        "imported_count": len(imported),
        "skipped_duplicates": skipped_duplicates,
        "imported": imported,
        "by_provider": by_provider,
    }
