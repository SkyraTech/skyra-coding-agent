"""Standalone configuration for Skyra Coding Agent service."""
from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, Optional

if TYPE_CHECKING:
    from .auth import Principal


@dataclass
class CodingConfig:
    """Configuration options for standalone Skyra Coding Agent service."""

    host: str = "127.0.0.1"
    port: int = 8000
    db_path: Path | str = "coding.sqlite3"
    read_only: bool = False
    synthetic_workspace_root: Optional[Path | str] = None
    allow_synthetic_delivery: bool = False
    tokens: Dict[str, Any] = field(default_factory=dict)
    dev_mode: bool = False
    title: str = "Skyra Coding Agent"
    version: str = "1.0.0"
    log_level: str = "INFO"
    trusted_origins: list[str] = field(default_factory=lambda: [
        "http://127.0.0.1:1430",
        "http://localhost:1430",
        "http://127.0.0.1:1431",
        "http://localhost:1431",
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:4173",
        "http://localhost:4173",
        "http://127.0.0.1:8000",
        "http://localhost:8000",
        "http://127.0.0.1:3000",
        "http://localhost:3000",
        "tauri://localhost",
        "http://tauri.localhost",
        "https://tauri.localhost",
    ])

    def __post_init__(self) -> None:
        self.validate_origins()

    def validate_origins(self) -> None:
        """Enforces that all trusted origins are valid loopback or Tauri desktop origins and rejects wildcards."""
        from urllib.parse import urlparse
        allowed_hosts = {"127.0.0.1", "localhost", "::1", "tauri.localhost"}
        allowed_schemes = {"http", "https", "tauri"}

        if not self.trusted_origins:
            return

        for origin in self.trusted_origins:
            if not origin or origin.strip() == "*" or "*" in origin:
                raise ValueError(f"Wildcard origin '{origin}' is strictly prohibited.")
            parsed = urlparse(origin)
            if parsed.scheme not in allowed_schemes:
                raise ValueError(
                    f"Untrusted scheme in origin '{origin}': only http, https, and tauri are permitted."
                )
            if parsed.hostname not in allowed_hosts:
                raise ValueError(
                    f"Untrusted host in origin '{origin}': only loopback and Tauri desktop origins are permitted."
                )

    @classmethod
    def from_env(cls) -> CodingConfig:
        """Create configuration from environment variables with safe loopback defaults."""
        host = os.environ.get("SKYRA_CODING_HOST", "127.0.0.1")
        port_raw = os.environ.get("SKYRA_CODING_PORT", "8000")
        try:
            port = int(port_raw)
        except ValueError:
            port = 8000

        db_path = os.environ.get("SKYRA_CODING_DB_PATH", "coding.sqlite3")
        read_only = os.environ.get("SKYRA_CODING_READ_ONLY", "").lower() in ("true", "1", "yes")
        allow_delivery = os.environ.get("SKYRA_CODING_ALLOW_SYNTHETIC_DELIVERY", "").lower() in ("true", "1", "yes")
        synth_root = os.environ.get("SKYRA_CODING_SYNTHETIC_ROOT")
        dev_mode = os.environ.get("SKYRA_CODING_DEV_MODE", "").lower() in ("true", "1", "yes")
        raw_origins = os.environ.get("SKYRA_CODING_ALLOWED_ORIGINS")
        trusted_origins = [o.strip() for o in raw_origins.split(",") if o.strip()] if raw_origins else None

        kwargs = {
            "host": host,
            "port": port,
            "db_path": Path(db_path) if db_path else "coding.sqlite3",
            "read_only": read_only,
            "synthetic_workspace_root": Path(synth_root) if synth_root else None,
            "allow_synthetic_delivery": allow_delivery,
            "dev_mode": dev_mode,
        }
        if trusted_origins is not None:
            kwargs["trusted_origins"] = trusted_origins

        return cls(**kwargs)
