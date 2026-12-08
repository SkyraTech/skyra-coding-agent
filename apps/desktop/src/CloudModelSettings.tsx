import { useCallback, useEffect, useState } from "react";
import { api } from "./transport";

export interface CloudProviderInfo {
  id: string;
  name: string;
  endpoint: string;
  api_format: string;
  default_quota_scope: "key" | "project" | "organization";
  free_tier_summary: string;
  privacy_notice: string;
  billing_notice: string;
  credential_count?: number;
  active_credential_count?: number;
  health?: {
    state?: string;
    label?: string;
    healthy: boolean;
    configured?: boolean;
    cooldown_remaining_seconds: number;
    consecutive_failures: number;
  };
  curated_models: Array<{
    id: string;
    label: string;
    context_window: number;
    supports_tools: boolean;
  }>;
}

export interface CredentialMetadata {
  label: string;
  provider: string;
  redacted_key: string;
  enabled: boolean;
  priority: number;
  quota_scope: "key" | "project" | "organization";
  source_category?: string;
  is_valid: boolean;
  is_quarantined: boolean;
  cooldown_remaining_seconds: number;
  cooldown_reason: string | null;
  request_count: number;
  failure_count: number;
  last_status: number | null;
}

export interface RankedModelRecord {
  model_id: string;
  provider: string;
  label: string;
  availability: string;
  verification_stage: string;
  context_window: number | null;
  supports_tools: string | boolean;
  connection_latency_ms: number | null;
  inference_latency_ms: number | null;
  tokens_per_second: number | null;
  last_verified_at?: number | null;
  is_default: boolean;
  is_provisional?: boolean;
  recommendation_reason: string;
}

export interface CloudModelSettingsProps {
  projectId: string;
  onConfigChanged?: () => void;
  legacyCatalogueSlot?: React.ReactNode;
}

type SubTab = "providers" | "models" | "credentials" | "authorization" | "usage" | "advanced";

export function formatFriendlyCloudError(err: unknown): string {
  const msg = err instanceof Error ? err.message : String(err || "Unknown error");
  const lower = msg.toLowerCase();
  if (lower.includes("401") || lower.includes("403") || lower.includes("invalid") && lower.includes("key")) {
    return "Invalid or revoked API key. Check your session credential in Settings → AI Models.";
  }
  if (lower.includes("429") || lower.includes("rate limit")) {
    return "Rate limited by provider. Key placed in temporary cooldown.";
  }
  if (lower.includes("quota")) {
    return "Provider quota exhausted for this project or organization.";
  }
  if (lower.includes("consent") || lower.includes("authorized")) {
    return "Cloud source-transmission consent is required before sending context.";
  }
  if (lower.includes("tool")) {
    return "Selected model does not support structured tool calling.";
  }
  if (lower.includes("413") || lower.includes("too large")) {
    return "Context payload is too large for the selected model.";
  }
  if (lower.includes("cancel")) {
    return "Request was cancelled.";
  }
  if (lower.includes("502") || lower.includes("503") || lower.includes("504") || lower.includes("unavailable")) {
    return "Provider is currently unavailable. Try again later or switch providers.";
  }
  return msg;
}

