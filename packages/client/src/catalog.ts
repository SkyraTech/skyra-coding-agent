import { identifier } from "./index.ts";
import { SELECTED_CONTEXT_FILES } from "./limits.ts";
export type Project = { id: string; name: string };
export type Session = { id: string; message_count: number };
export type Message = {
  id: number;
  role: "user" | "assistant" | "tool";
  content: string;
};
export type Connection = {
  id: string;
  state: string;
  credential_matches: boolean;
  expires: number;
  remaining_calls: number;
  total_calls: number;
  template: {
    resource: string;
    provider: string;
    profile: string;
    mode: string;
    auto_accept: boolean;
    max_calls: number;
    files: string[];
    skills: string[];
  };
};
export type Job = {
  id: string;
  goal: string;
  state: string;
  phase: string;
  calls: number;
  steps: number;
};
export function object(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value))
    throw new TypeError("Invalid service object");
  return value as Record<string, unknown>;
}
export function text(value: unknown, max = 256): string {
  if (typeof value !== "string" || !value.trim() || value.length > max)
    throw new TypeError("Invalid service text");
  return value;
}
function identity(value: unknown) {
  return identifier(text(value, 64));
}
function count(value: unknown) {
  if (typeof value !== "number" || !Number.isSafeInteger(value) || value < 0)
    throw new TypeError("Invalid service counter");
  return value;
}
function list(value: unknown, max = 200): unknown[] {
  if (!Array.isArray(value) || value.length > max)
    throw new TypeError("Invalid service list");
  return value;
}
export function projects(value: unknown): Project[] {
  const rawList = Array.isArray(value) ? value : object(value).projects;
  return list(rawList, 10000).map((v) => {
    const p = object(v);
    return { id: identity(p.id), name: text(p.name) };
  });
}
export function dashboard(value: unknown) {
  const data = object(value),
    p = object(data.project);
  const mode = text(p.mode);
  if (!["read_only", "ask", "full"].includes(mode))
    throw new TypeError("Unknown permission mode");
  return {
    project: { id: identity(p.id), name: text(p.name), mode },
    models:
      data.runtime === undefined
        ? []
        : list(object(data.runtime).providers ?? [], 500).map((value) => {
            const provider = object(value);
            return {
              binding: text(provider.name),
              model: text(provider.model),
            };
          }),
    sessions: list(data.conversations, 100).map((v) => {
      const s = object(v);
      return { id: identity(s.id), message_count: count(s.message_count) };
    }),
    approvals: list(data.approvals, 100).map((v) => {
      const a = object(v);
      return {
        id: identity(a.id),
        task: identity(a.task),
        action: text(a.action),
        resource: text(a.resource),
        decidable: a.decidable === true,
      };
    }),
    files: list(data.workspaces || [], 200).flatMap((v) => {
      const w = object(v);
      return list(w.files, 1000).map((f) => ({
        path: text(f, 1024),
        resource: text(w.resource),
      }));
    }),
  };
}
export function connections(value: unknown): Connection[] {
  return list(object(value).connections, 100).map((v) => {
    const c = object(v),
      t = object(c.template);
    if (
      typeof c.expires !== "number" ||
      !Number.isFinite(c.expires) ||
      typeof c.credential_matches !== "boolean" ||
      typeof t.auto_accept !== "boolean"
    )
      throw new TypeError("Invalid approved connection");
    return {
      id: identity(c.id),
      state: text(c.state),
      credential_matches: c.credential_matches,
      expires: c.expires,
      remaining_calls: count(c.remaining_calls),
      total_calls: count(c.total_calls),
      template: {
        resource: text(t.resource),
        provider: text(t.provider),
        profile: text(t.profile),
        mode: text(t.mode),
        auto_accept: t.auto_accept,
        max_calls: count(t.max_calls),
        files: list(t.files, SELECTED_CONTEXT_FILES).map((f) => text(f, 1024)),
        skills: list(t.skills, 5).map((s) => text(s)),
      },
    };
  });
}
export function messages(value: unknown): Message[] {
  return list(object(value).messages).map((v) => {
    const m = object(v);
    if (
      !["user", "assistant", "tool"].includes(String(m.role)) ||
      typeof m.content !== "string" ||
      m.content.length > 100000
    )
      throw new TypeError("Invalid conversation message");
    return {
      id: count(m.id),
      role: m.role as Message["role"],
      content: m.content,
    };
  });
}
export function history(value: unknown): Job[] {
  return list(object(value).jobs, 10).map((v) => {
    const j = object(v);
    return {
      id: identity(j.id),
      goal: text(j.goal, 8000),
      state: text(j.state),
      phase: text(j.phase),
      calls: count(j.calls),
      steps: count(j.steps),
    };
  });
}

