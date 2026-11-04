import { identifier } from "./index.ts";
import { object, text } from "./catalog.ts";
import type { TaskTransport } from "./tasks.ts";
export type ActivationInput = {
  preparation: string;
  runtime_id: string;
  worker_id: string;
  mode: "ask" | "full";
  timeout: number;
};
export type ActivationReview = {
  sha256: string;
  plan: Record<string, unknown>;
};
export type ActivationOptions = {
  available: boolean;
  runtimes: { id: string; kind: string; executable: string }[];
  workers: { id: string; name: string }[];
  activations: { request_id: string; preparation: string }[];
};
export type Activation = {
  active: boolean;
  reconciliation_required: boolean;
  request_id: string;
  config: Record<string, unknown>;
};
function list(value: unknown): unknown[] {
  if (!Array.isArray(value) || value.length > 100)
    throw new TypeError("Invalid activation list");
  return value;
}
function sha(value: unknown) {
  const result = text(value);
  if (!/^[a-f0-9]{64}$/.test(result))
    throw new TypeError("Invalid activation fingerprint");
  return result;
}
export function activationReview(value: unknown): ActivationReview {
  const result = object(value),
    plan = object(result.plan);
  if (plan.version !== 1 || plan.starts_work !== false)
    throw new TypeError("Invalid activation review");
  return { sha256: sha(result.sha256), plan };
}
export class ActivationClient {
  private transport: TaskTransport;
  constructor(transport: TaskTransport) {
    this.transport = transport;
  }
  path(project: string) {
    return `/v1/projects/${identifier(project)}/source-activation`;
  }
  async options(project: string): Promise<ActivationOptions> {
    const result = object(await this.transport.get(this.path(project)));
    if (
      result.version !== 1 ||
      result.project_id !== project ||
      typeof result.available !== "boolean"
    )
      throw new TypeError("Activation options mismatch");
    return {
      available: result.available,
      runtimes: list(result.runtimes).map((v) => {
        const r = object(v);
        return {
          id: sha(r.id),
          kind: text(r.kind),
          executable: text(r.executable, 4096),
        };
      }),
      workers: list(result.workers).map((v) => {
        const r = object(v);
        return { id: sha(r.id), name: text(r.name) };
      }),
      activations: list(result.activations).map((v) => {
        const r = object(v);
        return {
          request_id: text(r.request_id, 200),
          preparation: text(r.preparation, 200),
        };
      }),
    };
  }
  async preview(project: string, input: ActivationInput) {
    const result = activationReview(
      await this.transport.post(this.path(project) + "/preview", input),
    );
    if (
      result.plan.project_id !== project ||
      result.plan.preparation !== input.preparation
    )
      throw new TypeError("Activation review mismatch");
    return result;
  }
  decode(value: unknown, project: string, request: string): Activation | null {
    const raw = object(value).activation;
    if (raw === null) return null;
    const result = object(raw),
      config = object(result.config);
    if (
      result.project_id !== project ||
      result.request_id !== request ||
      config.project !== project ||
      typeof result.active !== "boolean" ||
      typeof result.reconciliation_required !== "boolean" ||
      result.starts_work !== false
    )
      throw new TypeError("Activation receipt mismatch");
    return {
      active: result.active,
      reconciliation_required: result.reconciliation_required,
      request_id: request,
      config,
    };
  }
  async confirm(
    project: string,
    input: ActivationInput,
    review: ActivationReview,
    request: string,
  ) {
    const result = this.decode(
      await this.transport.post(this.path(project) + "/confirm", {
        ...input,
        expected_sha256: review.sha256,
        request_id: request,
        allow_native_execution: true,
      }),
      project,
      request,
    );
    if (!result) throw new TypeError("Missing activation receipt");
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
  async withdraw(project: string, request: string, review: ActivationReview) {
    const value = object(
      await this.transport.post(this.path(project) + "/withdraw", {
        request_id: request,
        expected_sha256: review.sha256,
      }),
    );
    if (typeof value.withdrawn !== "boolean")
      throw new TypeError("Invalid activation withdrawal");
    const activation = this.decode(value, project, request);
    if (value.withdrawn && activation)
      throw new TypeError("Contradictory withdrawal");
    return { withdrawn: value.withdrawn, activation };
  }
}
