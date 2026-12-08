"""FastAPI Router for Independent Coding Agent Execution & Progress Streaming.

In accordance with SKYRA-C-08 Workstreams C, F, G, and I:
- Run initiation, status retrieval, cancellation endpoints.
- Event-based streaming (SSE) and polling endpoints.
- Tool registry discovery endpoint.
- Authenticated principal and project scope enforcement.
"""
from __future__ import annotations

import asyncio
import json
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from .agent_orchestration import AgentExecutionService, AgentRun
from .auth import Principal, get_current_principal
from .cloud_model_adapter import (
    CLOUD_PROVIDER_CATALOG,
    CloudConsentRecord,
    CloudModelAdapter,
    CloudRoutingPolicy,
)
from .dpapi_vault import discover_and_import_skyra_credentials
from .errors import Conflict as CodingConflict, Denied as CodingDenied
from .model_adapter import DeterministicModelAdapter, LocalOpenAIModelAdapter


# -----------------------------------------------------------------------------
# Request & Response Models
# -----------------------------------------------------------------------------

class AgentRunCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    project_id: str = Field(min_length=1, max_length=64)
    conversation_id: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=16384)
    request_id: Optional[str] = Field(default=None, max_length=128)
    actor: Optional[str] = Field(default=None, max_length=64)


class ModelConfigRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    mode: Literal["deterministic", "local_openai", "gemini", "groq", "xai_grok", "nvidia"]
    endpoint_url: Optional[str] = Field(default=None, max_length=256)
    model_id: Optional[str] = Field(default=None, max_length=128)
    enabled: Optional[bool] = None
    user_authorized: Optional[bool] = None
    project_id: Optional[str] = Field(default=None, max_length=64)
    credential_label: Optional[str] = Field(default=None, max_length=64)
    allowed_source_scope: Optional[List[str]] = None
    request_budget: Optional[int] = Field(default=None, ge=1, le=500)
    live_calls_enabled: Optional[bool] = None


class CloudCredentialAddRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    provider: Literal["gemini", "groq", "xai_grok", "nvidia"]
    label: str = Field(min_length=1, max_length=64)
    api_key: str = Field(min_length=4, max_length=512, repr=False)
    priority: int = Field(default=0, ge=0, le=100)
    quota_scope: Optional[Literal["key", "project", "organization"]] = None


class CloudCredentialToggleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool


class CloudConsentRevokeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    project_id: str = Field(min_length=1, max_length=64)


class CloudModelBenchmarkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    provider: Literal["gemini", "groq", "xai_grok", "nvidia"]
    model_id: str = Field(min_length=1, max_length=128)
    project_id: str = Field(min_length=1, max_length=64)


class CloudRoutingPolicyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    project_id: str = Field(min_length=1, max_length=64)
    mode: Literal["manual", "automatic"] = "manual"
    approved_providers: List[Literal["gemini", "groq", "xai_grok", "nvidia"]] = Field(default_factory=list)
    preferred_model_by_provider: Dict[str, str] = Field(default_factory=dict)
    allow_model_fallback: bool = True
    allow_provider_fallback: bool = False


