import { identifier } from "./index.ts";
import { object, text } from "./catalog.ts";
import type { TaskTransport } from "./tasks.ts";
export type SourceInput = {
  files: string[];
  protected_paths: string[];
  request_id: string;
};
export type SourceReview = { sha256: string; plan: Record<string, unknown> };
export type Preparation = {
  state: "preparing" | "prepared" | "withdrawn";
  request_id: string;
  execution_enabled: false;
  plan?: Record<string, unknown>;
  snapshot_intact?: boolean;
  source_current?: boolean;
  reconciliation_required?: boolean;
};
export function sourceReview(v: unknown): SourceReview {
  const value = object(v),
    plan = object(value.plan);
  if (
    typeof value.sha256 !== "string" ||
    !/^[a-f0-9]{64}$/.test(value.sha256) ||
    plan.version !== 1 ||
    plan.execution_enabled !== false ||
    plan.provider_calls !== false ||
    plan.policy_changes !== false
  )
    throw new TypeError("Invalid source review");
  return { sha256: value.sha256, plan };
}
export class SourceSetupClient {
  private transport: TaskTransport;
  constructor(transport: TaskTransport) {
    this.transport = transport;
  }
  path(project: string) {
    return `/v1/projects/${identifier(project)}/source-setup`;
  }
  async preview(project: string, input: SourceInput) {
    const review = sourceReview(
      await this.transport.post(this.path(project) + "/preview", input),
    );
    if (
      review.plan.project_id !== project ||
      review.plan.request_id !== input.request_id
    )
      throw new TypeError("Source review scope mismatch");
    return review;
  }
  decode(value: unknown, project: string, request: string): Preparation | null {
    const raw = object(value).preparation;
    if (raw === null) return null;
    const row = object(raw);
    if (
      !["preparing", "prepared", "withdrawn"].includes(String(row.state)) ||
      row.request_id !== request ||
      row.execution_enabled !== false
    )
      throw new TypeError("Invalid source receipt");
    if (row.state !== "withdrawn") {
      const plan = object(row.plan);
      if (
        plan.project_id !== project ||
        plan.request_id !== request ||
        typeof row.snapshot_intact !== "boolean" ||
        typeof row.source_current !== "boolean" ||
        typeof row.reconciliation_required !== "boolean"
      )
        throw new TypeError("Source receipt scope mismatch");
    }
    return row as Preparation;
  }
  async prepare(project: string, input: SourceInput, review: SourceReview) {
    const result = this.decode(
      await this.transport.post(this.path(project) + "/prepare", {
        ...input,
        expected_sha256: review.sha256,
      }),
      project,
      input.request_id,
    );
    if (!result) throw new TypeError("Missing source preparation");
    return result;
  }
  async status(project: string, request: string) {
    return this.decode(
      await this.transport.post(this.path(project) + "/request", {
        request_id: request,
      }),
      project,
      request,
    );
  }
  async withdraw(project: string, input: SourceInput, review: SourceReview) {
    const result = this.decode(
      await this.transport.post(this.path(project) + "/withdraw", {
        request_id: input.request_id,
        expected_sha256: review.sha256,
      }),
      project,
      input.request_id,
    );
    if (!result) throw new TypeError("Missing withdrawal receipt");
    return result;
  }
  async history(project: string) {
    const rows = object(
      await this.transport.get(this.path(project)),
    ).preparations;
    if (!Array.isArray(rows) || rows.length > 20)
      throw new TypeError("Invalid preparation history");
    return rows.map((v) => {
      const row = object(v);
      if (!["preparing", "prepared", "withdrawn"].includes(String(row.state)))
        throw new TypeError("Invalid preparation state");
      return {
        request_id: text(row.request_id, 200),
        state: String(row.state),
      };
    });
  }
}
