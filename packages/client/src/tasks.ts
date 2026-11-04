import { identifier as id, type ReadTransport } from "./index.ts";

/** Implemented v1 delegation receipt, separate from the proposed general agent intent. */
export type CodingTask = {
  schema_version: 1;
  task_id: string;
  connection_id: string;
  project_id: string;
  session_id: string;
  origin: "jarvis" | "desktop";
  state: string;
  phase: string;
  calls: number;
  steps: number;
  control: "cancel" | "pause" | null;
  deadline: number;
  proposal_id: string | null;
  run_id: string | null;
  diagnostics?: {
    observed_at: number;
    last_progress_at: number;
    next_due: number;
    runner_state: "never_seen" | "recent" | "in_progress" | "stale";
    runner_age_seconds: number | null;
  };
};
export interface TaskTransport extends ReadTransport {
  post(path: string, body?: unknown, signal?: AbortSignal): Promise<unknown>;
}

function text(value: unknown, max: number): value is string {
  return (
    typeof value === "string" && value.trim().length > 0 && value.length <= max
  );
}
function record(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}
export function codingTask(value: unknown): CodingTask {
  if (!record(value) || value.schema_version !== 1)
    throw new TypeError("Unsupported coding task response");
  for (const field of [
    "task_id",
    "connection_id",
    "project_id",
    "session_id",
  ]) {
    if (typeof value[field] !== "string")
      throw new TypeError("Invalid coding task identity");
    id(value[field]);
  }
  if (
    (value.origin !== "jarvis" && value.origin !== "desktop") ||
    !text(value.state, 64) ||
    !text(value.phase, 64) ||
    typeof value.deadline !== "number" ||
    !Number.isFinite(value.deadline) ||
    value.deadline < 0 ||
    (value.control !== null &&
      value.control !== "cancel" &&
      value.control !== "pause")
  ) {
    throw new TypeError("Invalid coding task status");
  }
  for (const field of ["calls", "steps"]) {
    if (
      typeof value[field] !== "number" ||
      !Number.isSafeInteger(value[field]) ||
      value[field] < 0
    )
      throw new TypeError("Invalid coding task counter");
  }
  for (const field of ["proposal_id", "run_id"]) {
    if (value[field] !== null) {
      if (typeof value[field] !== "string")
        throw new TypeError("Invalid coding evidence reference");
      id(value[field]);
    }
  }
  let diagnostics: CodingTask["diagnostics"];
  if (value.diagnostics !== undefined) {
    const d = value.diagnostics;
    if (!record(d) || !["never_seen", "recent", "in_progress", "stale"].includes(String(d.runner_state)))
      throw new TypeError("Invalid coding runner observation");
    for (const field of ["observed_at", "last_progress_at", "next_due"])
      if (typeof d[field] !== "number" || !Number.isFinite(d[field]) || d[field] < 0)
        throw new TypeError("Invalid coding task timing");
    if (d.runner_age_seconds !== null && (typeof d.runner_age_seconds !== "number" || !Number.isFinite(d.runner_age_seconds) || d.runner_age_seconds < 0))
      throw new TypeError("Invalid coding runner age");
    diagnostics = { observed_at: Number(d.observed_at), last_progress_at: Number(d.last_progress_at),
      next_due: Number(d.next_due), runner_state: d.runner_state as NonNullable<CodingTask["diagnostics"]>["runner_state"],
      runner_age_seconds: d.runner_age_seconds as number | null };
  }
  // Build a projection rather than passing unvalidated extra server fields to the UI.
  return {
    schema_version: 1,
    task_id: String(value.task_id),
    connection_id: String(value.connection_id),
    project_id: String(value.project_id),
    session_id: String(value.session_id),
    origin: value.origin,
    state: value.state,
    phase: value.phase,
    calls: Number(value.calls),
    steps: Number(value.steps),
    control: value.control,
    deadline: value.deadline,
    proposal_id: value.proposal_id === null ? null : String(value.proposal_id),
    run_id: value.run_id === null ? null : String(value.run_id),
    ...(diagnostics ? { diagnostics } : {}),
  };
}

/** The future native workbench and headless callers share these exact operations. */
export class CodingTaskClient {
  #transport: TaskTransport;
  constructor(transport: TaskTransport) {
    this.#transport = transport;
  }
  async submit(
    connection: string,
    goal: string,
    session: string,
    requestId: string,
    signal?: AbortSignal,
  ): Promise<CodingTask> {
    if (!text(goal, 8000) || !text(requestId, 256))
      throw new TypeError("Goal and stable request identity required");
    const path = `/v1/coding-connections/${id(connection)}/tasks`;
    const result = await this.#transport.post(
      path,
      { goal, session_id: id(session), request_id: requestId },
      signal,
    );
    const task = codingTask(result);
    if (task.connection_id !== connection || task.session_id !== session)
      throw new TypeError("Mismatched coding task response");
    return task;
  }
  async task(task: string, signal?: AbortSignal): Promise<CodingTask> {
    const result = codingTask(
      await this.#transport.get(`/v1/coding-tasks/${id(task)}`, signal),
    );
    if (result.task_id !== task)
      throw new TypeError("Mismatched coding task identity");
    return result;
  }
  async lookup(
    connection: string,
    requestId: string,
    signal?: AbortSignal,
  ): Promise<CodingTask | null> {
    if (!text(requestId, 256))
      throw new TypeError("Stable request identity required");
    const result = await this.#transport.post(
      `/v1/coding-connections/${id(connection)}/task-request`,
      { request_id: requestId },
      signal,
    );
    if (!record(result) || !Object.hasOwn(result, "task"))
      throw new TypeError("Invalid lookup response");
    if (result.task === null) return null;
    const task = codingTask(result.task);
    if (task.connection_id !== connection)
      throw new TypeError("Mismatched coding connection");
    return task;
  }
  async cancel(task: string, signal?: AbortSignal): Promise<CodingTask> {
    const result = codingTask(
      await this.#transport.post(
        `/v1/coding-tasks/${id(task)}/cancel`,
        undefined,
        signal,
      ),
    );
    if (result.task_id !== task)
      throw new TypeError("Mismatched coding task identity");
    return result;
  }
}
