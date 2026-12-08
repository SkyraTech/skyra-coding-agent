"""Service container for Skyra Coding Agent dependencies."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import time
from typing import Any, Callable, Dict, Optional

from .agent_tools import ToolRegistry
from .agent_orchestration import AgentExecutionService
from .auth import AuthService
from .cloud_model_adapter import (
    CloudConsentRecord,
    CloudRoutingPolicy,
    ProviderHealthTracker,
    SessionCredentialStore,
)
from .config import CodingConfig
from .dpapi_vault import DPAPICredentialVault
from .model_intelligence import ModelIntelligenceService
from .store.coding_store import CodingStore
from .proposal_review import ProposalReview
from .proposal_delivery import ProposalDelivery
from .delivery_recovery import DeliveryRecovery
from .workspace_service import WorkspaceService


@dataclass
class CodingServiceContainer:
    """Dependency injection container holding services and stores for the Coding Agent."""

    config: CodingConfig
    store: CodingStore
    auth_service: AuthService
    proposal_review: ProposalReview
    proposal_delivery: ProposalDelivery
    delivery_recovery: DeliveryRecovery
    workspace_service: Optional[WorkspaceService] = None
    tool_registry: Optional[ToolRegistry] = None
    agent_service: Optional[AgentExecutionService] = None
    vault: DPAPICredentialVault = field(default_factory=DPAPICredentialVault)
    credential_store: SessionCredentialStore = field(default_factory=SessionCredentialStore)
    consent_store: Dict[Any, CloudConsentRecord] = field(default_factory=dict)
    model_intelligence: Optional[ModelIntelligenceService] = None
    health_tracker: ProviderHealthTracker = field(default_factory=ProviderHealthTracker)
    routing_policies: Dict[Any, CloudRoutingPolicy] = field(default_factory=dict)
    clock: Callable[[], float] = time.time

    @classmethod
    def create(
        cls,
        config: Optional[CodingConfig] = None,
        store: Optional[CodingStore] = None,
        auth_service: Optional[AuthService] = None,
        clock: Callable[[], float] = time.time,
    ) -> CodingServiceContainer:
        cfg = config or CodingConfig.from_env()
        active_store = store or CodingStore(cfg.db_path, clock=clock)
        active_auth = auth_service or AuthService(dev_mode=cfg.dev_mode)

        # Wire proposal review and delivery consumers
        review_service = ProposalReview(worker=None, credentials=(), store=active_store)
        delivery_service = ProposalDelivery(review_service)
        recovery_service = DeliveryRecovery(delivery_service)

        ws_root = str(cfg.synthetic_workspace_root) if cfg.synthetic_workspace_root else None
        ws_service = WorkspaceService(store=active_store, allowed_root=ws_root)
        tool_reg = ToolRegistry(workspace_service=ws_service)
        vault_path = Path(cfg.db_path).with_name("vault.dpapi.json") if cfg.db_path and cfg.db_path != ":memory:" else None
        vault = DPAPICredentialVault(vault_path=vault_path)
        cred_store = SessionCredentialStore(vault=vault)
        consent_map: Dict[Any, CloudConsentRecord] = {}
        intel_srv = ModelIntelligenceService(credential_store=cred_store)
        health = ProviderHealthTracker()
        routing: Dict[Any, CloudRoutingPolicy] = {}
        agent_srv = AgentExecutionService(
            store=active_store,
            workspace_service=ws_service,
            tool_registry=tool_reg,
            credential_store=cred_store,
            consent_store=consent_map,
            model_intelligence=intel_srv,
            health_tracker=health,
            routing_policies=routing,
        )

        return cls(
            config=cfg,
            store=active_store,
            auth_service=active_auth,
            proposal_review=review_service,
            proposal_delivery=delivery_service,
            delivery_recovery=recovery_service,
            workspace_service=ws_service,
            tool_registry=tool_reg,
            agent_service=agent_srv,
            vault=vault,
            credential_store=cred_store,
            consent_store=consent_map,
            model_intelligence=intel_srv,
            health_tracker=health,
            routing_policies=routing,
            clock=clock,
        )

    def close(self) -> None:
        """Release container resources and close database connections."""
        if self.credential_store:
            self.credential_store.clear()
        if self.consent_store is not None:
            self.consent_store.clear()
        if self.store and not getattr(self.store, "_closed", False):
            self.store.close()
