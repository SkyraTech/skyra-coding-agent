import { useState, useEffect } from "react";
import { api } from "./transport";

export interface ProjectDashboardProps {
  currentProjectId: string;
  sessionRev?: number;
  onSelectProject: (projectId: string) => void;
  onNavigateTab: (tab: string) => void;
}

interface ProjectItem {
  id: string;
  name: string;
  owner: string;
  mode: string;
}

interface ProjectSummaryData {
  project_id: string;
  workspace_directory: string;
  drifted: boolean;
  total_files: number;
  languages: Array<{ language: string; files: number; loc: number; tier: string }>;
  manifests_detected: string[];
}

export default function ProjectDashboard({
  currentProjectId,
  sessionRev = 0,
  onSelectProject,
  onNavigateTab,
}: ProjectDashboardProps) {
  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const [summary, setSummary] = useState<ProjectSummaryData | null>(null);
  const [taskCount, setTaskCount] = useState<number>(0);
  const [approvalCount, setApprovalCount] = useState<number>(0);
  const [deliveryCount, setDeliveryCount] = useState<number>(0);

  const [createOpen, setCreateOpen] = useState(false);
  const [newProjectId, setNewProjectId] = useState("");
  const [newProjectName, setNewProjectName] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const loadProjects = async () => {
    setLoading(true);
    setError("");
    try {
      const list = await api.get("/v1/projects") as ProjectItem[];
      setProjects(list || []);
      if (!currentProjectId && list && list.length > 0) {
        onSelectProject(list[0].id);
      }
    } catch (e) {
      if (e instanceof Error && e.message.includes("Authentication token required")) {
        setError("Sign-in required to inspect and manage projects.");
      } else {
        setError(e instanceof Error ? e.message : "Unable to list projects");
      }
    } finally {
      setLoading(false);
    }
  };

  const loadSummaryAndCounts = async (pid: string) => {
    if (!pid) return;
    try {
      const sum = await api.get(`/v1/projects/${encodeURIComponent(pid)}/workspace/summary`) as ProjectSummaryData;
      setSummary(sum);
    } catch {
      setSummary(null);
    }

    try {
      const tasks = await api.get(`/v1/tasks?project=${encodeURIComponent(pid)}`) as unknown[];
      setTaskCount(tasks?.length || 0);
    } catch {
      setTaskCount(0);
    }

    try {
      const apprs = await api.get(`/v1/approvals?project=${encodeURIComponent(pid)}`) as unknown[];
      setApprovalCount(apprs?.length || 0);
    } catch {
      setApprovalCount(0);
    }

    try {
      const dels = await api.get(`/v1/deliveries?project=${encodeURIComponent(pid)}`) as unknown[];
      setDeliveryCount(dels?.length || 0);
    } catch {
      setDeliveryCount(0);
    }
  };

  useEffect(() => {
    void loadProjects();
  }, [sessionRev]);

  useEffect(() => {
    if (currentProjectId) {
      void loadSummaryAndCounts(currentProjectId);
    }
  }, [currentProjectId]);

  const handleCreateProject = async () => {
    if (!newProjectId.trim() || !newProjectName.trim()) return;
    setLoading(true);
    setError("");
    try {
      const created = await api.post("/v1/projects", {
        id: newProjectId.trim(),
        name: newProjectName.trim(),
        mode: "ask",
        resources: [],
      }) as ProjectItem;
      setCreateOpen(false);
      setNewProjectId("");
      setNewProjectName("");
      await loadProjects();
      onSelectProject(created.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Project creation failed");
    } finally {
      setLoading(false);
    }
  };

  const currentProject = projects.find((p) => p.id === currentProjectId);

  return (
    <div className="project-dashboard-surface" role="region" aria-label="Project Workspace Dashboard">
      {/* Top Selector Bar */}
      <div className="dashboard-top-bar">
        <div className="project-picker-group">
          <label htmlFor="project-select">Active Project:</label>
          <select
            id="project-select"
            value={currentProjectId}
            onChange={(e) => onSelectProject(e.target.value)}
          >
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name} ({p.id})
              </option>
            ))}
          </select>
          <button type="button" className="icon-refresh-btn" onClick={() => void loadProjects()}>
            ⟳
          </button>
        </div>

        <button type="button" className="primary" onClick={() => setCreateOpen(true)}>
          + New Project
        </button>
      </div>

      {createOpen && (
        <div className="create-project-card">
          <h4>Create New Project</h4>
          <div className="form-row">
            <input
              type="text"
              placeholder="Project ID (e.g. synth_proj_01)"
              value={newProjectId}
              onChange={(e) => setNewProjectId(e.target.value)}
            />
            <input
              type="text"
              placeholder="Project Display Name"
              value={newProjectName}
              onChange={(e) => setNewProjectName(e.target.value)}
            />
            <button
              type="button"
              className="primary"
              disabled={loading || !newProjectId.trim() || !newProjectName.trim()}
              onClick={handleCreateProject}
            >
              Create
            </button>
            <button type="button" onClick={() => setCreateOpen(false)}>
              Cancel
            </button>
          </div>
        </div>
      )}

      {error && <div className="workspace-error-banner" role="alert">{error}</div>}

      {/* Metrics & Overview Cards */}
      <div className="dashboard-metrics-grid">
        <div className="metric-card" onClick={() => onNavigateTab("workspace")}>
          <div className="metric-icon">📁</div>
          <div className="metric-info">
            <span className="metric-value">{summary?.total_files ?? "-"}</span>
            <span className="metric-label">Workspace Files</span>
          </div>
          <span className="metric-link">Explore Files →</span>
        </div>

        <div className="metric-card" onClick={() => onNavigateTab("approvals")}>
          <div className="metric-icon">✓</div>
          <div className="metric-info">
            <span className="metric-value">{approvalCount}</span>
            <span className="metric-label">Pending Approvals</span>
          </div>
          <span className="metric-link">Review Approvals →</span>
        </div>

        <div className="metric-card" onClick={() => onNavigateTab("tasks")}>
          <div className="metric-icon">⚙ </div>
          <div className="metric-info">
            <span className="metric-value">{taskCount}</span>
            <span className="metric-label">Coding Tasks</span>
          </div>
          <span className="metric-link">View Queue →</span>
        </div>

        <div className="metric-card" onClick={() => onNavigateTab("deliveries")}>
          <div className="metric-icon">📦</div>
          <div className="metric-info">
            <span className="metric-value">{deliveryCount}</span>
            <span className="metric-label">Delivery Journals</span>
          </div>
          <span className="metric-link">Inspect Audit →</span>
        </div>
      </div>

      {/* Detailed Project Info */}
      {currentProject && (
        <div className="project-detail-panel">
          <header className="panel-header">
            <h3>{currentProject.name}</h3>
            <span className="project-id-badge">ID: {currentProject.id}</span>
            <span className="project-mode-badge">Mode: {currentProject.mode}</span>
          </header>

          <div className="panel-sections-grid">
            <section className="info-section">
              <h4>Workspace Binding</h4>
              {summary?.workspace_directory ? (
                <div className="binding-display">
                  <p>
                    <strong>Directory:</strong> <code>{summary.workspace_directory}</code>
                  </p>
                  <p>
                    <strong>Status:</strong>{" "}
                    {summary.drifted ? (
                      <span className="drift-danger">DRIFT DETECTED (Directory moved or substituted)</span>
                    ) : (
                      <span className="drift-ok">Verified Stable</span>
                    )}
                  </p>
                </div>
              ) : (
                <div className="no-workspace-prompt">
                  <p>No synthetic workspace bound to this project yet.</p>
                  <button type="button" className="primary" onClick={() => onNavigateTab("workspace")}>
                    Bind Workspace Directory
                  </button>
                </div>
              )}
            </section>

            <section className="info-section">
              <h4>Detected Source Languages</h4>
              {summary?.languages && summary.languages.length > 0 ? (
                <ul className="lang-list">
                  {summary.languages.map((l) => (
                    <li key={l.language} className="lang-row">
                      <strong>{l.language}</strong>
                      <span>
                        {l.files} {l.files === 1 ? "file" : "files"} ({l.loc} LOC)
                      </span>
                      <span className="tier-tag">{l.tier}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="empty-subtext">No recognized source code files indexed.</p>
              )}
            </section>

            <section className="info-section">
              <h4>Dependency Manifests</h4>
              {summary?.manifests_detected && summary.manifests_detected.length > 0 ? (
                <ul className="manifest-list">
                  {summary.manifests_detected.map((m) => (
                    <li key={m} className="manifest-row">
                      📄 {m}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="empty-subtext">No manifest files (requirements.txt, package.json, etc.) detected.</p>
              )}
            </section>
          </div>
        </div>
      )}
    </div>
  );
}
