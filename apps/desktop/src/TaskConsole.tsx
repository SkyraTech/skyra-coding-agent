import { useState, useEffect } from "react";
import { api } from "./transport";

export interface TaskConsoleProps {
  projectId: string;
}

interface CodingTaskItem {
  id: string;
  project: string;
  action: string;
  resource: string;
  state: string;
  digest: string;
  created: number;
  attempt?: number;
  error?: string | null;
  lease_token?: string | null;
}

export const TASK_STATE_LABELS: Record<string, string> = {
  queued: "Queued",
  waiting_approval: "Waiting Approval",
  running: "Running",
  succeeded: "Succeeded",
  failed: "Failed",
  cancelled: "Cancelled",
  interrupted: "Interrupted",
  cancellation_requested: "Cancellation Requested",
  cancellation_unconfirmed: "Cancellation Unconfirmed",
};

export default function TaskConsole({ projectId }: TaskConsoleProps) {
  const [tasks, setTasks] = useState<CodingTaskItem[]>([]);
  const [selectedTask, setSelectedTask] = useState<CodingTaskItem | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const loadTasks = async () => {
    if (!projectId) return;
    setLoading(true);
    setError("");
    try {
      const list = await api.get(`/v1/tasks?project=${encodeURIComponent(projectId)}`) as CodingTaskItem[];
      setTasks(list || []);
      if (selectedTask) {
        const updated = list.find((t) => t.id === selectedTask.id);
        if (updated) setSelectedTask(updated);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to load tasks");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadTasks();
  }, [projectId]);

  return (
    <div className="task-console-surface" role="region" aria-label="Task Execution & Status Console">
      <header className="task-console-header">
        <div className="task-title-group">
          <h3>Coding Task Queue ({tasks.length})</h3>
          <span className="task-security-pill" title="Lease tokens are strictly redacted from ordinary client views">
            LEASE SECRETS ISOLATED
          </span>
        </div>
        <button type="button" onClick={() => void loadTasks()} disabled={loading}>
          Refresh Queue
        </button>
      </header>

      {error && <div className="workspace-error-banner" role="alert">{error}</div>}

      <div className="task-split-view">
        <div className="task-list-column">
          <ul className="task-items-list">
            {tasks.map((t) => {
              const isSelected = selectedTask?.id === t.id;
              return (
                <li
                  key={t.id}
                  className={`task-item-card ${isSelected ? "selected" : ""}`}
                  onClick={() => setSelectedTask(t)}
                >
                  <div className="task-card-row">
                    <span className="task-action-tag">{(t.action || "TASK").toUpperCase()}</span>
                    <span className={`task-state-badge state-${t.state}`}>{TASK_STATE_LABELS[t.state] || t.state}</span>
                  </div>
                  <strong className="task-res-name">{t.resource}</strong>
                  <div className="task-card-meta">
                    <span className="task-id">id: {t.id.slice(0, 8)}...</span>
                    <span className="task-digest">digest: {t.digest.slice(0, 8)}...</span>
                  </div>
                </li>
              );
            })}

            {tasks.length === 0 && !loading && (
              <li className="empty-tasks-msg">No tasks queued for project {projectId}.</li>
            )}
          </ul>
        </div>

        <div className="task-detail-column">
          {selectedTask ? (
            <div className="task-detail-card">
              <h4>Task Details</h4>
              <div className="detail-row">
                <strong>Task ID:</strong> <code>{selectedTask.id}</code>
              </div>
              <div className="detail-row">
                <strong>Project:</strong> <code>{selectedTask.project}</code>
              </div>
              <div className="detail-row">
                <strong>Action:</strong> <code>{selectedTask.action}</code>
              </div>
              <div className="detail-row">
                <strong>Target Resource:</strong> <code>{selectedTask.resource}</code>
              </div>
              <div className="detail-row">
                <strong>Status:</strong>{" "}
                <span className={`task-state-badge state-${selectedTask.state}`}>
                  {TASK_STATE_LABELS[selectedTask.state] || selectedTask.state}
                </span>
              </div>
              <div className="detail-row">
                <strong>Digest:</strong> <code>{selectedTask.digest}</code>
              </div>
              <div className="detail-row">
                <strong>Attempt:</strong> {selectedTask.attempt || 0}
              </div>
              <div className="detail-row">
                <strong>Worker Lease Token:</strong>{" "}
                <span className="lease-redacted-label">
                  {selectedTask.lease_token ? "[ERROR: LEASE LEAK]" : "[SECURED - REDACTED FROM CLIENT]"}
                </span>
              </div>
              {selectedTask.error && (
                <div className="detail-row error-row">
                  <strong>Error:</strong> <span className="task-err-text">{selectedTask.error}</span>
                </div>
              )}
            </div>
          ) : (
            <div className="task-empty-detail">
              <p>Select a task from the list to view its execution details.</p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
