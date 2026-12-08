"""Authentication and principal authorization for Skyra Coding Agent service."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import time
from typing import Callable, Dict, Optional, Sequence
from fastapi import HTTPException, Request, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .errors import Denied

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Principal:
    """Authenticated entity accessing the Coding Agent service."""

    actor: str
    role: str
    token_sha256: str
    fingerprint: Optional[str] = None
    reference: Optional[str] = None
    expires_at: Optional[float] = None

    def __post_init__(self) -> None:
        if not self.actor or not isinstance(self.actor, str):
            raise ValueError("Principal actor must be a non-empty string")
        if not self.role or not isinstance(self.role, str):
            raise ValueError("Principal role must be a non-empty string")
        if not self.token_sha256 or len(self.token_sha256) != 64:
            raise ValueError("Principal token_sha256 must be a 64-character hex string")


class AuthService:
    """Authentication service mapping tokens to principals with cryptographic verification."""

    def __init__(self, dev_mode: bool = False) -> None:
        self._tokens: Dict[str, Principal] = {}
        self.dev_mode = dev_mode

    def register_token(self, token: str, principal: Principal) -> None:
        """Register a valid bearer token for a principal."""
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        if principal.token_sha256 != token_hash:
            raise ValueError("Principal token_sha256 must match SHA256 of token string")
        self._tokens[token] = principal

    def create_principal(
        self,
        actor: str,
        role: str,
        token: Optional[str] = None,
        fingerprint: Optional[str] = None,
        reference: Optional[str] = None,
        expires_in_seconds: Optional[float] = None,
        expires_at: Optional[float] = None,
    ) -> tuple[Principal, str]:
        """Generate a new principal and associated token with optional expiration."""
        import secrets
        raw_token = token or secrets.token_hex(32)
        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        eff_expires = expires_at
        if eff_expires is None and expires_in_seconds is not None:
            eff_expires = time.time() + float(expires_in_seconds)
        p = Principal(
            actor=actor,
            role=role,
            token_sha256=token_hash,
            fingerprint=fingerprint,
            reference=reference,
            expires_at=eff_expires,
        )
        self.register_token(raw_token, p)
        return p, raw_token

    def authenticate_token(self, token: str) -> Optional[Principal]:
        """Authenticate a bearer token string with expiration check."""
        p = self._tokens.get(token)
        if p is not None:
            if p.expires_at is not None and time.time() > p.expires_at:
                # Token has expired; fail closed
                return None
        return p

    def revoke_token(self, token: str) -> bool:
        """Revoke an active bearer token."""
        return self._tokens.pop(token, None) is not None

    def resolve_request(self, request: Request) -> Optional[Principal]:
        """Resolve principal from request headers with ambiguous dual-header rejection."""
        auth_header = request.headers.get("Authorization", "").strip()
        custom_header = request.headers.get("X-Skyra-Token", "").strip()

        bearer_token = auth_header[7:].strip() if auth_header.startswith("Bearer ") else ""

        # Ambiguity check: if both headers are present and different, reject with 400
        if bearer_token and custom_header and bearer_token != custom_header:
            raise HTTPException(status_code=400, detail="Ambiguous authentication headers provided")

        token = bearer_token or custom_header
        if token:
            p = self.authenticate_token(token)
            if p is not None:
                return p

        # Dev-mode fallback headers (only if explicitly enabled)
        if self.dev_mode:
            dev_actor = request.headers.get("X-Skyra-Actor", "").strip()
            dev_role = request.headers.get("X-Skyra-Role", "controller").strip()
            if dev_actor:
                dummy_hash = hashlib.sha256(f"dev:{dev_actor}".encode("utf-8")).hexdigest()
                return Principal(actor=dev_actor, role=dev_role, token_sha256=dummy_hash)

        return None


def get_current_principal(request: Request) -> Principal:
    """Dependency that extracts the authenticated principal or raises 401."""
    p = getattr(request.state, "principal", None)
    if p is None:
        auth_service = getattr(request.app.state, "auth_service", None)
        if auth_service is not None:
            p = auth_service.resolve_request(request)
            if p is not None:
                request.state.principal = p
                return p
        raise HTTPException(status_code=401, detail="Authentication token required")
    return p


def require_roles(*allowed_roles: str) -> Callable[[Request], Principal]:
    """Dependency factory restricting endpoint to specific principal roles."""
    def dependency(request: Request) -> Principal:
        p = get_current_principal(request)
        if p.role not in allowed_roles:
            raise HTTPException(
                status_code=403,
                detail=f"Action requires one of roles: {list(allowed_roles)}; current role: {p.role}",
            )
        return p
    return dependency


def require_controller(request: Request) -> Principal:
    return require_roles("controller", "admin")(request)


def require_worker(request: Request) -> Principal:
    return require_roles("worker")(request)


def require_human_reviewer(request: Request) -> Principal:
    """Require human reviewer authority; strictly rejects automated workers and models."""
    p = get_current_principal(request)
    assert_human_decision_authority(p)
    return p


def assert_human_decision_authority(principal: Principal) -> None:
    """Validate that the principal has genuine human authority and is not an automated worker/model."""
    if principal.role in ("worker", "model", "goal_verification_policy"):
        raise HTTPException(
            status_code=403,
            detail=f"Automated role '{principal.role}' is not authorized to grant human approvals",
        )
    actor_lower = principal.actor.lower()
    for automated_prefix in ("worker_", "agent_", "model_", "bot_", "eval_"):
        if actor_lower.startswith(automated_prefix):
            raise HTTPException(
                status_code=403,
                detail=f"Actor '{principal.actor}' is an automated identity; human approval prohibited",
            )
    if principal.role not in ("controller", "human_reviewer", "admin"):
        raise HTTPException(
            status_code=403,
            detail=f"Role '{principal.role}' does not have human approval authorization",
        )