/** Newest bounded page, rendered chronologically; cursor never grants access. */
export function messagePage(value: unknown) {
  const raw = object(value),
    rows = messages(value);
  if (
    typeof raw.has_more !== "boolean" ||
    typeof raw.next_before !== "number" ||
    !Number.isSafeInteger(raw.next_before) ||
    raw.next_before < 0 ||
    rows.length > 50
  )
    throw new TypeError("Invalid message page");
  if (rows.some((row, i) => row.id <= 0 || (i > 0 && row.id <= rows[i - 1].id)))
    throw new TypeError("Invalid message order");
  if (
    raw.has_more
      ? !rows.length || raw.next_before !== rows[0].id
      : raw.next_before !== 0
  )
    throw new TypeError("Invalid message cursor");
  return { messages: rows, more: raw.has_more, before: raw.next_before };
}

export function unicodeText(value: unknown, max: number) {
  const result = text(value, max * 2);
  if (Array.from(result).length > max)
    throw new TypeError("Invalid text length");
  return result;
}
export type Chat = {
  id: string;
  title: string;
  custom_title: boolean;
  pinned: boolean;
  archived: boolean;
  revision: number;
  message_count: number;
};
export function chat(value: unknown): Chat {
  const raw = object(value);
  if (
    typeof raw.custom_title !== "boolean" ||
    typeof raw.pinned !== "boolean" ||
    typeof raw.archived !== "boolean"
  )
    throw new TypeError("Invalid chat metadata");
  return {
    id: identity(raw.id),
    title: unicodeText(raw.title, 120),
    custom_title: raw.custom_title,
    pinned: raw.pinned,
    archived: raw.archived,
    revision: count(raw.revision),
    message_count: count(raw.message_count),
  };
}
export function chats(value: unknown, project?: string) {
  const raw = object(value);
  if (typeof raw.has_more !== "boolean")
    throw new TypeError("Invalid chat catalogue");
  if (project && identity(raw.project_id) !== project)
    throw new TypeError("Chat catalogue project mismatch");
  const rows = list(raw.chats, 100).map(chat);
  if (new Set(rows.map((row) => row.id)).size !== rows.length)
    throw new TypeError("Duplicate chat identity");
  return { chats: rows, more: raw.has_more };
}

export type MessageMatch = {
  conversation_id: string;
  message_id: number;
  role: "user" | "assistant" | "tool";
  title: string;
  archived: boolean;
  snippet: string;
};
export function messageSearch(value: unknown, project: string, query: string) {
  const raw = object(value);
  if (
    identity(raw.project_id) !== project ||
    raw.query !== query.trim() ||
    typeof raw.has_more !== "boolean"
  )
    throw new TypeError("Search response scope mismatch");
  const snapshot = count(raw.snapshot),
    before = count(raw.next_before);
  const results = list(raw.results, 50).map((value) => {
    const row = object(value),
      message = count(row.message_id);
    if (
      message < 1 ||
      message > snapshot ||
      !["user", "assistant", "tool"].includes(String(row.role)) ||
      typeof row.archived !== "boolean"
    )
      throw new TypeError("Invalid search result");
    return {
      conversation_id: identity(row.conversation_id),
      message_id: message,
      role: row.role as MessageMatch["role"],
      title: unicodeText(row.title, 120),
      archived: row.archived,
      snippet: unicodeText(row.snippet, 260),
    };
  });
  if (
    results.some(
      (row, index) =>
        index > 0 && row.message_id >= results[index - 1].message_id,
    )
  )
    throw new TypeError("Invalid search order");
  if (
    raw.has_more
      ? !results.length || before !== results.at(-1)!.message_id
      : before !== 0
  )
    throw new TypeError("Invalid search cursor");
  return { results, snapshot, before, more: raw.has_more };
}
export function messageWindow(
  value: unknown,
  project: string,
  conversation: string,
  message: number,
) {
  const raw = object(value),
    page = messagePage(raw);
  if (
    identity(raw.project_id) !== project ||
    identity(raw.conversation_id) !== conversation ||
    raw.anchor_id !== message ||
    typeof raw.has_newer !== "boolean" ||
    !page.messages.some((row) => row.id === message)
  )
    throw new TypeError("Message window scope mismatch");
  return { ...page, newer: raw.has_newer };
}

export function chatInfo(
  value: unknown,
  project: string,
  conversation: string,
) {
  const raw = object(value),
    result = chat(raw.chat);
  if (identity(raw.project_id) !== project || result.id !== conversation)
    throw new TypeError("Chat info scope mismatch");
  return result;
}
