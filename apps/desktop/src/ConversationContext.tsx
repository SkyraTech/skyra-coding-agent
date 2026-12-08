import { useState, useEffect } from "react";
import { api, ServiceError } from "./transport";

export interface ConversationContextProps {
  projectId: string;
  activeConversationId?: string;
  onSelectConversation?: (conversationId: string) => void;
  externalLinkPath?: string | null;
  onClearLinkPath?: () => void;
}

interface ConversationItem {
  id: string;
  project: string;
}

interface AttachmentItem {
  attachment_id: string;
  original_name: string;
  size_bytes: number;
  sha256: string;
  state: string;
  freshness?: "fresh" | "stale" | "missing" | "unknown";
  freshnessDetail?: string;
}

interface ProjectContextSummary {
  project_id: string;
  workspace_directory: string;
  drifted: boolean;
  total_files: number;
  languages: string[];
  manifests: string[];
  attachments: Array<{
    id: string;
    path: string;
    sha256: string;
    status: string;
  }>;
}

export default function ConversationContext({
  projectId,
  activeConversationId,
  onSelectConversation,
  externalLinkPath,
  onClearLinkPath,
}: ConversationContextProps) {
  const [conversations, setConversations] = useState<ConversationItem[]>([]);
  const [selectedChat, setSelectedChat] = useState<string>(activeConversationId || "");
  const [attachments, setAttachments] = useState<AttachmentItem[]>([]);
  const [contextSummary, setContextSummary] = useState<ProjectContextSummary | null>(null);

  const [newChatIdInput, setNewChatIdInput] = useState("");
  const [linkPathInput, setLinkPathInput] = useState(externalLinkPath || "");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    if (externalLinkPath) {
      setLinkPathInput(externalLinkPath);
    }
  }, [externalLinkPath]);

  // Load conversations for project
  const loadConversations = async () => {
    if (!projectId) return;
    setLoading(true);
    setError("");
    try {
      const list = await api.get(`/v1/projects/${projectId}/conversations`) as ConversationItem[];
      setConversations(list || []);
      if (!selectedChat && list && list.length > 0) {
        const first = list[0].id;
        setSelectedChat(first);
        onSelectConversation?.(first);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to load conversations");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadConversations();
  }, [projectId]);

  // Load attachments and context summary when selectedChat changes
  const loadChatDetails = async (chatId: string) => {
    if (!chatId) return;
    setLoading(true);
    setError("");
    try {
      // Load context preview
      const ctx = await api.get(`/v1/conversations/${chatId}/project-context`) as {
        project_context: ProjectContextSummary;
      };
      setContextSummary(ctx.project_context);

      // Map attachments from context
      if (ctx.project_context && ctx.project_context.attachments) {
        const atts: AttachmentItem[] = ctx.project_context.attachments.map((a) => ({
          attachment_id: a.id,
          original_name: a.path,
          size_bytes: 0,
          sha256: a.sha256,
          state: "ready",
          freshness: (a.status as "fresh" | "stale" | "missing") || "unknown",
        }));
        setAttachments(atts);
      }
    } catch (e) {
      if (e instanceof ServiceError && e.code === "invalid_input") {
        setContextSummary(null);
        setAttachments([]);
      } else {
        setError(e instanceof Error ? e.message : "Unable to load conversation details");
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (selectedChat) {
      void loadChatDetails(selectedChat);
    } else {
      setContextSummary(null);
      setAttachments([]);
    }
  }, [selectedChat]);

  // Create new conversation
  const handleCreateConversation = async () => {
    if (!newChatIdInput.trim()) return;
    setLoading(true);
    setError("");
    try {
      const created = await api.post(`/v1/projects/${projectId}/conversations`, {
        id: newChatIdInput.trim(),
      }) as { id: string; project: string };
      setNotice(`Conversation ${created.id} created.`);
      setNewChatIdInput("");
      await loadConversations();
      setSelectedChat(created.id);
      onSelectConversation?.(created.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to create conversation");
    } finally {
      setLoading(false);
    }
  };

  // Link workspace file attachment
  const handleLinkAttachment = async () => {
    if (!selectedChat || !linkPathInput.trim()) return;
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const res = await api.post(`/v1/conversations/${selectedChat}/workspace-attachments`, {
        path: linkPathInput.trim(),
      }) as { attachment_id: string; original_name: string; sha256: string };
      setNotice(`Linked workspace attachment: ${res.original_name}`);
      setLinkPathInput("");
      onClearLinkPath?.();
      await loadChatDetails(selectedChat);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to link workspace attachment");
    } finally {
      setLoading(false);
    }
  };

  // Check freshness on demand
  const handleCheckFreshness = async (attachmentId: string) => {
    if (!selectedChat) return;
    setLoading(true);
    try {
      const res = await api.get(
        `/v1/conversations/${selectedChat}/workspace-attachments/${attachmentId}/freshness`
      ) as { status: "fresh" | "stale" | "missing"; disk_sha256?: string; attachment_sha256: string };

      setAttachments((prev) =>
        prev.map((a) =>
          a.attachment_id === attachmentId
            ? { ...a, freshness: res.status, freshnessDetail: res.status === "stale" ? "Modified on disk" : (res.status === "missing" ? "File deleted from workspace" : "Matches disk exactly") }
            : a
        )
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to check freshness");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="conversation-context-surface" role="region" aria-label="Conversation Context & Attachments">
      <header className="conv-header">
        <div className="conv-selector-cluster">
          <label htmlFor="chat-select">Active Conversation:</label>
          <select
            id="chat-select"
            value={selectedChat}
            onChange={(e) => {
              setSelectedChat(e.target.value);
              onSelectConversation?.(e.target.value);
            }}
          >
            {conversations.map((c) => (
              <option key={c.id} value={c.id}>
                {c.id}
              </option>
            ))}
          </select>
        </div>

        <div className="conv-create-cluster">
          <input
            type="text"
            placeholder="New 32-hex conversation id"
            value={newChatIdInput}
            onChange={(e) => setNewChatIdInput(e.target.value)}
          />
          <button
            type="button"
            className="primary"
            disabled={loading || !newChatIdInput.trim()}
            onClick={handleCreateConversation}
          >
            Create Chat
          </button>
        </div>
      </header>

      {error && <div className="workspace-error-banner" role="alert">{error}</div>}
      {notice && <div className="workspace-notice-banner" role="status">{notice}</div>}

      <div className="conv-main-split">
        {/* Left: Attachments Management */}
        <section className="attachments-panel">
          <div className="attachments-panel-header">
            <h4>Linked Workspace Attachments ({attachments.length})</h4>
          </div>

          <div className="link-attachment-form">
            <input
              type="text"
              placeholder="Workspace relative path (e.g. src/app.py)"
              value={linkPathInput}
              onChange={(e) => setLinkPathInput(e.target.value)}
            />
            <button
              type="button"
              className="primary"
              disabled={loading || !selectedChat || !linkPathInput.trim()}
              onClick={handleLinkAttachment}
            >
              Link File
            </button>
          </div>

          <ul className="attachments-list">
            {attachments.map((att) => (
              <li key={att.attachment_id} className="attachment-card">
                <div className="att-info-row">
                  <strong className="att-path">{att.original_name}</strong>
                  <span
                    className={`freshness-badge ${att.freshness || "unknown"}`}
                    title={att.freshnessDetail || `Status: ${att.freshness}`}
                  >
                    {att.freshness ? att.freshness.toUpperCase() : "UNKNOWN"}
                  </span>
                </div>

                <div className="att-meta-row">
                  <span className="att-id">id: {att.attachment_id.slice(0, 8)}…</span>
                  <span className="att-hash" title={`SHA256: ${att.sha256}`}>
                    sha256: {att.sha256.slice(0, 10)}…
                  </span>
                  <button
                    type="button"
                    className="check-freshness-btn"
                    disabled={loading}
                    onClick={() => void handleCheckFreshness(att.attachment_id)}
                  >
                    Check Freshness
                  </button>
                </div>
              </li>
            ))}

            {attachments.length === 0 && (
              <li className="empty-attachments-msg">No files attached to this conversation.</li>
            )}
          </ul>
        </section>

        {/* Right: Model Context Preview */}
        <section className="context-preview-panel">
          <div className="context-panel-header">
            <h4>Structured Project Context Preview</h4>
            <span className="context-safety-note" title="Context is structured metadata; repository contents are treated as untrusted data">
              [UNTRUSTED DATA CONFINEMENT]
            </span>
          </div>

          {contextSummary ? (
            <div className="context-summary-card">
              <div className="context-row">
                <strong>Project:</strong> <code>{contextSummary.project_id}</code>
              </div>
              <div className="context-row">
                <strong>Workspace:</strong> <code>{contextSummary.workspace_directory}</code>
              </div>
              <div className="context-row">
                <strong>Stability:</strong>{" "}
                {contextSummary.drifted ? (
                  <span className="drift-danger">DRIFT DETECTED</span>
                ) : (
                  <span className="drift-ok">Verified Stable</span>
                )}
              </div>
              <div className="context-row">
                <strong>Total Files:</strong> {contextSummary.total_files}
              </div>
              <div className="context-row">
                <strong>Languages:</strong> {contextSummary.languages.join(", ") || "None detected"}
              </div>
              <div className="context-row">
                <strong>Manifests:</strong> {contextSummary.manifests.join(", ") || "None detected"}
              </div>
              <div className="context-row">
                <strong>Attached Files Count:</strong> {contextSummary.attachments.length}
              </div>

              <div className="context-json-preview">
                <label>Structured Turn Context Output:</label>
                <pre>{JSON.stringify({ project_context: contextSummary }, null, 2)}</pre>
              </div>
            </div>
          ) : (
            <p className="no-context-msg">No active project context available for this conversation.</p>
          )}
        </section>
      </div>
    </div>
  );
}
