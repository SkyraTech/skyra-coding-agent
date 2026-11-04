import { useState } from "react";
import {
  chat,
  object,
  text,
  unicodeText,
  type Chat,
} from "../../../packages/client/src/catalog.ts";
import { transport, ServiceError } from "./transport";
import Modal from "./Modal";

type Intent = {
  conversation: string;
  request_id: string;
  expected_revision: number;
  title: string | null;
  pinned: boolean;
  archived: boolean;
};
function restore(id: string): Intent | null {
  const raw = localStorage.getItem(`skyra-code.chat-edit.v1:${id}`);
  if (!raw) return null;
  const value = object(JSON.parse(raw));
  if (
    value.conversation !== id ||
    typeof value.expected_revision !== "number" ||
    !Number.isSafeInteger(value.expected_revision) ||
    value.expected_revision < 0 ||
    typeof value.pinned !== "boolean" ||
    typeof value.archived !== "boolean"
  )
    throw new Error("Saved chat edit is invalid; inspect local recovery data.");
  return {
    conversation: id,
    request_id: text(value.request_id, 128),
    expected_revision: value.expected_revision,
    title: value.title === null ? null : unicodeText(value.title, 120),
    pinned: value.pinned,
    archived: value.archived,
  };
}
export default function ChatEditor({
  value,
  close,
  saved,
}: {
  value: Chat;
  close: () => void;
  saved: (result: Chat) => Promise<void>;
}) {
  const [initial] = useState(() => {
    try {
      return { intent: restore(value.id), error: "" };
    } catch {
      return {
        intent: null,
        error: "Saved chat edit is invalid; existing data was preserved.",
      };
    }
  });
  const [intent, setIntent] = useState<Intent | null>(initial.intent),
    [error, setError] = useState(initial.error),
    [busy, setBusy] = useState(false),
    [conflict, setConflict] = useState(false);
  const [name, setName] = useState(initial.intent?.title ?? value.title),
    [automatic, setAutomatic] = useState(
      initial.intent ? initial.intent.title === null : !value.custom_title,
    );
  const [pinned, setPinned] = useState(initial.intent?.pinned ?? value.pinned),
    [archived, setArchived] = useState(
      initial.intent?.archived ?? value.archived,
    );
  async function save() {
    if (busy || initial.error) return;
    setBusy(true);
    setError("");
    setConflict(false);
    try {
      const request = intent ?? {
        conversation: value.id,
        request_id: crypto.randomUUID(),
        expected_revision: value.revision,
        title: automatic ? null : name.trim().replace(/\s+/g, " "),
        pinned,
        archived,
      };
      localStorage.setItem(
        `skyra-code.chat-edit.v1:${value.id}`,
        JSON.stringify(request),
      );
      setIntent(request);
      const { conversation, ...body } = request;
      const result = chat(
        await transport.post(
          `/v1/conversations/${conversation}/chat-metadata`,
          body,
        ),
      );
      if (
        result.id !== value.id ||
        result.revision !== request.expected_revision + 1
      )
        throw new Error("Chat receipt mismatch; reconcile the saved request.");
      localStorage.removeItem(`skyra-code.chat-edit.v1:${value.id}`);
      await saved(result);
      close();
    } catch (e) {
      setConflict(
        e instanceof ServiceError &&
          !e.uncertain &&
          ["conflict", "invalid_input"].includes(e.code),
      );
      setError(e instanceof Error ? e.message : "Unable to save chat.");
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal titleId="chat-editor-title" close={close}>
      <header>
        <h2 id="chat-editor-title">Chat settings</h2>
        <button autoFocus aria-label="Close chat settings" onClick={close}>
          ✕
        </button>
      </header>
      <p className="muted">
        Archiving hides a chat from the active list. History is retained and
        running tasks continue.
      </p>
      {error && <p role="alert">{error}</p>}
      {intent && (
        <div className="pending-note">
          A saved edit is awaiting reconciliation. Retry uses the same request.
          <details>
            <summary>Review saved edit</summary>
            <pre>{JSON.stringify(intent, null, 2)}</pre>
          </details>
        </div>
      )}
      <label className="chat-field">
        Chat title
        <input
          aria-label="Chat title"
          maxLength={120}
          value={name}
          disabled={busy || !!intent || !!initial.error}
          onChange={(event) => {
            setName(event.target.value);
            setAutomatic(false);
          }}
        />
      </label>
      <button
        disabled={busy || !!intent || !!initial.error}
        onClick={() => setAutomatic(true)}
      >
        Use automatic title
      </button>
      {automatic && (
        <p className="muted">The first instruction supplies the title.</p>
      )}
      <label className="chat-check">
        <input
          type="checkbox"
          checked={pinned}
          disabled={busy || !!intent || !!initial.error}
          onChange={(event) => setPinned(event.target.checked)}
        />
        Pin chat
      </label>
      <label className="chat-check">
        <input
          type="checkbox"
          checked={archived}
          disabled={busy || !!intent || !!initial.error}
          onChange={(event) => setArchived(event.target.checked)}
        />
        Archived chat
      </label>
      <button
        className="primary"
        disabled={busy || !!initial.error || (!automatic && !name.trim())}
        onClick={() => void save()}
      >
        {busy
          ? "Saving…"
          : intent
            ? "Retry saved chat edit"
            : "Save chat changes"}
      </button>
      {conflict && (
        <button
          disabled={busy}
          onClick={() => {
            localStorage.removeItem(`skyra-code.chat-edit.v1:${value.id}`);
            void saved(value)
              .then(close)
              .catch(() => setError("Unable to refresh chat."));
          }}
        >
          Discard rejected edit and refresh
        </button>
      )}
    </Modal>
  );
}