export default function CloudModelSettings({ projectId, onConfigChanged, legacyCatalogueSlot }: CloudModelSettingsProps) {
  const [subTab, setSubTab] = useState<SubTab>("providers");
  const [providers, setProviders] = useState<CloudProviderInfo[]>([]);
  const [selectedMode, setSelectedMode] = useState<string>("deterministic");
  const [selectedModel, setSelectedModel] = useState<string>("deterministic-v11");
  const [localEndpoint, setLocalEndpoint] = useState<string>("http://127.0.0.1:11434/v1/chat/completions");
  const [credentials, setCredentials] = useState<CredentialMetadata[]>([]);
  const [preferredLabel, setPreferredLabel] = useState<string>("");

  // Ephemeral key entry state (cleared immediately on submit; never persisted to localStorage)
  const [keyLabel, setKeyLabel] = useState<string>("primary");
  const [apiKeyInput, setApiKeyInput] = useState<string>("");
  const [quotaScope, setQuotaScope] = useState<"key" | "project" | "organization">("project");

  // Authorization & budget state
  const [sourceScope, setSourceScope] = useState<string>("src/");
  const [requestBudget, setRequestBudget] = useState<number>(50);
  const [consentChecked, setConsentChecked] = useState<boolean>(false);

  // Runtime status
  const [activeConfig, setActiveConfig] = useState<any>(null);
  const [probeResult, setProbeResult] = useState<{ status: string; message: string } | null>(null);
  const [discoveredModels, setDiscoveredModels] = useState<any[]>([]);
  const [catalogModels, setCatalogModels] = useState<RankedModelRecord[]>([]);
  const [recommendedModel, setRecommendedModel] = useState<RankedModelRecord | null>(null);
  const [catalogSort, setCatalogSort] = useState<"rank" | "latency" | "name">("rank");
  const [routingMode, setRoutingMode] = useState<"manual" | "automatic">("manual");
  const [approvedProviders, setApprovedProviders] = useState<string[]>([]);
  const [allowProviderFallback, setAllowProviderFallback] = useState<boolean>(false);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState<boolean>(false);

  const isCloudMode =
    selectedMode === "gemini" ||
    selectedMode === "groq" ||
    selectedMode === "xai_grok" ||
    selectedMode === "nvidia";
  const activeProviderMeta = providers.find((p) => p.id === selectedMode) || null;

  const loadState = useCallback(async () => {
    try {
      const [provRes, cfgRes] = (await Promise.all([
        api.get("/v1/agent/cloud/providers"),
        api.get(projectId ? `/v1/agent/model/config?project_id=${encodeURIComponent(projectId)}` : "/v1/agent/model/config"),
      ])) as [any, any];
      const provList: CloudProviderInfo[] = provRes?.providers || [];
      setProviders(provList);
      setActiveConfig(cfgRes);
      if (cfgRes?.mode) {
        setSelectedMode(cfgRes.mode);
      }
      if (cfgRes?.model_id) {
        setSelectedModel(cfgRes.model_id);
      }
      if (cfgRes?.endpoint_url && cfgRes.mode === "local_openai") {
        setLocalEndpoint(cfgRes.endpoint_url);
      }
      if (cfgRes?.credential_label) {
        setPreferredLabel(cfgRes.credential_label);
      }
      if (cfgRes?.consent?.allowed_source_scope) {
        setSourceScope(cfgRes.consent.allowed_source_scope.join(", "));
      }
      if (cfgRes?.consent?.max_requests_budget) {
        setRequestBudget(cfgRes.consent.max_requests_budget);
      }
      setConsentChecked(Boolean(cfgRes?.is_authorized));
      if (projectId) {
        try {
          const polRes = (await api.get(
            `/v1/agent/cloud/routing/policy?project_id=${encodeURIComponent(projectId)}`,
          )) as any;
          if (polRes?.policy) {
            setRoutingMode(polRes.policy.mode === "automatic" ? "automatic" : "manual");
            setApprovedProviders(polRes.policy.approved_providers || []);
            setAllowProviderFallback(Boolean(polRes.policy.allow_provider_fallback));
          }
        } catch {
          // Routing policy defaults to manual
        }
      }
    } catch (err) {
      setErrorMessage(formatFriendlyCloudError(err));
    }
  }, [projectId]);

  const loadCatalog = useCallback(async (provider: string) => {
    if (!["gemini", "groq", "xai_grok", "nvidia"].includes(provider)) {
      setCatalogModels([]);
      setRecommendedModel(null);
      return;
    }
    try {
      const res = (await api.get(`/v1/agent/cloud/models/catalog?provider=${encodeURIComponent(provider)}`)) as any;
      setCatalogModels(res?.models || []);
      const recId = res?.recommended_default;
      const recObj = (res?.models || []).find((m: any) => m.model_id === recId) || (res?.models || [])[0] || null;
      setRecommendedModel(recObj);
    } catch {
      setCatalogModels([]);
      setRecommendedModel(null);
    }
  }, []);

  const loadCredentials = useCallback(async (provider: string) => {
    if (!["gemini", "groq", "xai_grok", "nvidia"].includes(provider)) {
      setCredentials([]);
      return;
    }
    try {
      const res = (await api.get(`/v1/agent/cloud/credentials?provider=${encodeURIComponent(provider)}`)) as any;
      const list: CredentialMetadata[] = res?.credentials || [];
      setCredentials(list);
      if (list.length > 0 && !list.some((c) => c.label === preferredLabel)) {
        setPreferredLabel(list[0].label);
      }
    } catch (err) {
      setErrorMessage(formatFriendlyCloudError(err));
    }
  }, [preferredLabel]);

  useEffect(() => {
    void loadState();
  }, [loadState]);

  useEffect(() => {
    void loadCredentials(selectedMode);
    void loadCatalog(selectedMode);
  }, [selectedMode, loadCredentials, loadCatalog]);

  const handleModeSelect = (mode: string) => {
    setSelectedMode(mode);
    setErrorMessage(null);
    setStatusMessage(null);
    setProbeResult(null);
    setDiscoveredModels([]);
    setConsentChecked(false);
    if (mode === "deterministic") {
      setSelectedModel("deterministic-v11");
    } else if (mode === "local_openai") {
      setSelectedModel("qwen2.5-coder");
    } else {
      const meta = providers.find((p) => p.id === mode);
      if (meta) {
        setQuotaScope(meta.default_quota_scope);
        if (meta.curated_models.length > 0) {
          setSelectedModel(meta.curated_models[0].id);
        }
      }
    }
  };

  const handleAddCredential = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!isCloudMode || !apiKeyInput.trim() || !keyLabel.trim()) return;
    setBusy(true);
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      await api.post("/v1/agent/cloud/credentials", {
        provider: selectedMode,
        label: keyLabel.trim(),
        api_key: apiKeyInput.trim(),
        priority: credentials.length,
        quota_scope: quotaScope,
      });
      setApiKeyInput(""); // Immediately clear raw key from UI memory
      setStatusMessage(`Added session credential '${keyLabel.trim()}' for ${selectedMode}.`);
      await loadCredentials(selectedMode);
    } catch (err) {
      setErrorMessage(formatFriendlyCloudError(err));
    } finally {
      setBusy(false);
    }
  };

  const handleToggleCredential = async (label: string, enabled: boolean) => {
    setBusy(true);
    setErrorMessage(null);
    try {
      await api.post(`/v1/agent/cloud/credentials/${encodeURIComponent(selectedMode)}/${encodeURIComponent(label)}/toggle`, { enabled });
      await loadCredentials(selectedMode);
    } catch (err) {
      setErrorMessage(formatFriendlyCloudError(err));
    } finally {
      setBusy(false);
    }
  };

  const handlePreferCredential = async (label: string) => {
    setBusy(true);
    setErrorMessage(null);
    try {
      await api.post(`/v1/agent/cloud/credentials/${encodeURIComponent(selectedMode)}/${encodeURIComponent(label)}/prefer`, {});
      setPreferredLabel(label);
      await loadCredentials(selectedMode);
    } catch (err) {
      setErrorMessage(formatFriendlyCloudError(err));
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteCredential = async (label: string) => {
    setBusy(true);
    setErrorMessage(null);
    try {
      await api.delete(`/v1/agent/cloud/credentials/${encodeURIComponent(selectedMode)}/${encodeURIComponent(label)}`);
      await loadCredentials(selectedMode);
      setStatusMessage(`Removed credential '${label}'.`);
    } catch (err) {
      setErrorMessage(formatFriendlyCloudError(err));
    } finally {
      setBusy(false);
    }
  };

  const handleAuthorizeAndActivate = async () => {
    if (!projectId) {
      setErrorMessage("Select a project before authorizing a model provider.");
      return;
    }
    if (isCloudMode && !consentChecked) {
      setErrorMessage("Review the privacy notice and check explicit authorization first.");
      return;
    }
    setBusy(true);
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      const scopes = sourceScope
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      const res = await api.post("/v1/agent/model/config", {
        mode: selectedMode,
        model_id: selectedModel,
        endpoint_url: selectedMode === "local_openai" ? localEndpoint : undefined,
        project_id: projectId,
        enabled: true,
        user_authorized: selectedMode === "deterministic" ? true : consentChecked,
        credential_label: isCloudMode ? (preferredLabel || credentials[0]?.label || undefined) : undefined,
        allowed_source_scope: isCloudMode ? (scopes.length > 0 ? scopes : ["src/"]) : undefined,
        request_budget: isCloudMode ? requestBudget : undefined,
        live_calls_enabled: isCloudMode ? consentChecked : undefined,
      });
      setActiveConfig(res);
      setStatusMessage(`Active provider updated: ${selectedMode} (${selectedModel}).`);
      onConfigChanged?.();
    } catch (err) {
      setErrorMessage(formatFriendlyCloudError(err));
    } finally {
      setBusy(false);
    }
  };

  const handleTestConnectivity = async () => {
    setBusy(true);
    setErrorMessage(null);
    try {
      const res = (await api.post(
        projectId ? `/v1/agent/model/probe?project_id=${encodeURIComponent(projectId)}` : "/v1/agent/model/probe",
        {},
      )) as any;
      setProbeResult({ status: res.status || "unknown", message: res.message || "Probe completed." });
      await loadState();
      onConfigChanged?.();
    } catch (err) {
      setErrorMessage(formatFriendlyCloudError(err));
    } finally {
      setBusy(false);
    }
  };

  const handleDiscoverModels = async () => {
    if (!projectId) return;
    setBusy(true);
    setErrorMessage(null);
    try {
      const res = (await api.post(`/v1/agent/cloud/models/discover?project_id=${encodeURIComponent(projectId)}`, {})) as any;
      setDiscoveredModels(res?.models || []);
    } catch (err) {
      setErrorMessage(formatFriendlyCloudError(err));
    } finally {
      setBusy(false);
    }
  };

  const handleImportCredentials = async () => {
    setBusy(true);
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      const res = (await api.post("/v1/agent/cloud/credentials/import", {})) as any;
      await loadCredentials(selectedMode);
      await loadState();
      setStatusMessage(
        `Imported ${res?.imported_count ?? 0} Skyra credentials (${res?.skipped_duplicates ?? 0} duplicates skipped).`,
      );
    } catch (err) {
      setErrorMessage(formatFriendlyCloudError(err));
    } finally {
      setBusy(false);
    }
  };

  const handleRefreshCatalog = async () => {
    if (!isCloudMode) return;
    setBusy(true);
    setErrorMessage(null);
    try {
      const res = (await api.post(`/v1/agent/cloud/models/refresh?provider=${encodeURIComponent(selectedMode)}`, {})) as any;
      setCatalogModels(res?.models || []);
      const recId = res?.recommended_default;
      const recObj = (res?.models || []).find((m: any) => m.model_id === recId) || (res?.models || [])[0] || null;
      setRecommendedModel(recObj);
      setStatusMessage(
        res?.error
          ? `Catalog refresh note: ${res.error}`
          : `Refreshed ${selectedMode} model catalog (${res?.models?.length ?? 0} models).`,
      );
    } catch (err) {
      setErrorMessage(formatFriendlyCloudError(err));
    } finally {
      setBusy(false);
    }
  };

  const handleBenchmarkModel = async () => {
    if (!projectId || !isCloudMode) return;
    setBusy(true);
    setErrorMessage(null);
    try {
      const res = (await api.post("/v1/agent/cloud/models/benchmark", {
        provider: selectedMode,
        model_id: selectedModel,
        project_id: projectId,
      })) as any;
      await loadCatalog(selectedMode);
      if (res?.status === "ok") {
        setStatusMessage(`Benchmarked ${selectedModel}: ${res.inference_latency_ms} ms inference.`);
      } else {
        setErrorMessage(res?.error || `Benchmark failed for ${selectedModel}.`);
      }
    } catch (err) {
      setErrorMessage(formatFriendlyCloudError(err));
    } finally {
      setBusy(false);
    }
  };

  const handleSaveRoutingPolicy = async (preferredModelOverride?: string) => {
    if (!projectId) return;
    if (routingMode === "automatic" && approvedProviders.length === 0) {
      setErrorMessage("Automatic routing mode requires at least one explicitly approved provider.");
      return;
    }
    setBusy(true);
    setErrorMessage(null);
    try {
      const preferredMap: Record<string, string> = {};
      if (isCloudMode && (preferredModelOverride || selectedModel)) {
        preferredMap[selectedMode] = preferredModelOverride || selectedModel;
      }
      const res = (await api.post("/v1/agent/cloud/routing/policy", {
        project_id: projectId,
        mode: routingMode,
        approved_providers: approvedProviders,
        preferred_model_by_provider: preferredMap,
        allow_model_fallback: true,
        allow_provider_fallback: allowProviderFallback,
      })) as any;
      if (res?.policy) {
        setRoutingMode(res.policy.mode === "automatic" ? "automatic" : "manual");
        setApprovedProviders(res.policy.approved_providers || []);
      }
      await loadCatalog(selectedMode);
      setStatusMessage(`Routing policy saved (${routingMode} mode).`);
      onConfigChanged?.();
    } catch (err) {
      setErrorMessage(formatFriendlyCloudError(err));
    } finally {
      setBusy(false);
    }
  };

  const handleRevokeAndDisconnect = async () => {
    if (!projectId) return;
    setBusy(true);
    setErrorMessage(null);
    try {
      const res = await api.post("/v1/agent/cloud/consent/revoke", { project_id: projectId });
      setActiveConfig(res);
      setSelectedMode("deterministic");
      setSelectedModel("deterministic-v11");
      setConsentChecked(false);
      setProbeResult(null);
      setStatusMessage("Cloud authorization revoked. Reverted to Deterministic mode.");
      onConfigChanged?.();
    } catch (err) {
      setErrorMessage(formatFriendlyCloudError(err));
    } finally {
      setBusy(false);
    }
  };

  const capabilityStatuses: Record<string, string> = activeConfig?.capabilities?.capability_statuses || {};

  return (
    <div className="cloud-model-settings" data-testid="cloud-model-settings">
      <div className="cloud-settings-subtabs" role="tablist" aria-label="AI Model Settings Sections" style={{ display: "flex", gap: "6px", flexWrap: "wrap", marginBottom: "14px" }}>
        {(["providers", "credentials", "models", "authorization", "usage", "advanced"] as SubTab[]).map((tab) => (
          <button
            key={tab}
            type="button"
            role="tab"
            id={`ai-settings-tab-${tab}`}
            aria-selected={subTab === tab}
            className={`model-action-btn ${subTab === tab ? "active" : ""}`}
            style={{
              fontWeight: subTab === tab ? 700 : 500,
              borderColor: subTab === tab ? "var(--accent)" : undefined,
            }}
            onClick={() => setSubTab(tab)}
          >
            {tab.charAt(0).toUpperCase() + tab.slice(1)}
          </button>
        ))}
      </div>

      {errorMessage && (
        <div className="model-warning-box" role="alert" style={{ marginBottom: "10px", borderColor: "var(--danger, #e5534b)" }}>
          <span>⚠️ {errorMessage}</span>
        </div>
      )}
      {statusMessage && (
        <div className="model-status-banner" role="status" style={{ marginBottom: "10px", padding: "8px 10px", borderRadius: "6px", background: "var(--surface-2)" }}>
          <span>✓ {statusMessage}</span>
        </div>
      )}

      {subTab === "providers" && (
        <div className="cloud-settings-section">
          <h4>Select AI Provider Strategy</h4>
          <p className="muted" style={{ fontSize: "12px", marginBottom: "10px" }}>
            Cloud-first, local-optional. Select a cloud provider, local loopback server, or deterministic test mode.
          </p>
          <div style={{ display: "grid", gap: "8px" }}>
            {[
              { id: "gemini", title: "Google Gemini", desc: "Cloud · Official Google AI Studio API (Project-scoped limits)" },
              { id: "groq", title: "Groq Cloud", desc: "Cloud · Fast LPU inference (Organization-scoped limits)" },
              { id: "xai_grok", title: "xAI Grok", desc: "Cloud · xAI frontier models (Paid / trial credits)" },
              { id: "nvidia", title: "NVIDIA NIM", desc: "Cloud · NVIDIA NIM OpenAI-compatible developer endpoints" },
              { id: "local_openai", title: "Local OpenAI (Loopback)", desc: "Local · 127.0.0.1 / localhost only (Ollama, LM Studio, vLLM)" },
              { id: "deterministic", title: "Deterministic Mode", desc: "Offline · Reproducible test procedures, zero network calls" },
            ].map((item) => {
              const pInfo = providers.find((p) => p.id === item.id);
              const credCount = pInfo?.active_credential_count ?? 0;
              const healthLabel = pInfo?.health?.label || (credCount === 0 ? "Not configured" : "Credentials available (unverified)");
              return (
              <label
                key={item.id}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  padding: "8px 12px",
                  borderRadius: "6px",
                  border: `1px solid ${selectedMode === item.id ? "var(--accent)" : "var(--border)"}`,
                  cursor: "pointer",
                }}
              >
                <div>
                  <input
                    type="radio"
                    name="provider-mode"
                    value={item.id}
                    checked={selectedMode === item.id}
                    onChange={() => handleModeSelect(item.id)}
                    style={{ marginRight: "8px" }}
                  />
                  <strong>{item.title}</strong>
                  <div className="muted" style={{ fontSize: "12px", marginLeft: "22px" }}>
                    {item.desc}
                    {pInfo ? ` · Keys: ${credCount} · ${healthLabel}` : ""}
                  </div>
                </div>
                {activeConfig?.mode === item.id && (
                  <span className="badge badge-status-ready" style={{ fontSize: "11px" }}>Active</span>
                )}
              </label>
              );
            })}
          </div>
          {selectedMode === "local_openai" && (
            <div style={{ marginTop: "10px" }}>
              <label className="model-field-label" htmlFor="settings-local-endpoint">
                <span>Loopback Endpoint:</span>
                <input
                  id="settings-local-endpoint"
                  type="text"
                  className="model-field-input"
                  value={localEndpoint}
                  onChange={(e) => setLocalEndpoint(e.target.value)}
                />
              </label>
            </div>
          )}
        </div>
      )}

      {subTab === "credentials" && (
        <div className="cloud-settings-section">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "8px", marginBottom: "8px" }}>
            <h4 style={{ margin: 0 }}>API Credentials ({selectedMode})</h4>
            <button
              type="button"
              className="model-action-btn"
              data-testid="import-skyra-credentials-btn"
              disabled={busy}
              onClick={handleImportCredentials}
            >
              Import Existing Skyra Credentials
            </button>
          </div>
          {!isCloudMode ? (
            <p className="muted">API credentials are only required for cloud providers (Gemini, Groq, xAI Grok, NVIDIA NIM).</p>
          ) : (
            <>
              <p className="muted" style={{ fontSize: "12px", marginBottom: "10px" }}>
                Keys are protected with user-scoped Windows DPAPI outside SQLite Schema v11 and never stored in browser storage or logs.
              </p>
              <form onSubmit={handleAddCredential} style={{ display: "grid", gap: "8px", marginBottom: "14px" }}>
                <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
                  <input
                    type="text"
                    placeholder="Label (e.g. groq_primary)"
                    aria-label="Credential label"
                    value={keyLabel}
                    onChange={(e) => setKeyLabel(e.target.value)}
                    className="model-field-input"
                    style={{ flex: "1 1 140px" }}
                    required
                  />
                  <input
                    type="password"
                    placeholder="Paste API key (cleared after submit)"
                    aria-label="API key"
                    value={apiKeyInput}
                    onChange={(e) => setApiKeyInput(e.target.value)}
                    className="model-field-input"
                    style={{ flex: "2 1 220px" }}
                    autoComplete="off"
                    required
                  />
                  <select
                    aria-label="Quota scope"
                    value={quotaScope}
                    onChange={(e) => setQuotaScope(e.target.value as any)}
                    className="model-field-input"
                  >
                    <option value="project">Project Quota</option>
                    <option value="organization">Organization Quota</option>
                    <option value="key">Per-Key Quota</option>
                  </select>
                </div>
                <div>
                  <button type="submit" className="model-action-btn" disabled={busy || !apiKeyInput.trim()}>
                    Add Session Key
                  </button>
                </div>
              </form>

              <div className="credential-list" style={{ display: "grid", gap: "6px" }}>
                {credentials.length === 0 ? (
                  <p className="muted" style={{ fontSize: "12px" }}>No session credentials configured for {selectedMode}.</p>
                ) : (
                  credentials.map((c) => (
                    <div
                      key={c.label}
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        padding: "8px 10px",
                        borderRadius: "6px",
                        border: "1px solid var(--border)",
                      }}
                    >
                      <div>
                        <strong>{c.label}</strong>{" "}
                        <code style={{ fontSize: "12px" }}>{c.redacted_key}</code>{" "}
                        <span className="badge" style={{ fontSize: "11px" }}>
                          {c.source_category && c.source_category !== "manual_entry"
                            ? `Imported · ${c.source_category}`
                            : "Manual / Session"}
                        </span>{" "}
                        <span className="muted" style={{ fontSize: "12px" }}>({c.quota_scope} · DPAPI Vault)</span>
                        <div className="muted" style={{ fontSize: "12px" }}>
                          {!c.is_valid
                            ? "Invalid/Revoked"
                            : c.is_quarantined
                            ? `Cooldown (${c.cooldown_remaining_seconds}s)`
                            : c.enabled
                            ? c.priority === 0
                              ? "Preferred · Ready"
                              : "Backup · Ready"
                            : "Disabled"}
                          {" · "}Requests: {c.request_count}
                        </div>
                      </div>
                      <div style={{ display: "flex", gap: "6px" }}>
                        <button type="button" className="model-action-btn" disabled={busy} onClick={handleRefreshCatalog}>
                          Test
                        </button>
                        <button type="button" className="model-action-btn" disabled={busy || c.priority === 0} onClick={() => handlePreferCredential(c.label)}>
                          Prefer
                        </button>
                        <button type="button" className="model-action-btn" disabled={busy} onClick={() => handleToggleCredential(c.label, !c.enabled)}>
                          {c.enabled ? "Disable" : "Enable"}
                        </button>
                        <button type="button" className="model-action-btn" disabled={busy} onClick={() => handleDeleteCredential(c.label)}>
                          Remove
                        </button>
                      </div>
                    </div>
                  ))
                )}
              </div>
            </>
          )}
        </div>
      )}

      {subTab === "models" && (
        <div className="cloud-settings-section">
          <h4>Model Selection & Capabilities</h4>
          <div style={{ display: "grid", gap: "8px", marginBottom: "12px" }}>
            {activeProviderMeta ? (
              <select
                aria-label="Select model"
                value={selectedModel}
                onChange={(e) => setSelectedModel(e.target.value)}
                className="model-field-input"
              >
                {activeProviderMeta.curated_models.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.label} ({m.id}) — {Math.round(m.context_window / 1000)}k ctx
                  </option>
                ))}
              </select>
            ) : (
              <input
                type="text"
                aria-label="Model identifier"
                value={selectedModel}
                onChange={(e) => setSelectedModel(e.target.value)}
                className="model-field-input"
              />
            )}
            <label className="model-field-label">
              <span style={{ fontSize: "12px" }}>Manual Override Model ID (optional):</span>
              <input
                type="text"
                value={selectedModel}
                onChange={(e) => setSelectedModel(e.target.value)}
                className="model-field-input"
              />
            </label>
          </div>

          {isCloudMode && (
            <div style={{ marginBottom: "12px" }}>
              <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", alignItems: "center", marginBottom: "8px" }}>
                <button type="button" className="model-action-btn" data-testid="refresh-catalog-btn" disabled={busy} onClick={handleRefreshCatalog}>
                  Refresh Models
                </button>
                <button type="button" className="model-action-btn" data-testid="benchmark-model-btn" disabled={busy || !projectId} onClick={handleBenchmarkModel}>
                  Benchmark Selected
                </button>
                <button type="button" className="model-action-btn" disabled={busy || !projectId} onClick={() => handleSaveRoutingPolicy(selectedModel)}>
                  Set Default
                </button>
                <select
                  aria-label="Sort models"
                  value={catalogSort}
                  onChange={(e) => setCatalogSort(e.target.value as any)}
                  className="model-field-input"
                  style={{ width: "auto" }}
                >
                  <option value="rank">Sort: Recommended</option>
                  <option value="latency">Sort: Lowest Latency</option>
                  <option value="name">Sort: Name</option>
                </select>
              </div>
              {recommendedModel && (
                <div className="model-status-banner" style={{ fontSize: "12px", padding: "6px 10px", borderRadius: "6px", background: "var(--surface-2)", marginBottom: "8px" }}>
                  <strong>
                    {recommendedModel.is_provisional ? "Provisional Default" : "Recommended"} ({recommendedModel.model_id}):
                  </strong>{" "}
                  {recommendedModel.recommendation_reason}
                  {recommendedModel.last_verified_at ? ` · Last verified: ${new Date(recommendedModel.last_verified_at * 1000).toLocaleTimeString()}` : ""}
                </div>
              )}
              {catalogModels.length > 0 && (
                <div style={{ overflowX: "auto", marginBottom: "8px" }}>
                  <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "12px" }} data-testid="model-ranking-table">
                    <thead>
                      <tr style={{ textAlign: "left", borderBottom: "1px solid var(--border)" }}>
                        <th style={{ padding: "4px 6px" }}>Model</th>
                        <th style={{ padding: "4px 6px" }}>Availability</th>
                        <th style={{ padding: "4px 6px" }}>Tools</th>
                        <th style={{ padding: "4px 6px" }}>Inference latency</th>
                        <th style={{ padding: "4px 6px" }}>Status</th>
                        <th style={{ padding: "4px 6px" }}>Default</th>
                      </tr>
                    </thead>
                    <tbody>
                      {[...catalogModels]
                        .sort((a, b) => {
                          if (catalogSort === "name") return a.model_id.localeCompare(b.model_id);
                          if (catalogSort === "latency") {
                            return (a.inference_latency_ms ?? 1e9) - (b.inference_latency_ms ?? 1e9);
                          }
                          return 0;
                        })
                        .map((m) => (
                          <tr
                            key={m.model_id}
                            onClick={() => setSelectedModel(m.model_id)}
                            style={{
                              cursor: "pointer",
                              borderBottom: "1px solid var(--border)",
                              background: selectedModel === m.model_id ? "var(--surface-2)" : undefined,
                            }}
                          >
                            <td style={{ padding: "4px 6px" }}><code>{m.model_id}</code></td>
                            <td style={{ padding: "4px 6px" }}>{m.availability}</td>
                            <td style={{ padding: "4px 6px" }}>{String(m.supports_tools)}</td>
                            <td style={{ padding: "4px 6px" }}>
                              {m.inference_latency_ms != null
                                ? `${m.inference_latency_ms} ms`
                                : "Not measured"}
                            </td>
                            <td style={{ padding: "4px 6px" }}>{m.verification_stage}</td>
                            <td style={{ padding: "4px 6px" }}>
                              {m.is_default ? (m.is_provisional ? "Provisional" : "★ Default") : ""}
                            </td>
                          </tr>
                        ))}
                    </tbody>
                  </table>
                </div>
              )}
              <button type="button" className="model-action-btn" disabled={busy} onClick={handleDiscoverModels}>
                Discover Models (User-Triggered)
              </button>
              {discoveredModels.length > 0 && (
                <div style={{ marginTop: "8px", fontSize: "12px" }}>
                  {discoveredModels.map((dm) => (
                    <div key={dm.id}>
                      • <code>{dm.id}</code> — {dm.account_verified ? "Account verified" : "Documented only (unverified)"}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          <div style={{ fontSize: "12px", borderTop: "1px solid var(--border)", paddingTop: "8px" }}>
            <strong>Capability Status:</strong>
            <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", marginTop: "6px" }}>
              {Object.entries(capabilityStatuses).length === 0 ? (
                <span className="muted">Not tested — authorize and probe to verify capabilities.</span>
              ) : (
                Object.entries(capabilityStatuses).map(([cap, status]) => (
                  <span key={cap} className="badge" style={{ fontSize: "11px" }}>
                    {cap}: {status}
                  </span>
                ))
              )}
            </div>
          </div>
          {legacyCatalogueSlot && (
            <details style={{ marginTop: "12px", borderTop: "1px solid var(--border)", paddingTop: "8px" }}>
              <summary style={{ cursor: "pointer", fontSize: "12px", fontWeight: 600 }}>
                Project Model Bindings &amp; Local Catalogue
              </summary>
              <div style={{ marginTop: "8px" }}>{legacyCatalogueSlot}</div>
            </details>
          )}
        </div>
      )}

      {subTab === "authorization" && (
        <div className="cloud-settings-section">
          <h4>Source-Transmission Authorization & Privacy</h4>
          {activeProviderMeta && (
            <div className="model-warning-box" style={{ marginBottom: "10px", fontSize: "12px" }}>
              <div><strong>Destination:</strong> <code>{activeProviderMeta.endpoint}</code></div>
              <div style={{ marginTop: "4px" }}><strong>Quota Scope:</strong> {activeProviderMeta.free_tier_summary}</div>
              <div style={{ marginTop: "4px" }}><strong>Privacy Notice:</strong> {activeProviderMeta.privacy_notice}</div>
              <div style={{ marginTop: "4px" }}><strong>Billing:</strong> {activeProviderMeta.billing_notice}</div>
            </div>
          )}

          {isCloudMode && (
            <div style={{ display: "grid", gap: "8px", marginBottom: "12px" }}>
              <div style={{ fontSize: "12px", padding: "8px 10px", borderRadius: "6px", border: "1px solid var(--border)" }} data-testid="authorization-summary">
                <div><strong>Project:</strong> {projectId || "(none)"} · <strong>Default:</strong> {selectedMode} / {selectedModel}</div>
                <div><strong>Cloud Transmission:</strong> {activeConfig?.is_authorized ? "Enabled (consented)" : "Disabled"} · <strong>Budget:</strong> {requestBudget} reqs · <strong>Scope:</strong> {sourceScope || "src/"}</div>
                <div><strong>Failover Providers:</strong> {routingMode === "automatic" && approvedProviders.length > 0 ? approvedProviders.join(", ") : "None (pinned)"}</div>
              </div>
              <label className="model-field-label">
                <span>Approved Source Scope (comma-separated prefixes):</span>
                <input
                  type="text"
                  value={sourceScope}
                  onChange={(e) => setSourceScope(e.target.value)}
                  className="model-field-input"
                  placeholder="src/, tests/"
                />
              </label>
              <label className="model-field-label">
                <span>Request Budget:</span>
                <input
                  type="number"
                  min={1}
                  max={500}
                  value={requestBudget}
                  onChange={(e) => setRequestBudget(Number(e.target.value) || 50)}
                  className="model-field-input"
                />
              </label>
              <label style={{ display: "flex", alignItems: "center", gap: "8px", fontSize: "12px", cursor: "pointer" }}>
                <input
                  type="checkbox"
                  checked={consentChecked}
                  onChange={(e) => setConsentChecked(e.target.checked)}
                />
                <span>
                  I authorize transmitting scoped source context from project <strong>{projectId || "(none)"}</strong> to{" "}
                  <strong>{selectedMode}</strong> ({selectedModel}).
                </span>
              </label>
              <div style={{ borderTop: "1px solid var(--border)", paddingTop: "8px", marginTop: "4px" }}>
                <div style={{ fontSize: "12px", fontWeight: 600, marginBottom: "6px" }}>Routing &amp; Failover Mode</div>
                <div style={{ display: "flex", gap: "12px", fontSize: "12px", marginBottom: "6px" }}>
                  <label style={{ cursor: "pointer" }}>
                    <input
                      type="radio"
                      name="routing-mode"
                      value="manual"
                      checked={routingMode === "manual"}
                      onChange={() => setRoutingMode("manual")}
                      style={{ marginRight: "4px" }}
                    />
                    Manual (Pinned model &amp; provider)
                  </label>
                  <label style={{ cursor: "pointer" }}>
                    <input
                      type="radio"
                      name="routing-mode"
                      value="automatic"
                      checked={routingMode === "automatic"}
                      onChange={() => setRoutingMode("automatic")}
                      style={{ marginRight: "4px" }}
                    />
                    Automatic (Health-aware within approved providers)
                  </label>
                </div>
                {routingMode === "automatic" && (
                  <div style={{ display: "grid", gap: "6px", fontSize: "12px", marginBottom: "6px" }}>
                    <div style={{ display: "flex", gap: "10px", flexWrap: "wrap" }}>
                      {["gemini", "groq", "xai_grok", "nvidia"].map((pid) => (
                        <label key={pid} style={{ cursor: "pointer" }}>
                          <input
                            type="checkbox"
                            checked={approvedProviders.includes(pid)}
                            onChange={(e) => {
                              setApprovedProviders((prev) =>
                                e.target.checked ? [...prev, pid] : prev.filter((p) => p !== pid),
                              );
                            }}
                            style={{ marginRight: "4px" }}
                          />
                          {pid}
                        </label>
                      ))}
                    </div>
                    <label style={{ cursor: "pointer" }}>
                      <input
                        type="checkbox"
                        checked={allowProviderFallback}
                        onChange={(e) => setAllowProviderFallback(e.target.checked)}
                        style={{ marginRight: "6px" }}
                      />
                      Allow automatic failover across approved providers with valid project consent
                    </label>
                  </div>
                )}
                <button type="button" className="model-action-btn" data-testid="save-routing-policy-btn" disabled={busy || !projectId} onClick={() => handleSaveRoutingPolicy()}>
                  Save Routing Policy
                </button>
              </div>
            </div>
          )}

          <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
            <button type="button" className="model-action-btn" disabled={busy} onClick={handleAuthorizeAndActivate}>
              {isCloudMode ? "Authorize & Activate" : "Activate Provider"}
            </button>
            <button type="button" className="model-action-btn" disabled={busy} onClick={handleTestConnectivity}>
              Test Connectivity
            </button>
            <button type="button" className="model-action-btn" disabled={busy} onClick={handleRevokeAndDisconnect}>
              Disconnect & Revoke
            </button>
          </div>

          {probeResult && (
            <div style={{ marginTop: "10px", fontSize: "12px" }}>
              <strong>Probe Result ({probeResult.status}):</strong> {probeResult.message}
            </div>
          )}
        </div>
      )}

      {subTab === "usage" && (
        <div className="cloud-settings-section">
          <h4>Session Usage & Quota State</h4>
          <div style={{ fontSize: "12px", display: "grid", gap: "6px" }}>
            <div><strong>Active Mode:</strong> {activeConfig?.mode || "deterministic"}</div>
            <div><strong>Active Model:</strong> {activeConfig?.model_id || "deterministic-v11"}</div>
            <div><strong>State:</strong> {activeConfig?.model_state || "ready"}</div>
            {activeConfig?.consent && (
              <div>
                <strong>Budget Used:</strong> {activeConfig.consent.requests_used} / {activeConfig.consent.max_requests_budget} requests
              </div>
            )}
            {credentials.map((c) => (
              <div key={c.label}>
                <strong>{c.label}:</strong> {c.request_count} requests, {c.failure_count} failures
                {c.is_quarantined ? ` (Cooldown: ${c.cooldown_remaining_seconds}s)` : ""}
              </div>
            ))}
          </div>
        </div>
      )}

      {subTab === "advanced" && (
        <div className="cloud-settings-section">
          <h4>Advanced Security & Boundary Policy</h4>
          <ul style={{ fontSize: "12px", paddingLeft: "18px", lineHeight: 1.6 }}>
            <li>Credentials are strictly session-only in backend memory and never stored in SQLite Schema v11 or browser storage.</li>
            <li>Secret files (<code>.env</code>, <code>id_rsa</code>, <code>credentials.json</code>, private keys) are blocked from cloud payloads.</li>
            <li>Provider switches automatically revoke prior destination consent and require fresh human authorization.</li>
            <li>Shared project/organization quota exhaustion halts key-hopping immediately to respect provider terms.</li>
          </ul>
        </div>
      )}
    </div>
  );
}
