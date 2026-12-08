import { useState, useEffect } from "react";
import { api, getAuthPrincipal, ServiceError } from "./transport";

export interface ApprovalConsoleProps {
  projectId: string;
}

interface ApprovalItem {
  id: string;
  project: string;
  task: string;
  action: string;
  resource: string;
  digest: string;
  state: "pending" | "approved" | "rejected" | "consumed" | "expired";
  decidable?: boolean;
  decided_by?: string | null;
  created: number;
}

export default function ApprovalConsole({ projectId }: ApprovalConsoleProps) {
  const [approvals, setApprovals] = useState<ApprovalItem[]>([]);
  const [selectedApproval, setSelectedApproval] = useState<ApprovalItem | null>(null);
  const [detailData, setDetailData] = useState<Record<string, unknown> | null>(null);
  const [reviewed, setReviewed] = useState(false);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const principal = getAuthPrincipal();
  const isAuthorized = principal && (principal.role === "human_reviewer" || principal.role === "controller");

  const loadApprovals = async () => {
    if (!projectId) return;
    setLoading(true);
    setError("");
    try {
      const list = await api.get(`/v1/approvals?project=${encodeURIComponent(projectId)}`) as ApprovalItem[];
      setApprovals(list || []);
      if (selectedApproval) {
        const updated = list.find((a) => a.id === selectedApproval.id);
        if (updated) setSelectedApproval(updated);
        else setSelectedApproval(null);
      }
    } catch (e) {
      if (e instanceof ServiceError && e.code === "forbidden") {
        setError("Human reviewer credentials required to inspect pending approvals.");
      } else {
        setError(e instanceof Error ? e.message : "Unable to load approvals");
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadApprovals();
    setSelectedApproval(null);
    setDetailData(null);
    setReviewed(false);
  }, [projectId]);

  const inspectApproval = async (approval: ApprovalItem) => {
    setSelectedApproval(approval);
    setDetailData(null);
    setReviewed(false);
    setError("");
    try {
      const detail = await api.get(`/v1/approvals/${approval.id}`) as Record<string, unknown>;
      setDetailData(detail);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to inspect approval details");
    }
  };

  const handleDecision = async (decision: "approved" | "rejected") => {
    if (!selectedApproval) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api.post(`/v1/approvals/${selectedApproval.id}/decision`, {
        decision,
      });
      setNotice(`Approval ${selectedApproval.id.slice(0, 8)} ${decision}.`);
      await loadApprovals();
      setSelectedApproval(null);
      setDetailData(null);
      setReviewed(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to record approval decision");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="approval-console-surface" role="region" aria-label="Human Reviewer Approval Console">
      <header className="approval-header">
        <div className="approval-title-group">
          <h3>Human Approval Console ({approvals.length} pending)</h3>
          <span className="approval-boundary-pill" title="Human consent required before code execution or write actions">
            MANDATORY P0 HUMAN BOUNDARY
          </span>
        </div>
        <button type="button" onClick={() => void loadApprovals()} disabled={loading}>
          Refresh Approvals
        </button>
      </header>

      {!isAuthorized && (
        <div className="workspace-warning-banner" role="alert">
          Warning: Current session ({principal?.role || "unauthenticated"}) does not have human reviewer authority.
          Sign in as Human Reviewer to submit decisions.
        </div>
      )}

      {error && <div className="workspace-error-banner" role="alert">{error}</div>}
      {notice && <div className="workspace-notice-banner" role="status">{notice}</div>}

      <div className="approval-split-view">
        <div className="approval-list-column">
          <ul className="approval-items-list">
            {approvals.map((appr) => {
              const isSelected = selectedApproval?.id === appr.id;
              return (
                <li
                  key={appr.id}
                  className={`approval-item-card ${isSelected ? "selected" : ""}`}
                  onClick={() => void inspectApproval(appr)}
                >
                  <div className="approval-card-row">
                    <span className="approval-action-tag">{(appr.action || "WRITE").toUpperCase()}</span>
                    <span className={`approval-state-badge state-${appr.state}`}>{appr.state}</span>
                  </div>
                  <strong className="approval-res-name">{appr.resource || appr.task || "Resource"}</strong>
                  <div className="approval-card-meta">
                    <span className="approval-id">id: {appr.id.slice(0, 8)}…</span>
                    <span className="approval-task">task: {appr.task.slice(0, 8)}…</span>
                  </div>
                </li>
              );
            })}

            {approvals.length === 0 && !loading && (
              <li className="empty-approvals-msg">No pending approvals for project {projectId}.</li>
            )}
          </ul>
        </div>

        <div className="approval-detail-column">
          {selectedApproval ? (
            <div className="approval-detail-card">
              <h4>Review Exact Action</h4>
              <div className="detail-row">
                <strong>Approval ID:</strong> <code>{selectedApproval.id}</code>
              </div>
              <div className="detail-row">
                <strong>Target Task:</strong> <code>{selectedApproval.task}</code>
              </div>
              <div className="detail-row">
                <strong>Action Type:</strong> <code>{selectedApproval.action}</code>
              </div>
              <div className="detail-row">
                <strong>Resource:</strong> <code>{selectedApproval.resource}</code>
              </div>
              <div className="detail-row">
                <strong>Digest:</strong> <code>{selectedApproval.digest}</code>
              </div>

              {detailData && (
                <div className="approval-json-preview">
                  <label>Full Verified Approval Record:</label>
                  <pre>{JSON.stringify(detailData, null, 2)}</pre>
                </div>
              )}

              <div className="decision-action-box">
                <label className="review-check-label">
                  <input
                    type="checkbox"
                    checked={reviewed}
                    disabled={busy || !isAuthorized}
                    onChange={(e) => setReviewed(e.target.checked)}
                  />
                  I have independently verified this exact task and resource target
                </label>

                <div className="decision-buttons-row">
                  <button
                    type="button"
                    className="primary approve-btn"
                    disabled={busy || !isAuthorized || !reviewed}
                    onClick={() => void handleDecision("approved")}
                  >
                    Approve Exact Action
                  </button>
                  <button
                    type="button"
                    className="deny-btn"
                    disabled={busy || !isAuthorized}
                    onClick={() => void handleDecision("rejected")}
                  >
                    Deny Action
                  </button>
                </div>
              </div>
            </div>
          ) : (
            <div className="approval-empty-detail">
              <p>Select a pending approval request from the list to inspect and decide.</p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
