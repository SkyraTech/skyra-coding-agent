import { useState, useEffect } from "react";
import { api, getAuthToken, setAuthToken, getAuthPrincipal, setAuthPrincipal, ServiceError } from "./transport";

export interface AuthSessionBarProps {
  onSessionChange?: () => void;
}

export default function AuthSessionBar({ onSessionChange }: AuthSessionBarProps) {
  const [principal, setPrincipalState] = useState<{ actor: string; role: string } | null>(getAuthPrincipal());
  const [, setTokenState] = useState<string | null>(getAuthToken());
  const [connected, setConnected] = useState<boolean | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [rawTokenInput, setRawTokenInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const checkConnection = async () => {
    try {
      const res = await api.get("/ready") as { status?: string };
      setConnected(res && res.status === "ready");
    } catch {
      setConnected(false);
    }
  };

  const checkSession = async () => {
    const curToken = getAuthToken();
    if (!curToken) {
      setPrincipalState(null);
      return;
    }
    try {
      const session = await api.get("/v1/auth/session") as { actor: string; role: string };
      setPrincipalState(session);
      setAuthPrincipal(session);
    } catch {
      // Token invalid or unauthenticated - clear stale token
      setPrincipalState(null);
      setAuthPrincipal(null);
      setAuthToken(null);
      setTokenState("");
    }
  };

  useEffect(() => {
    void checkConnection();
    void checkSession();
    const interval = setInterval(() => {
      void checkConnection();
    }, 10000);
    return () => clearInterval(interval);
  }, []);

  const handleDevSignIn = async (role: "controller" | "human_reviewer" | "worker") => {
    setBusy(true);
    setError("");
    try {
      const actor = role === "human_reviewer" ? "human_reviewer" : (role === "worker" ? "worker_agent" : "skyra_dev");
      const res = await api.post("/v1/auth/dev-session", { actor, role }) as { token: string; actor: string; role: string };
      setAuthToken(res.token);
      setAuthPrincipal({ actor: res.actor, role: res.role });
      setTokenState(res.token);
      setPrincipalState({ actor: res.actor, role: res.role });
      setModalOpen(false);
      onSessionChange?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Authentication failed");
    } finally {
      setBusy(false);
    }
  };

  const handleCustomSignIn = async () => {
    if (!rawTokenInput.trim()) {
      setError("Token cannot be empty");
      return;
    }
    setBusy(true);
    setError("");
    try {
      setAuthToken(rawTokenInput.trim());
      const session = await api.get("/v1/auth/session") as { actor: string; role: string };
      setAuthPrincipal(session);
      setTokenState(rawTokenInput.trim());
      setPrincipalState(session);
      setModalOpen(false);
      onSessionChange?.();
    } catch (e) {
      setAuthToken(null);
      setError(e instanceof ServiceError ? e.message : "Token validation failed");
    } finally {
      setBusy(false);
    }
  };

  const handleSignOut = async () => {
    try {
      await api.post("/v1/auth/revoke", {});
    } catch {
      // Best-effort remote revocation
    }
    setAuthToken(null);
    setAuthPrincipal(null);
    setTokenState(null);
    setPrincipalState(null);
    onSessionChange?.();
  };

  return (
    <div className="auth-session-bar" role="region" aria-label="Authentication & Service Status">
      <div className="auth-status-cluster">
        <span
          className={`service-dot ${connected === true ? "online" : (connected === false ? "offline" : "checking")}`}
          title={connected ? "Coding Agent Service connected" : "Coding Agent Service offline"}
          aria-hidden="true"
        />
        <span className="service-status-label">
          {connected ? "Service Ready" : (connected === false ? "Service Offline" : "Connecting...")}
        </span>
      </div>

      <div className="auth-principal-cluster">
        {principal ? (
          <div className="principal-badge">
            <span className="role-tag" data-role={principal.role}>
              {principal.role}
            </span>
            <span className="actor-name">{principal.actor}</span>
            <button
              type="button"
              className="auth-signout-btn"
              onClick={handleSignOut}
              title="Sign out & revoke token"
            >
              Sign out
            </button>
          </div>
        ) : (
          <div className="unauth-badge">
            <span className="unauth-label">Not authenticated</span>
            <button
              type="button"
              className="primary auth-signin-btn"
              onClick={() => setModalOpen(true)}
            >
              Sign in
            </button>
          </div>
        )}
      </div>

      {modalOpen && (
        <div className="auth-modal-backdrop" onClick={() => !busy && setModalOpen(false)}>
          <div
            className="auth-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="auth-modal-title"
            onClick={(e) => e.stopPropagation()}
          >
            <h3 id="auth-modal-title">Development Session Authentication</h3>
            <p className="auth-modal-hint">
              Select a role for local development or enter an authenticated bearer token.
            </p>

            <div className="quick-roles-group">
              <label>Quick Dev Roles:</label>
              <div className="button-row">
                <button
                  type="button"
                  disabled={busy}
                  className="primary"
                  onClick={() => handleDevSignIn("controller")}
                >
                  Controller (skyra_dev)
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => handleDevSignIn("human_reviewer")}
                >
                  Human Reviewer
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => handleDevSignIn("worker")}
                >
                  Worker Agent
                </button>
              </div>
            </div>

            <div className="custom-token-group">
              <label htmlFor="custom-token-input">Paste Existing Bearer Token:</label>
              <input
                id="custom-token-input"
                type="password"
                placeholder="Enter 64-hex bearer token"
                value={rawTokenInput}
                onChange={(e) => setRawTokenInput(e.target.value)}
                disabled={busy}
              />
              <button
                type="button"
                disabled={busy || !rawTokenInput.trim()}
                onClick={handleCustomSignIn}
              >
                Sign in with Token
              </button>
            </div>

            {error && <p className="auth-error-msg" role="alert">{error}</p>}

            <div className="modal-footer">
              <button type="button" disabled={busy} onClick={() => setModalOpen(false)}>
                Cancel
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
