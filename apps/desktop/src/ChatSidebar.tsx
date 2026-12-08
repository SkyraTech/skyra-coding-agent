import { useEffect, useRef, useState } from "react";
import { chats, chatInfo, type Chat } from "../../../packages/client/src/catalog.ts";
import { transport } from "./transport";
import ChatEditor from "./ChatEditor";

export default function ChatSidebar({
  project,
  session,
  busy,
  refreshKey,
  resetKey,
  select,
  titleChanged,
}: {
  project: string;
  session: string;
  busy: boolean;
  refreshKey: string;
  resetKey: number;
  select: (id: string) => void;
  titleChanged: (value: string) => void;
}) {
  const [search, setSearch] = useState(""),
    [archived, setArchived] = useState(false),
    [rows, setRows] = useState<Chat[]>([]),
    [more, setMore] = useState(false),
    [error, setError] = useState(""),
    [loading, setLoading] = useState(false),
    [editing, setEditing] = useState<Chat | null>(null);
  const sequence = useRef(0);
  useEffect(() => {
    setSearch("");
    setArchived(false);
  }, [resetKey]);
  async function load() {
    const request = ++sequence.current;
    if (!project) return;
    setLoading(true);
    setError("");
    try {
      const result = chats(
        await transport.post(`/v1/projects/${project}/chat-catalog`, {
          search,
          archived,
          limit: 50,
        }),
        project,
      );
      if (sequence.current !== request) return;
      setRows(result.chats);
      setMore(result.more);
      const current = result.chats.find((row) => row.id === session);
      if (current) titleChanged(current.title);
      else if(session) {
        const selected=chatInfo(await transport.get(`/v1/projects/${project}/chats/${session}`),project,session);
        if(sequence.current===request)titleChanged(selected.title);
      }
    } catch (e) {
      if (sequence.current === request) {
        try {
          const fallback = (await transport.get(`/v1/projects/${encodeURIComponent(project)}/conversations`)) as Array<{
            id: string;
            title?: string;
            message_count?: number;
          }>;
          if (sequence.current === request && Array.isArray(fallback)) {
            const mappedRows: Chat[] = fallback.map((c) => ({
              id: c.id,
              title: c.title || `Chat ${c.id.slice(0, 8)}`,
              custom_title: Boolean(c.title),
              pinned: false,
              archived: false,
              revision: 1,
              message_count: c.message_count || 0,
            }));
            setRows(mappedRows);
            const cur = mappedRows.find((r) => r.id === session);
            if (cur) titleChanged(cur.title);
            return;
          }
        } catch {}
        setError(e instanceof Error ? e.message : "Unable to load chats.");
        setRows([]);
      }
    } finally {
      if (sequence.current === request) setLoading(false);
    }
  }
  useEffect(() => {
    setRows([]);
    const timer = setTimeout(() => void load(), search ? 180 : 0);
    return () => {
      clearTimeout(timer);
      sequence.current++;
    };
  }, [project, session, search, archived, refreshKey]);
  return (
    <>
      <div className="rail-caption">CHATS</div>
      <label className="search">
        <input
          aria-label="Search chat titles"
          placeholder="Search chat titles"
          value={search}
          maxLength={120}
          onChange={(event) => setSearch(event.target.value)}
        />
      </label>
      <label className="archive-filter">
        <input
          type="checkbox"
          checked={archived}
          onChange={(event) => setArchived(event.target.checked)}
        />
        Show archived chats
      </label>
      {error && (
        <p className="chat-error" role="alert">
          {error}
          <button onClick={() => void load()}>Retry chat list</button>
        </p>
      )}
      {loading && <small className="muted">Loading chats…</small>}
      <nav aria-label="Sessions">
        {rows.map((row) => (
          <div className="chat-row" key={row.id}>
            <button
              className={`session-item ${row.id === session ? "selected" : ""}`}
              aria-current={row.id === session ? "page" : undefined}
              disabled={busy}
              title={row.title}
              onClick={() => select(row.id)}
            >
              <span aria-hidden="true">{row.pinned ? "◆" : "◌"}</span>
              <span className="chat-title">
                {row.title}
                <small>
                  {row.message_count} messages{row.pinned ? " · pinned" : ""}
                </small>
              </span>
            </button>
            <button
              className="chat-options"
              aria-label={`Manage chat ${row.title}`}
              disabled={busy}
              onClick={() => setEditing(row)}
            >
              ⋯
            </button>
          </div>
        ))}
      </nav>
      {!loading && !error && !rows.length && (
        <p className="chat-empty">
          {search
            ? "No matching chat titles."
            : archived
              ? "No archived chats."
              : "No chats yet. Choose New chat."}
        </p>
      )}
      {more && (
        <p className="chat-empty">
          Showing 50 matches. Refine your title search to find older chats.
        </p>
      )}
      {editing && (
        <ChatEditor
          key={editing.id}
          value={editing}
          close={() => setEditing(null)}
          saved={async (result) => {
            if (result.id === session) titleChanged(result.title);
            await load();
          }}
        />
      )}
    </>
  );
}
