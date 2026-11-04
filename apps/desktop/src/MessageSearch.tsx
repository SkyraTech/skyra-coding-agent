import { useEffect, useRef, useState } from "react";
import {
  messageSearch,
  type MessageMatch,
} from "../../../packages/client/src/catalog.ts";
import { transport } from "./transport";
import Modal from "./Modal";

export default function MessageSearch({
  project,
  name,
  busy,
  choose,
}: {
  project: string;
  name: string;
  busy: boolean;
  choose: (result: MessageMatch) => void;
}) {
  const [open, setOpen] = useState(false),
    [query, setQuery] = useState(""),
    [archived, setArchived] = useState(false),
    [tools, setTools] = useState(false);
  const [rows, setRows] = useState<MessageMatch[]>([]),
    [more, setMore] = useState(false),
    [searched, setSearched] = useState(false),
    [loading, setLoading] = useState(false),
    [error, setError] = useState("");
  const page = useRef({ before: 0, snapshot: 0 }),
    sequence = useRef(0);
  useEffect(() => {
    sequence.current++;
    setRows([]);
    setMore(false);
    setSearched(false);
    setLoading(false);
    setError("");
    page.current = { before: 0, snapshot: 0 };
  }, [query, archived, tools, project]);
  useEffect(
    () => () => {
      sequence.current++;
    },
    [],
  );
  function close() {
    sequence.current++;
    setLoading(false);
    setOpen(false);
  }
  async function search(append = false) {
    if (!query.trim() || loading || !project) return;
    const ticket = ++sequence.current,
      needle = query.trim();
    const cursor = append ? page.current : { before: 0, snapshot: 0 };
    setLoading(true);
    setError("");
    try {
      const result = messageSearch(
        await transport.post(`/v1/projects/${project}/message-search`, {
          query: needle,
          include_archived: archived,
          include_tools: tools,
          before: cursor.before,
          snapshot: cursor.snapshot,
          limit: 20,
        }),
        project,
        needle,
      );
      if (sequence.current !== ticket) return;
      if (
        append &&
        (result.snapshot !== cursor.snapshot ||
          result.results.some((row) => row.message_id >= cursor.before))
      )
        throw new Error("Search page changed; search again.");
      setRows((old) => (append ? [...old, ...result.results] : result.results));
      page.current = { before: result.before, snapshot: result.snapshot };
      setMore(result.more);
      setSearched(true);
    } catch (e) {
      if (sequence.current === ticket)
        setError(e instanceof Error ? e.message : "Unable to search messages.");
    } finally {
      if (sequence.current === ticket) setLoading(false);
    }
  }
  return (
    <>
      <button
        className="message-search-launcher"
        disabled={!project || busy}
        onClick={() => setOpen(true)}
      >
        ⌕ Search messages
      </button>
      {open && (
        <Modal titleId="message-search-title" close={close}>
          <header>
            <h2 id="message-search-title">Search messages</h2>
            <button aria-label="Close message search" onClick={close}>
              ✕
            </button>
          </header>
          <p className="muted">
            {name} · Conversation text in this project. No model calls.
          </p>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              void search();
            }}
          >
            <label className="search">
              <input
                data-initial-focus
                aria-label="Search message content"
                placeholder="Find words in conversations"
                value={query}
                maxLength={120}
                onChange={(event) => setQuery(event.target.value)}
              />
            </label>
            <div className="message-search-filters">
              <label>
                <input
                  type="checkbox"
                  checked={archived}
                  onChange={(event) => setArchived(event.target.checked)}
                />
                Include archived chats
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={tools}
                  onChange={(event) => setTools(event.target.checked)}
                />
                Include tool records
              </label>
            </div>
            <button
              className="primary"
              type="submit"
              disabled={!query.trim() || loading}
            >
              Search
            </button>
          </form>
          {error && <p role="alert">{error}</p>}
          {loading && <p className="muted">Searching saved messages…</p>}
          <div
            className="message-search-results"
            aria-label="Message search results"
          >
            {rows.map((row) => (
              <button
                className="message-result"
                key={row.message_id}
                disabled={busy || loading}
                onClick={() => {
                  close();
                  choose(row);
                }}
              >
                <strong>
                  {row.title}
                  {row.archived ? " · Archived" : ""}
                </strong>
                <small>
                  {row.role === "user"
                    ? "You"
                    : row.role === "assistant"
                      ? "Skyra Code"
                      : "Tool record"}
                </small>
                <span>{row.snippet}</span>
              </button>
            ))}
          </div>
          {searched && !loading && !error && !rows.length && (
            <p>No matching messages.</p>
          )}
          {more && rows.length < 200 && (
            <button disabled={loading} onClick={() => void search(true)}>
              Load more matches
            </button>
          )}
          {more && rows.length >= 200 && (
            <p className="muted">Refine your search to see more matches.</p>
          )}
        </Modal>
      )}
    </>
  );
}
