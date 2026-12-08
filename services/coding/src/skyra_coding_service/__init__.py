"""Skyra Coding Agent Service."""

def __getattr__(name: str):
    if name == "create_app":
        from .app import create_app
        return create_app
    if name in {"AuthService", "Principal", "get_current_principal"}:
        from .auth import AuthService, Principal, get_current_principal
        return {"AuthService": AuthService, "Principal": Principal, "get_current_principal": get_current_principal}[name]
    if name == "CodingConfig":
        from .config import CodingConfig
        return CodingConfig
    if name == "CodingServiceContainer":
        from .container import CodingServiceContainer
        return CodingServiceContainer
    if name == "CodingStore":
        from .store.coding_store import CodingStore
        return CodingStore
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

__all__ = [
    "create_app",
    "AuthService",
    "Principal",
    "get_current_principal",
    "CodingConfig",
    "CodingServiceContainer",
    "CodingStore",
]
