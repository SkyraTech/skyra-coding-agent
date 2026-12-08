import { useState, useEffect } from "react";
import { api } from "./transport";

export interface ProposalViewerProps {
  conversationId?: string;
  projectId?: string;
}

interface ProposalItem {
  id: string;
  project: string;
  conversation: string;
  turn_id: string;
  path: string;
  source_sha256: string;
  proposed_sha256: string;
  before: string;
  after: string;
  line_ending: "LF" | "CRLF";
  start_line: number;
  state: "proposed" | "withdrawn" | "superseded";
  created: number;
}

export default function ProposalViewer({ conversationId, projectId }: ProposalViewerProps) {
  const [proposals, setProposals] = useState<ProposalItem[]>([]);
  const [selectedProposal, setSelectedProposal] = useState<ProposalItem | null>(null);
  const [diffMode, setDiffMode] = useState<"split" | "unified">("split");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const loadProposals = async () => {
    let cid = conversationId;
    if (!cid && projectId) {
      try {
        const chats = await api.get(`/v1/projects/${encodeURIComponent(projectId)}/conversations`) as Array<{ id: string }>;
        if (chats && chats.length > 0) cid = chats[0].id;
      } catch {}
    }
    if (!cid) return;
    setLoading(true);
    setError("");
    try {
      const list = await api.get(`/v1/conversations/${encodeURIComponent(cid)}/proposals`) as ProposalItem[];
      setProposals(list || []);
      if (selectedProposal) {
        const updated = list.find((p) => p.id === selectedProposal.id);
        if (updated) setSelectedProposal(updated);
        else setSelectedProposal(list[0] || null);
      } else if (list && list.length > 0) {
        setSelectedProposal(list[0]);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to load proposals");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadProposals();
  }, [conversationId]);

  const renderNumberedLines = (text: string, startLine: number, prefix: string = "") => {
    const lines = text.split("\n");
    return lines.map((line, idx) => {
      const lineNum = startLine + idx;
      return (
        <div key={idx} className="diff-code-row">
          <span className="diff-row-num">{lineNum}</span>
          {prefix && <span className="diff-row-prefix">{prefix}</span>}
          <span className="diff-row-text">{line || " "}</span>
        </div>
      );
    });
  };

  return (
    <div className="proposal-viewer-surface" role="region" aria-label="Code Proposal Diffs & Technical Review">
      <header className="proposal-header">
        <div className="proposal-title-group">
          <h3>Code Proposals ({proposals.length})</h3>
          <span className="proposal-safe-badge">[READ-ONLY REVIEW]</span>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
          <div className="diff-mode-toggle" role="group" aria-label="Diff view mode">
            <button
              type="button"
              className={`diff-mode-btn ${diffMode === "split" ? "active" : ""}`}
              onClick={() => setDiffMode("split")}
              title="Side-by-side comparison"
            >
              ⊞ Side-by-Side
            </button>
            <button
              type="button"
              className={`diff-mode-btn ${diffMode === "unified" ? "active" : ""}`}
              onClick={() => setDiffMode("unified")}
              title="Unified inline diff (optimal for compact/narrow views)"
            >
              ⊟ Unified
            </button>
          </div>
          <button type="button" onClick={() => void loadProposals()} disabled={loading}>
            Refresh Proposals
          </button>
        </div>
      </header>

      {error && <div className="workspace-error-banner" role="alert">{error}</div>}

      <div className="proposal-split-view">
        <div className="proposal-list-column">
          <ul className="proposal-items-list">
            {proposals.map((p) => {
              const isSelected = selectedProposal?.id === p.id;
              return (
                <li
                  key={p.id}
                  className={`proposal-item-card ${isSelected ? "selected" : ""}`}
                  onClick={() => setSelectedProposal(p)}
                >
                  <div className="proposal-card-row">
                    <span className="proposal-path-tag">{p.path}</span>
                    <span className={`proposal-state-badge state-${p.state}`}>{p.state}</span>
                  </div>
                  <div className="proposal-card-meta">
                    <span>id: {p.id.slice(0, 8)}…</span>
                    <span>line: {p.start_line}</span>
                  </div>
                </li>
              );
            })}

            {proposals.length === 0 && !loading && (
              <li className="empty-proposals-msg">No proposals generated for this conversation.</li>
            )}
          </ul>
        </div>

        <div className="proposal-detail-column">
          {selectedProposal ? (
            <div className="proposal-detail-card">
              <header className="diff-card-header">
                <div className="diff-meta-left">
                  <strong>Target: {selectedProposal.path}</strong>
                  <span className="diff-line-tag">Starts line {selectedProposal.start_line}</span>
                  <span className="diff-ending-tag">{selectedProposal.line_ending}</span>
                </div>
                <div className="diff-meta-right">
                  <span title={`Baseline: ${selectedProposal.source_sha256}`}>
                    baseline: {selectedProposal.source_sha256.slice(0, 8)}…
                  </span>
                  <span title={`Proposed: ${selectedProposal.proposed_sha256}`}>
                    proposed: {selectedProposal.proposed_sha256.slice(0, 8)}…
                  </span>
                </div>
              </header>

              {diffMode === "split" ? (
                <div className="diff-panels-grid">
                  <div className="diff-pane before-pane">
                    <h5>Baseline Content</h5>
                    <div className="diff-code-container">
                      {renderNumberedLines(selectedProposal.before, selectedProposal.start_line)}
                    </div>
                  </div>
                  <div className="diff-pane after-pane">
                    <h5>Proposed Result</h5>
                    <div className="diff-code-container">
                      {renderNumberedLines(selectedProposal.after, selectedProposal.start_line)}
                    </div>
                  </div>
                </div>
              ) : (
                <div className="diff-unified-view">
                  <div className="diff-unified-header">
                    <h5>Unified Comparison (Changes Highlighted)</h5>
                  </div>
                  <div className="diff-unified-content">
                    <div className="diff-unified-block before-block">
                      <span className="diff-block-tag">− Baseline (Lines {selectedProposal.start_line}…)</span>
                      {renderNumberedLines(selectedProposal.before, selectedProposal.start_line, "−")}
                    </div>
                    <div className="diff-unified-block after-block">
                      <span className="diff-block-tag">+ Proposed Result</span>
                      {renderNumberedLines(selectedProposal.after, selectedProposal.start_line, "+")}
                    </div>
                  </div>
                </div>
              )}
            </div>
          ) : (
            <div className="proposal-empty-detail">
              <p>Select a proposal to review its before/after code diff.</p>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
