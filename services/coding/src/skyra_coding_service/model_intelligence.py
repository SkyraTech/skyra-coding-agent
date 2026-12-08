"""Dynamic Provider Model Discovery, Latency Benchmarking, and Explainable Ranking.

Implements SKYRA-C-53 Parts B & C:
- Account-authorized model catalog refresh with caching, timestamps, and staleness tracking.
- Separation of documented vs account-listed vs connectivity-tested vs inference-tested states.
- Separate measurement of connection latency vs actual inference latency & token throughput.
- Explainable model ranking and default coding-model recommendation per provider.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import threading
import time
from typing import Any, Callable, Dict, List, Literal, Optional, Tuple
import urllib.error
import urllib.request

from .cloud_model_adapter import (
    CLOUD_PROVIDER_CATALOG,
    CloudModelAdapter,
    ProviderCredential,
    SessionCredentialStore,
    sanitize_error_text,
)
from .model_adapter import ModelMessage, NoRedirectHandler


VerificationStage = Literal[
    "documented",
    "account_listed",
    "connectivity_tested",
    "chat_tested",
    "tool_calling_tested",
    "coding_tested",
]


@dataclass
class ModelRecord:
    """Rich capability, availability, and benchmark record for one provider model."""
    model_id: str
    provider: str
    label: str
    availability: Literal["available", "documented_only", "unavailable", "rate_limited"] = "documented_only"
    verification_stage: VerificationStage = "documented"
    context_window: Optional[int] = None
    supports_tools: Any = "Unknown"  # True, False, or "Unknown"
    supports_streaming: Any = True
    supports_vision: Any = "Unknown"
    supports_reasoning: Any = "Unknown"
    pricing_summary: str = "Unknown"
    rate_limit_scope: str = "Unknown"
    connection_latency_ms: Optional[float] = None
    inference_latency_ms: Optional[float] = None
    tokens_per_second: Optional[float] = None
    success_count: int = 0
    failure_count: int = 0
    tool_call_success_count: int = 0
    ttft_ms: Optional[float] = None
    last_error: Optional[str] = None
    last_verified_at: Optional[float] = None
    last_benchmark_at: Optional[float] = None
    last_success_at: Optional[float] = None
    is_default: bool = False
    is_provisional: bool = True
    recommendation_reason: str = ""

    @property
    def success_rate(self) -> Optional[float]:
        total = self.success_count + self.failure_count
        if total == 0:
            return None
        return round(self.success_count / total, 3)

    @property
    def failure_rate(self) -> Optional[float]:
        total = self.success_count + self.failure_count
        if total == 0:
            return None
        return round(self.failure_count / total, 3)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "model_id": self.model_id,
            "provider": self.provider,
            "label": self.label,
            "availability": self.availability,
            "verification_stage": self.verification_stage,
            "context_window": self.context_window if self.context_window is not None else "Unknown",
            "supports_tools": self.supports_tools,
            "supports_streaming": self.supports_streaming,
            "supports_vision": self.supports_vision,
            "supports_reasoning": self.supports_reasoning,
            "pricing_summary": self.pricing_summary,
            "rate_limit_scope": self.rate_limit_scope,
            "connection_latency_ms": self.connection_latency_ms,
            "ttft_ms": self.ttft_ms,
            "inference_latency_ms": self.inference_latency_ms,
            "latency_display": (
                f"{self.inference_latency_ms:.0f} ms (measured)"
                if self.inference_latency_ms is not None
                else "Not measured"
            ),
            "tokens_per_second": self.tokens_per_second,
            "success_rate": self.success_rate,
            "failure_rate": self.failure_rate,
            "last_error": self.last_error,
            "last_verified_at": self.last_verified_at,
            "last_benchmark_at": self.last_benchmark_at,
            "last_success_at": self.last_success_at,
            "is_default": self.is_default,
            "is_provisional": self.is_provisional,
            "recommendation_reason": self.recommendation_reason,
        }


class ModelIntelligenceService:
    """Manages cached provider catalogs, live discovery, bounded benchmarks, and ranking."""

    def __init__(
        self,
        credential_store: SessionCredentialStore,
        http_fetch_fn: Optional[Callable[[str, Dict[str, str], float], Tuple[int, Dict[str, Any], float]]] = None,
        stale_after_seconds: float = 300.0,
    ):
        self._store = credential_store
        self._http_fetch = http_fetch_fn or self._default_http_get
        self._stale_after = stale_after_seconds
        self._lock = threading.RLock()
        self._catalogs: Dict[Tuple[str, str], Dict[str, ModelRecord]] = {}
        self._refreshed_at: Dict[Tuple[str, str], float] = {}
        self._last_errors: Dict[Tuple[str, str], Optional[str]] = {}
        self._user_defaults: Dict[Tuple[str, str], str] = {}

    def _default_http_get(
        self, url: str, headers: Dict[str, str], timeout: float
    ) -> Tuple[int, Dict[str, Any], float]:
        t0 = time.perf_counter()
        req = urllib.request.Request(url, method="GET", headers=headers)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirectHandler())
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read(2_000_000)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return resp.status, json.loads(raw.decode("utf-8")), elapsed_ms

    def _ensure_documented_seed(self, actor: str, provider: str) -> Dict[str, ModelRecord]:
        key = (actor, provider)
        with self._lock:
            if key not in self._catalogs:
                seeded: Dict[str, ModelRecord] = {}
                meta = CLOUD_PROVIDER_CATALOG.get(provider, {})
                scope = meta.get("default_quota_scope", "Unknown")
                pricing = meta.get("billing_notice", "Unknown")
                for cm in meta.get("curated_models", []):
                    mid = cm["id"]
                    seeded[mid] = ModelRecord(
                        model_id=mid,
                        provider=provider,
                        label=cm.get("label", mid),
                        availability="documented_only",
                        verification_stage="documented",
                        context_window=cm.get("context_window"),
                        supports_tools=cm.get("supports_tools", "Unknown"),
                        pricing_summary=pricing,
                        rate_limit_scope=scope,
                    )
                self._catalogs[key] = seeded
            return self._catalogs[key]

    def set_user_default(self, actor: str, provider: str, model_id: str) -> None:
        with self._lock:
            self._user_defaults[(actor, provider)] = model_id

    def get_catalog(self, actor: str, provider: str) -> Dict[str, Any]:
        records_map = self._ensure_documented_seed(actor, provider)
        key = (actor, provider)
        with self._lock:
            refreshed = self._refreshed_at.get(key)
            stale = refreshed is None or (time.time() - refreshed) > self._stale_after
            ranked = self.rank_models(list(records_map.values()), user_default=self._user_defaults.get(key))
            return {
                "provider": provider,
                "last_refreshed_at": refreshed,
                "stale": stale,
                "error": self._last_errors.get(key),
                "recommended_default": ranked[0].model_id if ranked else None,
                "models": [m.to_dict() for m in ranked],
            }

    def refresh_provider_models(
        self,
        *,
        actor: str,
        provider: str,
        timeout: float = 15.0,
    ) -> Dict[str, Any]:
        """Perform explicit account-authorized model listing (no inference calls)."""
        prov = provider.lower().strip()
        records_map = self._ensure_documented_seed(actor, prov)
        key = (actor, prov)

        cred = self._store.get_eligible_credential(prov, actor=actor)
        if not cred:
            with self._lock:
                self._last_errors[key] = f"No eligible credential available for {prov}"
            return self.get_catalog(actor, prov)

        meta = CLOUD_PROVIDER_CATALOG.get(prov, {})
        if prov == "gemini":
            url = "https://generativelanguage.googleapis.com/v1beta/models"
            headers = {"x-goog-api-key": cred.api_key, "Accept": "application/json"}
        else:
            url = meta.get("models_endpoint", "")
            headers = {"Authorization": f"Bearer {cred.api_key}", "Accept": "application/json"}

        if not url:
            with self._lock:
                self._last_errors[key] = f"Provider {prov} does not define a models listing endpoint"
            return self.get_catalog(actor, prov)

        try:
            status, payload, conn_ms = self._http_fetch(url, headers, timeout)
            if status != 200:
                raise RuntimeError(f"HTTP {status}")

            listed_ids: List[Tuple[str, Optional[int], Optional[str]]] = []
            if prov == "gemini":
                for item in payload.get("models", []):
                    raw_name = str(item.get("name", ""))
                    mid = raw_name.split("/")[-1] if "/" in raw_name else raw_name
                    methods = item.get("supportedGenerationMethods") or []
                    if mid and ("generateContent" in methods or not methods):
                        listed_ids.append((mid, item.get("inputTokenLimit"), item.get("displayName")))
            else:
                for item in payload.get("data", []):
                    mid = str(item.get("id", ""))
                    if mid:
                        listed_ids.append((mid, item.get("context_window"), None))

            now = time.time()
            with self._lock:
                for mid, ctx_win, disp in listed_ids:
                    if mid in records_map:
                        rec = records_map[mid]
                        rec.availability = "available"
                        if rec.verification_stage == "documented":
                            rec.verification_stage = "account_listed"
                        rec.connection_latency_ms = round(conn_ms, 1)
                        rec.last_verified_at = now
                        if ctx_win:
                            rec.context_window = int(ctx_win)
                    else:
                        records_map[mid] = ModelRecord(
                            model_id=mid,
                            provider=prov,
                            label=disp or mid,
                            availability="available",
                            verification_stage="account_listed",
                            context_window=int(ctx_win) if ctx_win else None,
                            supports_tools="Unknown",
                            pricing_summary=meta.get("billing_notice", "Unknown"),
                            rate_limit_scope=meta.get("default_quota_scope", "Unknown"),
                            connection_latency_ms=round(conn_ms, 1),
                            last_verified_at=now,
                        )
                self._refreshed_at[key] = now
                self._last_errors[key] = None
        except urllib.error.HTTPError as err:
            safe_err = sanitize_error_text(f"HTTP {err.code} during model discovery", [cred.api_key])
            with self._lock:
                self._last_errors[key] = safe_err
        except Exception as exc:
            safe_err = sanitize_error_text(str(exc), [cred.api_key])
            with self._lock:
                self._last_errors[key] = safe_err

        return self.get_catalog(actor, prov)

    async def benchmark_model(
        self,
        *,
        adapter: CloudModelAdapter,
        actor: str,
        project_id: str,
    ) -> Dict[str, Any]:
        """Run a single bounded, non-confidential inference benchmark on an authorized adapter."""
        prov = adapter.provider_id()
        mid = adapter.model_id()
        records_map = self._ensure_documented_seed(actor, prov)
        rec = records_map.setdefault(
            mid,
            ModelRecord(model_id=mid, provider=prov, label=mid),
        )

        t0 = time.perf_counter()
        try:
            resp = await adapter.complete(
                [ModelMessage(role="user", content="Reply with OK.")],
                tools=None,
                options={"project_id": project_id, "actor": actor, "request_token": f"bench:{prov}:{mid}:{int(time.time())}"},
            )
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            now = time.time()
            with self._lock:
                rec.availability = "available"
                rec.inference_latency_ms = elapsed_ms
                rec.success_count += 1
                rec.last_error = None
                rec.last_benchmark_at = now
                rec.last_verified_at = now
                if rec.verification_stage in ("documented", "account_listed", "connectivity_tested"):
                    rec.verification_stage = "chat_tested"
                if resp.usage and resp.usage.completion_tokens > 0 and elapsed_ms > 0:
                    rec.tokens_per_second = round(resp.usage.completion_tokens / (elapsed_ms / 1000.0), 1)
            return {"status": "benchmarked", "model": rec.to_dict()}
        except Exception as exc:
            with self._lock:
                rec.failure_count += 1
                rec.last_error = sanitize_error_text(str(exc))
                rec.last_benchmark_at = time.time()
            raise

    def record_coding_observation(
        self,
        *,
        actor: str,
        provider: str,
        model_id: str,
        success: bool,
        used_tools: bool = False,
        latency_ms: Optional[float] = None,
        error: Optional[str] = None,
    ) -> None:
        """Update model intelligence record from actual coding-session execution."""
        records_map = self._ensure_documented_seed(actor, provider)
        rec = records_map.setdefault(model_id, ModelRecord(model_id=model_id, provider=provider, label=model_id))
        now = time.time()
        with self._lock:
            if success:
                rec.availability = "available"
                rec.success_count += 1
                rec.last_verified_at = now
                rec.last_error = None
                if latency_ms is not None:
                    rec.inference_latency_ms = round(latency_ms, 1)
                if used_tools:
                    rec.tool_call_success_count += 1
                    rec.supports_tools = True
                    rec.verification_stage = "coding_tested"
                elif rec.verification_stage in ("documented", "account_listed", "connectivity_tested"):
                    rec.verification_stage = "chat_tested"
            else:
                rec.failure_count += 1
                rec.last_error = sanitize_error_text(error or "Request failed")

    def rank_models(
        self,
        models: List[ModelRecord],
        *,
        user_default: Optional[str] = None,
        require_tools: bool = True,
    ) -> List[ModelRecord]:
        """Explainable ranking policy prioritizing availability, tool capability, reliability, and latency."""

        def _score(m: ModelRecord) -> Tuple[int, int, int, float, float]:
            is_user_pin = 1 if (user_default and m.model_id == user_default and m.availability != "unavailable") else 0
            avail_rank = 2 if m.availability == "available" else (1 if m.availability == "documented_only" else 0)
            tool_rank = 2 if m.supports_tools is True else (1 if m.supports_tools == "Unknown" else 0)
            if require_tools and m.supports_tools is False:
                tool_rank = -1
            sr = m.success_rate if m.success_rate is not None else 0.5
            lat_score = -(m.inference_latency_ms if m.inference_latency_ms is not None else 5000.0)
            return (is_user_pin, avail_rank, tool_rank, sr, lat_score)

        ordered = sorted(models, key=_score, reverse=True)
        for idx, m in enumerate(ordered):
            eligible = m.availability != "unavailable" and (not require_tools or m.supports_tools is not False)
            m.is_default = idx == 0 and eligible
            m.is_provisional = (
                m.inference_latency_ms is None
                and m.verification_stage not in ("chat_tested", "tool_calling_tested", "coding_tested")
            )
            if idx == 0:
                reasons = []
                if m.is_provisional:
                    reasons.append("Provisional recommendation (not yet verified by inference)")
                if user_default and m.model_id == user_default:
                    reasons.append("User-selected default")
                if m.availability == "available":
                    reasons.append("Verified available on account")
                elif m.availability == "documented_only":
                    reasons.append("Documented catalog entry (unverified)")
                if m.supports_tools is True:
                    reasons.append("Supports structured coding tools")
                if m.inference_latency_ms is not None:
                    reasons.append(f"Measured latency {m.inference_latency_ms:.0f} ms")
                else:
                    reasons.append("Latency not yet measured")
                m.recommendation_reason = "; ".join(reasons)
            else:
                m.recommendation_reason = "Fallback candidate"
        return ordered
