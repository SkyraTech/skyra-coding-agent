import { useState, useEffect } from "react";
import { api } from "./transport";

export interface DeliveryStatusViewProps {
  projectId: string;
}

interface DeliveryItem {
  id: string;
  project: string;
  task: string;
  approval: string;
  state: "prepared" | "applying" | "delivered" | "blocked_or_partial" | "failed" | "cancelled";
  delivery_sha256: string;
  workspace: string;
  created: number;
  completed?: number | null;
  files?: Array<{
    path: string;
    state: string;
    source_sha256?: string;
    written_sha256?: string;
  }>;
}

export const DELIVERY_STATE_LABELS: Record<string, string> = {
  prepared: "Prepared Delivery",
  applying: "Applying Delivery",
  delivered: "Synthetic Rehearsal Completed (Source Unchanged)",
  blocked_or_partial: "Blocked or Partial",
  failed: "Failed",
  cancelled: "Cancelled",
};

export const DELIVERY_FILE_STATE_LABELS: Record<string, string> = {
  pending: "Pending",
  backed_up: "Backed Up",
  written: "Written",
  failed: "Failed",
};

export default function DeliveryStatusView({ projectId }: DeliveryStatusViewProps) {
  const [deliveries, setDeliveries] = useState<DeliveryItem[]>([]);
  const [selectedDelivery, setSelectedDelivery] = useState<DeliveryItem | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const loadDeliveries = async () => {
    if (!projectId) return;
    setLoading(true);
    setError("");
    try {
      const list = await api.get(`/v1/deliveries?project=${encodeURIComponent(projectId)}`) as DeliveryItem[];
      setDeliveries(list || []);
      if (selectedDelivery) {
        const updated = list.find((d) => d.id === selectedDelivery.id);
        if (updated) setSelectedDelivery(updated);
        else setSelectedDelivery(null);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to load deliveries");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadDeliveries();
  }, [projectId]);

  return (
    <div className="delivery-status-surface" role="region" aria-label="Delivery & Recovery Status">
      <header className="delivery-header">
        <div className="delivery-title-group">
          <h3>Delivery & Recovery Audit Journal ({deliveries.length})</h3>
          <span className="delivery-readonly-pill" title="Read-only visibility; client initiated writes are prohibited">
            READ-ONLY JOURNAL
          </span>
        </div>
        <button type="button" onClick={() => void loadDeliveries()} disabled={loading}>
          Refresh Journal
        </button>
      </header>

      {error && <div className="workspace-error-banner" role="alert">{error}</div>}

      <div className="delivery-split-view">
        <div className="delivery-list-column">
          <ul className="delivery-items-list">
            {deliveries.map((d) => {
              const isSelected = selectedDelivery?.id === d.id;
              return (
                <li
                  key={d.id}
                  className={`delivery-item-card ${isSelected ? "selected" : ""}`}
                  onClick={() => setSelectedDelivery(d)}
                >
                  <div className="delivery-card-row">
                    <span className="delivery-id-tag">ID: {d.id.slice(0, 8)}...</span>
                    <span className={`delivery-state-badge state-${d.state}`}>{DELIVERY_STATE_LABELS[d.state] || d.state}</span>
                  </div>
                  <strong className="delivery-task-name">Task: {d.task.slice(0, 8)}...</strong>
                  <div className="delivery-card-meta">
                    <span className="delivery-hash">sha256: {d.delivery_sha256.slice(0, 10)}...</span>
                    <span className="delivery-time">{new Date(d.created * 1000).toLocaleTimeString()}</span>
                  </div>
                </li>
              );
            })}

            {deliveries.length === 0 && !loading && (
              <li className="empty-deliveries-msg">No delivery records found for project {projectId}.</li>
            )}
          </ul>
        </div>

        <div className="delivery-detail-column">
          {selectedDelivery ? (
            <div className="delivery-detail-card">
              <h4>Delivery Record Details</h4>
              <div className="detail-row">
                <strong>Delivery ID:</strong> <code>{selectedDelivery.id}</code>
              </div>
              <div className="detail-row">
                <strong>Task ID:</strong> <code>{selectedDelivery.task}</code>
              </div>
              <div className="detail-row">
                <strong>Approval ID:</strong> <code>{selectedDelivery.approval}</code>
              </div>
              <div className="detail-row">
                <strong>Target Workspace:</strong> <code>{selectedDelivery.workspace}</code>
              </div>
              <div className="detail-row">
                <strong>State:</strong>{" "}
                <span className={`delivery-state-badge state-${selectedDelivery.state}`}>
                  {DELIVERY_STATE_LABELS[selectedDelivery.state] || selectedDelivery.state}
                </span>
              </div>
              <div className="detail-row">
                <strong>Delivery SHA256:</strong> <code>{selectedDelivery.delivery_sha256}</code>
              </div>

              {selectedDelivery.files && selectedDelivery.files.length > 0 && (
                <div className="delivery-files-section">
                  <h5>Delivered / Backed Up Files ({selectedDelivery.files.length})</h5>
                  <table className="delivery-files-table">
                    <thead>
                      <tr>
                        <th>Path</th>
                        <th>State</th>
                        <th>Source Hash</th>
                      </tr>
                    </thead>
                    <tbody>
                      {selectedDelivery.files.map((f, idx) => (
                        <tr key={`${f.path}-${idx}`}>
                          <td>{f.path}</td>
                          <td>
                            <span className={`file-state-tag state-${f.state}`}>{f.state}</span>
                          </td>
                          <td>
                            <code>{f.source_sha256 ? f.source_sha256.slice(0, 8) + "…" : "n/a"}</code>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          ) : (
            <div className="delivery-empty-detail">
              <p>Select a delivery journal record to inspect its audit provenance.</p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