def create_agent_router(agent_service: AgentExecutionService) -> APIRouter:
    """Create FastAPI router for coding agent execution."""
    router = APIRouter(prefix="/v1/agent", tags=["Agent Execution"])

    @router.get("/tools")
    def list_agent_tools(principal: Principal = Depends(get_current_principal)):
        """List registered allowlisted read-only tools."""
        defs = agent_service.tool_registry.get_definitions()
        return [
            {
                "name": d.name,
                "description": d.description,
                "parameters": d.parameters,
            }
            for d in defs
        ]

    @router.get("/model/config")
    def get_model_config(
        project_id: Optional[str] = Query(None),
        principal: Principal = Depends(get_current_principal),
    ):
        """Retrieve current model configuration and provider capabilities scoped to project and session."""
        adapter = agent_service.get_model_adapter(project_id=project_id, actor=principal.actor)
        caps = adapter.capabilities()
        caps_dict = caps.to_dict() if hasattr(caps, "to_dict") else {
            "supports_tools": caps.supports_tools,
            "supports_streaming": caps.supports_streaming,
            "max_context_tokens": caps.max_context_tokens,
            "provider_name": caps.provider_name,
        }
        model_state = getattr(adapter, "get_model_state", lambda: "ready")()
        consent_summary = None
        if isinstance(adapter, CloudModelAdapter) and project_id:
            rec = adapter.get_consent(project_id, actor=principal.actor)
            if rec:
                consent_summary = rec.to_summary()
        return {
            "mode": adapter.provider_id(),
            "model_id": adapter.model_id(),
            "model_state": model_state,
            "capabilities": caps_dict,
            "is_enabled": getattr(adapter, "is_enabled", lambda: True)(),
            "is_authorized": getattr(adapter, "is_authorized_by_user", lambda: True)(),
            "endpoint_url": getattr(adapter, "_endpoint_url", None),
            "project_id": project_id,
            "credential_label": getattr(adapter, "_preferred_credential_label", None),
            "consent": consent_summary,
        }

    @router.post("/model/config")
    def set_model_config(
        body: ModelConfigRequest,
        principal: Principal = Depends(get_current_principal),
    ):
        """Update active model provider scoped to project and actor."""
        if body.project_id:
            try:
                agent_service.store.verify_project_ownership(actor=principal.actor, project_id=body.project_id)
            except Exception:
                raise HTTPException(status_code=403, detail=f"Unauthorized to configure model for project '{body.project_id}'")

        if body.mode == "deterministic":
            new_adapter = DeterministicModelAdapter(model_id=body.model_id or "deterministic-v11")
            agent_service.set_model_adapter(new_adapter, project_id=body.project_id, actor=principal.actor)
        elif body.mode == "local_openai":
            endpoint = body.endpoint_url or "http://127.0.0.1:11434/v1/chat/completions"
            model_name = body.model_id or "local-llama"
            new_adapter = LocalOpenAIModelAdapter(
                endpoint_url=endpoint,
                model_id=model_name,
                enabled=body.enabled if body.enabled is not None else True,
                user_authorized=body.user_authorized,
            )
            if body.user_authorized:
                new_adapter.authorize(endpoint=endpoint, model=model_name, project_id=body.project_id)
            agent_service.set_model_adapter(new_adapter, project_id=body.project_id, actor=principal.actor)
        elif body.mode in {"gemini", "groq", "xai_grok", "nvidia"}:
            agent_service.credential_store.load_from_vault(principal.actor)
            if not body.project_id:
                raise HTTPException(status_code=400, detail="project_id is required when configuring a cloud provider")
            default_model = CLOUD_PROVIDER_CATALOG[body.mode]["curated_models"][0]["id"]
            model_name = body.model_id or default_model
            creds = agent_service.credential_store.get_credentials(body.mode, actor=principal.actor)
            preferred_label = body.credential_label or (creds[0].label if creds else None)
            if body.user_authorized:
                eligible = agent_service.credential_store.get_eligible_credential(
                    body.mode, actor=principal.actor, preferred_label=preferred_label
                )
                if not eligible:
                    raise HTTPException(
                        status_code=400,
                        detail=f"No active eligible session credential configured for {body.mode}",
                    )
                preferred_label = eligible.label
            new_adapter = CloudModelAdapter(
                provider=body.mode,
                model_id=model_name,
                credential_store=agent_service.credential_store,
                consent_store=agent_service.consent_store,
                actor=principal.actor,
                project_id=body.project_id,
                preferred_credential_label=preferred_label,
                live_calls_enabled=bool(body.live_calls_enabled),
            )
            if body.user_authorized and preferred_label:
                new_adapter.set_consent(
                    CloudConsentRecord(
                        project_id=body.project_id,
                        provider=body.mode,
                        model_id=model_name,
                        destination_endpoint=CloudModelAdapter.OFFICIAL_ENDPOINTS[body.mode],
                        credential_label=preferred_label,
                        allowed_source_scope=body.allowed_source_scope or ["*"],
                        actor=principal.actor,
                        consented=True,
                        max_requests_budget=body.request_budget or 100,
                    )
                )
            else:
                new_adapter.revoke_consent(body.project_id, actor=principal.actor)
            agent_service.set_model_adapter(new_adapter, project_id=body.project_id, actor=principal.actor)
        return get_model_config(project_id=body.project_id, principal=principal)

    # -------------------------------------------------------------------------
    # Authenticated Cloud Provider, Credential & Consent Routes (SKYRA-C-47)
    # -------------------------------------------------------------------------

    @router.get("/cloud/providers")
    def list_cloud_providers(principal: Principal = Depends(get_current_principal)):
        """Return official cloud provider metadata, privacy notices, truthful health, and credential counts."""
        agent_service.credential_store.load_from_vault(principal.actor)
        providers_out = []
        for p in CLOUD_PROVIDER_CATALOG.values():
            pid = p["id"]
            creds = agent_service.credential_store.list_metadata(provider=pid, actor=principal.actor)
            active_count = sum(1 for c in creds if c.get("enabled") and c.get("is_valid", True))
            tracker_health = agent_service.health_tracker.status_summary(pid)

            if active_count == 0:
                health = {
                    "state": "not_configured",
                    "label": "Not configured",
                    "healthy": False,
                    "configured": False,
                    "cooldown_remaining_seconds": 0.0,
                    "consecutive_failures": tracker_health.get("consecutive_failures", 0),
                }
            elif not tracker_health.get("healthy", True):
                rem = tracker_health.get("cooldown_remaining_seconds", 0.0)
                health = {
                    "state": "unavailable",
                    "label": f"Unavailable (Cooldown {rem}s)",
                    "healthy": False,
                    "configured": True,
                    "cooldown_remaining_seconds": rem,
                    "consecutive_failures": tracker_health.get("consecutive_failures", 0),
                }
            elif all(c.get("is_quarantined") for c in creds if c.get("enabled")):
                rem = max((c.get("cooldown_remaining_seconds", 0.0) for c in creds if c.get("enabled")), default=0.0)
                health = {
                    "state": "rate_limited",
                    "label": f"Rate limited ({rem}s)",
                    "healthy": False,
                    "configured": True,
                    "cooldown_remaining_seconds": rem,
                    "consecutive_failures": tracker_health.get("consecutive_failures", 0),
                }
            else:
                cat = agent_service.model_intelligence.get_catalog(principal.actor, pid)
                models = cat.get("models", [])
                stages = {m.get("verification_stage") for m in models}
                has_inf = any(m.get("inference_latency_ms") is not None for m in models)
                has_conn = any(m.get("connection_latency_ms") is not None for m in models)
                if "coding_tested" in stages:
                    state, label, is_healthy = "coding_verified", "Coding verified", True
                elif "tool_calling_tested" in stages:
                    state, label, is_healthy = "tool_calling_verified", "Tool calling verified", True
                elif "chat_tested" in stages or has_inf:
                    state, label, is_healthy = "chat_verified", "Chat verified", True
                elif "account_listed" in stages or "connectivity_tested" in stages or has_conn:
                    state, label, is_healthy = "connection_verified", "Connection verified", True
                else:
                    state, label, is_healthy = "credentials_unverified", "Credentials available (unverified)", False
                health = {
                    "state": state,
                    "label": label,
                    "healthy": is_healthy,
                    "configured": True,
                    "cooldown_remaining_seconds": 0.0,
                    "consecutive_failures": tracker_health.get("consecutive_failures", 0),
                }

            providers_out.append({
                **p,
                "credential_count": len(creds),
                "active_credential_count": active_count,
                "health": health,
            })
        return {
            "providers": providers_out,
            "local_modes": ["local_openai", "deterministic"],
        }

    @router.get("/cloud/credentials")
    def list_cloud_credentials(
        provider: Optional[str] = Query(None),
        principal: Principal = Depends(get_current_principal),
    ):
        """Return strictly non-secret credential metadata scoped to the authenticated actor."""
        agent_service.credential_store.load_from_vault(principal.actor)
        return {
            "credentials": agent_service.credential_store.list_metadata(
                provider=provider, actor=principal.actor
            )
        }

    @router.post("/cloud/credentials/import")
    def import_skyra_cloud_credentials(
        principal: Principal = Depends(get_current_principal),
    ):
        """Safely discover and import existing Skyra .env / env credentials into the DPAPI vault."""
        vault = agent_service.vault
        if vault is None:
            raise HTTPException(status_code=503, detail="DPAPI credential vault is not configured")
        summary = discover_and_import_skyra_credentials(actor=principal.actor, vault=vault)
        agent_service.credential_store.load_from_vault(principal.actor)
        return {
            **summary,
            "credentials": agent_service.credential_store.list_metadata(actor=principal.actor),
        }

    @router.post("/cloud/credentials", status_code=201)
    def add_cloud_credential(
        body: CloudCredentialAddRequest,
        principal: Principal = Depends(get_current_principal),
    ):
        """Register a session-only API credential scoped to the authenticated actor."""
        cred = agent_service.credential_store.add_credential(
            provider=body.provider,
            label=body.label,
            api_key=body.api_key,
            actor=principal.actor,
            priority=body.priority,
            quota_scope=body.quota_scope,
        )
        return {"credential": cred.to_metadata()}

    @router.post("/cloud/credentials/{provider}/{label}/toggle")
    def toggle_cloud_credential(
        provider: str,
        label: str,
        body: CloudCredentialToggleRequest,
        principal: Principal = Depends(get_current_principal),
    ):
        """Enable or disable a session credential for the authenticated actor."""
        ok = agent_service.credential_store.set_enabled(
            provider=provider, label=label, enabled=body.enabled, actor=principal.actor
        )
        if not ok:
            raise HTTPException(status_code=404, detail="Credential not found")
        return {
            "credentials": agent_service.credential_store.list_metadata(
                provider=provider, actor=principal.actor
            )
        }

    @router.post("/cloud/credentials/{provider}/{label}/prefer")
    def prefer_cloud_credential(
        provider: str,
        label: str,
        principal: Principal = Depends(get_current_principal),
    ):
        """Set a session credential as preferred (priority 0) for the authenticated actor."""
        ok = agent_service.credential_store.set_preferred(
            provider=provider, label=label, actor=principal.actor
        )
        if not ok:
            raise HTTPException(status_code=404, detail="Credential not found")
        return {
            "credentials": agent_service.credential_store.list_metadata(
                provider=provider, actor=principal.actor
            )
        }

    @router.delete("/cloud/credentials/{provider}/{label}")
    def delete_cloud_credential(
        provider: str,
        label: str,
        principal: Principal = Depends(get_current_principal),
    ):
        """Remove a session credential for the authenticated actor."""
        ok = agent_service.credential_store.remove_credential(
            provider=provider, label=label, actor=principal.actor
        )
        if not ok:
            raise HTTPException(status_code=404, detail="Credential not found")
        return {"removed": True, "provider": provider, "label": label}

    @router.post("/cloud/consent/revoke")
    def revoke_cloud_consent(
        body: CloudConsentRevokeRequest,
        principal: Principal = Depends(get_current_principal),
    ):
        """Revoke cloud source-transmission consent and reset project adapter to deterministic."""
        try:
            agent_service.store.verify_project_ownership(actor=principal.actor, project_id=body.project_id)
        except Exception:
            raise HTTPException(status_code=403, detail=f"Unauthorized for project '{body.project_id}'")
        agent_service.consent_store.pop((principal.actor, body.project_id), None)
        agent_service.consent_store.pop(body.project_id, None)
        agent_service.set_model_adapter(
            DeterministicModelAdapter(model_id="deterministic-v11"),
            project_id=body.project_id,
            actor=principal.actor,
        )
        return get_model_config(project_id=body.project_id, principal=principal)

    @router.post("/cloud/models/discover")
    async def discover_cloud_models(
        project_id: str = Query(...),
        principal: Principal = Depends(get_current_principal),
    ):
        """Explicit user-triggered model discovery for the active cloud adapter."""
        adapter = agent_service.get_model_adapter(project_id=project_id, actor=principal.actor)
        if isinstance(adapter, CloudModelAdapter):
            models = await adapter.discover_models()
            return {"provider": adapter.provider_id(), "models": models}
        return {"provider": adapter.provider_id(), "models": []}

    @router.get("/cloud/models/catalog")
    def get_cloud_models_catalog(
        provider: str = Query(...),
        principal: Principal = Depends(get_current_principal),
    ):
        """Return cached/ranked model catalog with latency and recommendation rationale."""
        agent_service.credential_store.load_from_vault(principal.actor)
        return agent_service.model_intelligence.get_catalog(principal.actor, provider)

    @router.post("/cloud/models/refresh")
    def refresh_cloud_models_catalog(
        provider: str = Query(...),
        principal: Principal = Depends(get_current_principal),
    ):
        """Refresh account-authorized model listing for a provider (no inference calls)."""
        agent_service.credential_store.load_from_vault(principal.actor)
        return agent_service.model_intelligence.refresh_provider_models(
            actor=principal.actor, provider=provider
        )

    @router.post("/cloud/models/benchmark")
    async def benchmark_cloud_model(
        body: CloudModelBenchmarkRequest,
        principal: Principal = Depends(get_current_principal),
    ):
        """Run a single bounded, non-confidential inference benchmark on an authorized model."""
        try:
            agent_service.store.verify_project_ownership(actor=principal.actor, project_id=body.project_id)
        except Exception:
            raise HTTPException(status_code=403, detail=f"Unauthorized for project '{body.project_id}'")

        agent_service.credential_store.load_from_vault(principal.actor)
        adapter = agent_service.get_model_adapter(project_id=body.project_id, actor=principal.actor)
        if not isinstance(adapter, CloudModelAdapter) or adapter.provider_id() != body.provider:
            raise HTTPException(
                status_code=400,
                detail=f"Provider '{body.provider}' must be active and authorized for project '{body.project_id}' before benchmarking",
            )
        if not adapter.is_authorized_by_user():
            raise HTTPException(
                status_code=403,
                detail="Explicit project cloud consent is required before running an inference benchmark",
            )

        bench_adapter = CloudModelAdapter(
            provider=body.provider,
            model_id=body.model_id,
            credential_store=agent_service.credential_store,
            consent_store=agent_service.consent_store,
            actor=principal.actor,
            project_id=body.project_id,
            preferred_credential_label=getattr(adapter, "_preferred_credential_label", None),
            live_calls_enabled=getattr(adapter, "_live_calls_enabled", False),
        )
        return await agent_service.model_intelligence.benchmark_model(
            adapter=bench_adapter, actor=principal.actor, project_id=body.project_id
        )

    @router.get("/cloud/routing/policy")
    def get_cloud_routing_policy(
        project_id: str = Query(...),
        principal: Principal = Depends(get_current_principal),
    ):
        """Retrieve actor- and project-scoped manual/automatic routing policy."""
        try:
            agent_service.store.verify_project_ownership(actor=principal.actor, project_id=project_id)
        except Exception:
            raise HTTPException(status_code=403, detail=f"Unauthorized for project '{project_id}'")
        policy = agent_service.routing_policies.get((principal.actor, project_id))
        if policy is None:
            policy = CloudRoutingPolicy(actor=principal.actor, project_id=project_id)
        return {"policy": policy.to_dict()}

    @router.post("/cloud/routing/policy")
    def set_cloud_routing_policy(
        body: CloudRoutingPolicyRequest,
        principal: Principal = Depends(get_current_principal),
    ):
        """Update actor- and project-scoped manual/automatic routing policy."""
        try:
            agent_service.store.verify_project_ownership(actor=principal.actor, project_id=body.project_id)
        except Exception:
            raise HTTPException(status_code=403, detail=f"Unauthorized for project '{body.project_id}'")
        if body.mode == "automatic" and len(body.approved_providers) == 0:
            raise HTTPException(
                status_code=400,
                detail="Automatic routing mode requires at least one explicitly approved provider.",
            )
        policy = CloudRoutingPolicy(
            actor=principal.actor,
            project_id=body.project_id,
            mode=body.mode,
            approved_providers=list(body.approved_providers),
            preferred_model_by_provider=dict(body.preferred_model_by_provider),
            allow_model_fallback=body.allow_model_fallback,
            allow_provider_fallback=body.allow_provider_fallback,
        )
        agent_service.routing_policies[(principal.actor, body.project_id)] = policy
        for prov, mid in body.preferred_model_by_provider.items():
            if mid:
                agent_service.model_intelligence.set_user_default(principal.actor, prov, mid)
        return {"policy": policy.to_dict()}

    @router.post("/model/probe")
    async def probe_model(
        project_id: Optional[str] = Query(None),
        principal: Principal = Depends(get_current_principal),
    ):
        """Test connection to the active model provider for this project and session."""
        adapter = agent_service.get_model_adapter(project_id=project_id, actor=principal.actor)
        if hasattr(adapter, "probe"):
            return await adapter.probe()
        return {"status": "ready", "mode": adapter.provider_id(), "message": "Deterministic mode ready"}

    @router.post("/model/negotiate")
    async def negotiate_model_capabilities(
        project_id: Optional[str] = Query(None),
        principal: Principal = Depends(get_current_principal),
    ):
        """Perform active capability negotiation probe against local model."""
        adapter = agent_service.get_model_adapter(project_id=project_id, actor=principal.actor)
        if hasattr(adapter, "negotiate_capabilities"):
            return await adapter.negotiate_capabilities()
        caps = adapter.capabilities()
        caps_dict = caps.to_dict() if hasattr(caps, "to_dict") else {
            "supports_tools": caps.supports_tools,
            "supports_streaming": caps.supports_streaming,
            "max_context_tokens": caps.max_context_tokens,
            "provider_name": caps.provider_name,
        }
        return {
            "status": "ready",
            "model_id": adapter.model_id(),
            "mode": adapter.provider_id(),
            "capabilities": caps_dict,
        }

    @router.post("/runs", status_code=200)
    async def create_agent_run(
        body: AgentRunCreateRequest,
        principal: Principal = Depends(get_current_principal),
    ):
        """Submit a user coding request and execute agent reasoning loop."""
        if body.actor and body.actor != principal.actor:
            raise HTTPException(
                status_code=403,
                detail=f"Actor mismatch: payload actor '{body.actor}' does not match authenticated token actor '{principal.actor}'",
            )
        run = await agent_service.execute_run(
            project_id=body.project_id,
            conversation_id=body.conversation_id,
            actor=principal.actor,
            user_message=body.message,
            request_id=body.request_id,
        )
        return _serialize_run(run)

    @router.get("/runs/{run_id}")
    def get_agent_run(
        run_id: str,
        principal: Principal = Depends(get_current_principal),
    ):
        """Get status and output of a specific agent run."""
        run = agent_service.get_run(run_id)
        if not run:
            raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")
        if run.actor != principal.actor and principal.role != "human_reviewer":
            raise HTTPException(status_code=403, detail="Unauthorized access to run")
        return _serialize_run(run)

    @router.get("/runs")
    def list_agent_runs(
        project_id: str = Query(..., description="Project ID"),
        conversation_id: Optional[str] = Query(None, description="Conversation ID"),
        principal: Principal = Depends(get_current_principal),
    ):
        """List agent runs for an authorized project."""
        runs = agent_service.list_runs(project_id=project_id, conversation_id=conversation_id)
        return [_serialize_run(r) for r in runs if r.actor == principal.actor or principal.role == "human_reviewer"]

    @router.post("/runs/{run_id}/cancel")
    async def cancel_agent_run(
        run_id: str,
        principal: Principal = Depends(get_current_principal),
    ):
        """Cancel an active agent run."""
        cancelled = await agent_service.cancel_run(run_id=run_id, actor=principal.actor)
        if not cancelled:
            raise HTTPException(status_code=400, detail="Run is already completed, cancelled, or not found")
        return {"status": "ok", "run_id": run_id, "cancelled": True}

    @router.get("/runs/{run_id}/events")
    def get_run_events(
        run_id: str,
        since_index: int = Query(0, ge=0),
        principal: Principal = Depends(get_current_principal),
    ):
        """Polling endpoint for progress events."""
        run = agent_service.get_run(run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found")
        if run.actor != principal.actor and principal.role != "human_reviewer":
            raise HTTPException(status_code=403, detail="Unauthorized access to run")

        events = run.events[since_index:]
        return {
            "run_id": run_id,
            "state": run.state,
            "total_events": len(run.events),
            "events": [
                {
                    "event_type": ev.event_type,
                    "timestamp": ev.timestamp,
                    "details": ev.details,
                    "project_id": getattr(ev, "project_id", None),
                    "conversation_id": getattr(ev, "conversation_id", None),
                    "request_id": getattr(ev, "request_id", None),
                }
                for ev in events
            ],
        }

    @router.get("/runs/{run_id}/stream")
    async def stream_run_events(
        run_id: str,
        principal: Principal = Depends(get_current_principal),
    ):
        """Server-Sent Events (SSE) streaming endpoint for live run progress."""
        run = agent_service.get_run(run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found")
        if run.actor != principal.actor and principal.role != "human_reviewer":
            raise HTTPException(status_code=403, detail="Unauthorized access to run")

        queue = agent_service.subscribe_events(run_id)

        async def event_generator():
            try:
                while True:
                    try:
                        ev = await asyncio.wait_for(queue.get(), timeout=15.0)
                        yield f"data: {ev.to_json()}\n\n"
                        if ev.event_type in ("run_completed", "run_failed", "run_cancelled"):
                            break
                    except asyncio.TimeoutError:
                        # Send heartbeat comment
                        yield ": keepalive\n\n"
                        if run.state in ("completed", "failed", "cancelled", "interrupted"):
                            break
            finally:
                agent_service.unsubscribe_events(run_id, queue)

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @router.get("/changesets/{change_set_id}")
    def get_change_set(
        change_set_id: str,
        principal: Principal = Depends(get_current_principal),
    ):
        """Retrieve a logical change set by ID."""
        cs = agent_service.get_change_set(principal.actor, change_set_id)
        if not cs:
            raise HTTPException(status_code=404, detail="Change set not found")
        return cs

    @router.get("/changesets")
    def list_change_sets(
        project_id: str = Query(...),
        principal: Principal = Depends(get_current_principal),
    ):
        """List active change sets for a project."""
        return agent_service.list_change_sets(principal.actor, project_id)

    @router.post("/changesets/{change_set_id}/verify")
    async def verify_change_set(
        change_set_id: str,
        payload: Dict[str, Any] = Body(default_factory=dict),
        principal: Principal = Depends(get_current_principal),
    ):
        """Verify candidate change set inside a disposable candidate workspace."""
        ops = payload.get("operations")
        try:
            result = await agent_service.verify_change_set(principal.actor, change_set_id, ops)
            return result
        except CodingConflict as ce:
            raise HTTPException(status_code=409, detail=str(ce))
        except CodingDenied as cd:
            raise HTTPException(status_code=403, detail=str(cd))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @router.get("/changesets/{change_set_id}/review-package")
    def get_change_set_review_package(
        change_set_id: str,
        principal: Principal = Depends(get_current_principal),
    ):
        """Produce a complete, read-only, source-backed human review package (Section 16)."""
        try:
            return agent_service.build_review_package(principal.actor, change_set_id)
        except CodingConflict as ce:
            raise HTTPException(status_code=409, detail=str(ce))
        except CodingDenied as cd:
            raise HTTPException(status_code=403, detail=str(cd))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @router.post("/changesets/{change_set_id}/review")
    def post_change_set_review_decision(
        change_set_id: str,
        payload: Dict[str, Any] = Body(...),
        principal: Principal = Depends(get_current_principal),
    ):
        """Record an authorized human review decision bound to the exact candidate snapshot (Phase C, Section 9)."""
        verdict = payload.get("verdict", "")
        snapshot_digest = payload.get("snapshot_digest", "")
        feedback = payload.get("feedback", "")
        payload_actor = payload.get("actor") or payload.get("reviewer")
        if payload_actor and payload_actor != principal.actor:
            raise HTTPException(
                status_code=403,
                detail=f"Reviewer mismatch: payload reviewer '{payload_actor}' does not match authenticated token actor '{principal.actor}'",
            )
        # Reconciled review permissions (Workstream G):
        # Authoritative reviewer role derived strictly from authenticated principal
        if principal.actor in ("model", "skyra_agent", "assistant", "worker", "bot", "automated"):
            raise HTTPException(status_code=403, detail="Automated actors are strictly prohibited from submitting reviews")
        
        # Valid reviewer roles: controller or human_reviewer
        if principal.role not in ("controller", "human_reviewer"):
            raise HTTPException(status_code=403, detail=f"Automated workers and role '{principal.role}' are not authorized to submit reviews")
        role = "controller"
        try:
            return agent_service.record_review_decision(
                actor=principal.actor,
                change_set_id=change_set_id,
                verdict=verdict,
                snapshot_digest=snapshot_digest,
                feedback=feedback,
                reviewer_role=role,
            )
        except CodingConflict as ce:
            raise HTTPException(status_code=409, detail=str(ce))
        except CodingDenied as cd:
            raise HTTPException(status_code=403, detail=str(cd))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @router.get("/changesets/{change_set_id}/history")
    def get_change_set_history(
        change_set_id: str,
        principal: Principal = Depends(get_current_principal),
    ):
        """Retrieve review history and revision lineage for a specific change set."""
        try:
            return agent_service.get_change_set_history(actor=principal.actor, change_set_id=change_set_id)
        except CodingConflict as ce:
            raise HTTPException(status_code=409, detail=str(ce))
        except CodingDenied as cd:
            raise HTTPException(status_code=403, detail=str(cd))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @router.get("/conversations/{conversation_id}/review-history")
    def get_agent_conversation_reviews(
        conversation_id: str,
        principal: Principal = Depends(get_current_principal),
    ):
        """Retrieve authoritative review decisions for a conversation."""
        try:
            return agent_service.get_conversation_reviews(actor=principal.actor, conversation_id=conversation_id)
        except CodingDenied as cd:
            raise HTTPException(status_code=403, detail=str(cd))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @router.post("/changesets/{change_set_id}/rehearse")
    def post_synthetic_delivery_rehearsal(
        change_set_id: str,
        payload: Dict[str, Any] = Body(default_factory=dict),
        principal: Principal = Depends(get_current_principal),
    ):
        """Execute a staged synthetic delivery rehearsal inside an authorized disposable synthetic workspace."""
        target_ws = payload.get("target_workspace")
        fail_at_file_index = payload.get("fail_at_file_index")
        simulate_corrupt_staging = payload.get("simulate_corrupt_staging", False)
        simulate_stale_baseline = payload.get("simulate_stale_baseline", False)

        try:
            return agent_service.rehearse_delivery(
                actor=principal.actor,
                change_set_id=change_set_id,
                target_workspace=target_ws,
                fail_at_file_index=fail_at_file_index,
                simulate_corrupt_staging=simulate_corrupt_staging,
                simulate_stale_baseline=simulate_stale_baseline,
            )
        except CodingConflict as ce:
            raise HTTPException(status_code=409, detail=str(ce))
        except CodingDenied as cd:
            raise HTTPException(status_code=403, detail=str(cd))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @router.get("/changesets/{change_set_id}/rehearsal-recovery")
    def get_rehearsal_recovery_status(
        change_set_id: str,
        target_workspace: Optional[str] = None,
        principal: Principal = Depends(get_current_principal),
    ):
        """Inspect interrupted rehearsal recovery state non-destructively."""
        try:
            return agent_service.inspect_rehearsal_recovery(
                actor=principal.actor,
                change_set_id=change_set_id,
                target_workspace=target_workspace,
            )
        except CodingConflict as ce:
            raise HTTPException(status_code=409, detail=str(ce))
        except CodingDenied as cd:
            raise HTTPException(status_code=403, detail=str(cd))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @router.post("/changesets/{change_set_id}/rehearsal-recovery")
    def post_rehearsal_recovery(
        change_set_id: str,
        payload: Dict[str, Any] = Body(default_factory=dict),
        principal: Principal = Depends(get_current_principal),
    ):
        """Safely restore synthetic workspace back to pre-write baseline using backups."""
        target_ws = payload.get("target_workspace")
        try:
            return agent_service.recover_rehearsal(
                actor=principal.actor,
                change_set_id=change_set_id,
                target_workspace=target_ws,
            )
        except CodingConflict as ce:
            raise HTTPException(status_code=409, detail=str(ce))
        except CodingDenied as cd:
            raise HTTPException(status_code=403, detail=str(cd))
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    return router


def _serialize_run(run: AgentRun) -> Dict[str, Any]:
    return {
        "run_id": run.run_id,
        "project_id": run.project_id,
        "conversation_id": run.conversation_id,
        "actor": run.actor,
        "request_id": run.request_id,
        "user_message": run.user_message,
        "state": run.state,
        "turn_id": run.turn_id,
        "model_id": run.model_id,
        "final_response": run.final_response,
        "candidate_proposal": run.candidate_proposal,
        "candidate_proposals": run.candidate_proposals,
        "change_set": run.change_set,
        "tool_calls": run.tool_calls,
        "observations": run.observations,
        "events_count": len(run.events),
        "created_at": run.created_at,
        "updated_at": run.updated_at,
        "error": run.error,
        "cancelled": run.cancelled,
        "context_budget": getattr(run, "context_budget", None),
    }
