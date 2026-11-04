import { identifier } from "./index.ts";
import { connections, object, text } from "./catalog.ts";
import type { TaskTransport } from "./tasks.ts";

export type Scope = {
  resource: string;
  files: string[];
  profiles: { name: string; protected_paths: string[] }[];
};
export type SetupOptions = {
  permission_mode: string;
  policy_version: number;
  scopes: Scope[];
  providers: { name: string; model: string }[];
};
export type SetupInput = {
  template: {
    resource: string;
    profile: string;
    provider: string;
    files: string[];
    max_calls: number;
    max_cycles: number;
    max_steps: number;
    duration_seconds: number;
    allow_model_calls: true;
    mode: "feature";
    auto_accept: false;
  };
  total_calls: number;
  expires: number;
};
export type SetupReview = { sha256: string; plan: Record<string, unknown> };
function list(v: unknown, max = 100): unknown[] {
  if (!Array.isArray(v) || v.length > max)
    throw new TypeError("Invalid setup catalogue");
  return v;
}
export function reviewValue(v: unknown): SetupReview {
  const value = object(v),
    plan = object(value.plan);
  if (
    typeof value.sha256 !== "string" ||
    !/^[a-f0-9]{64}$/.test(value.sha256) ||
    plan.schema_version !== 1 ||
    plan.starts_work !== false ||
    plan.changes_policy !== false ||
    plan.credential !== "current-owner-controller"
  )
    throw new TypeError("Invalid owner review");
  return { sha256: value.sha256, plan };
}
export class OwnerSetupClient {
  private transport: TaskTransport;
  constructor(transport: TaskTransport) {
    this.transport = transport;
  }
  path(project: string) {
    return `/v1/projects/${identifier(project)}/coding-setup`;
  }
  async options(project: string): Promise<SetupOptions> {
    const value = object(await this.transport.get(this.path(project)));
    if (
      value.schema_version !== 1 ||
      value.project_id !== project ||
      value.policy_changes_allowed !== false ||
      !["read_only", "ask", "full"].includes(String(value.permission_mode)) ||
      !Number.isSafeInteger(value.policy_version)
    )
      throw new TypeError("Invalid setup options");
    return {
      permission_mode: String(value.permission_mode),
      policy_version: Number(value.policy_version),
      scopes: list(value.scopes).map((v) => {
        const s = object(v);
        return {
          resource: text(s.resource),
          files: list(s.files).map((p) => text(p, 1024)),
          profiles: list(s.profiles).map((v) => {
            const p = object(v);
            return {
              name: text(p.name),
              protected_paths: list(p.protected_paths).map((v) =>
                text(v, 1024),
              ),
            };
          }),
        };
      }),
      providers: list(value.providers).map((v) => {
        const p = object(v);
        return { name: text(p.name), model: text(p.model) };
      }),
    };
  }
  async preview(project: string, input: SetupInput) {
    const review = reviewValue(
      await this.transport.post(this.path(project) + "/preview", input),
    );
    if (review.plan.project_id !== project)
      throw new TypeError("Review project mismatch");
    return review;
  }
  async confirm(
    project: string,
    input: SetupInput,
    review: SetupReview,
    requestId: string,
  ) {
    const value = await this.transport.post(this.path(project) + "/confirm", {
      ...input,
      expected_sha256: review.sha256,
      request_id: requestId,
    });
    return this.connection(value, project);
  }
  async lookup(project: string, requestId: string) {
    const value = object(
      await this.transport.post(this.path(project) + "/request", {
        request_id: requestId,
      }),
    );
    return value.connection === null
      ? null
      : this.connection(value.connection, project);
  }
  private connection(value: unknown, project: string) {
    const raw = object(value),
      result = connections({ connections: [raw] })[0];
    if (raw.project_id !== project || !result.credential_matches)
      throw new TypeError("Owner connection mismatch");
    return result;
  }
  async withdraw(project: string, requestId: string) {
    const value = object(
      await this.transport.post(this.path(project) + "/withdraw", {
        request_id: requestId,
      }),
    );
    if (
      typeof value.withdrawn !== "boolean" ||
      (value.withdrawn && value.connection !== null)
    )
      throw new TypeError("Invalid withdrawal");
    return {
      withdrawn: value.withdrawn,
      connection:
        value.connection === null
          ? null
          : this.connection(value.connection, project),
    };
  }
}
