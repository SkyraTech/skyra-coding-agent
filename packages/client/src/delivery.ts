import { identifier } from "./index.ts";
import { object, text } from "./catalog.ts";
import type { TaskTransport } from "./tasks.ts";
const hash = (v: unknown) => {
  if (typeof v !== "string" || !/^[a-f0-9]{64}$/.test(v)) throw new TypeError("Invalid delivery fingerprint");
  return v;
};
export function deliveryReceipt(raw: unknown) {
  const d = object(raw);
  if (!Array.isArray(d.evidence) || d.evidence.length > 100) throw new TypeError("Invalid delivery evidence");
  return { id: identifier(text(d.id)), run: identifier(text(d.run)), target: text(d.target),
    state: text(d.state), sha256: hash(d.sha256), evidence: d.evidence.map(v => text(v, 1024)) };
}
export type DeliveryReceipt = ReturnType<typeof deliveryReceipt>;
export function deliveryReview(raw: unknown, task: string) {
  const r = object(raw), p = object(r.plan), d = object(p.delivery);
  if (p.task_id !== task || p.target !== d.target || p.run_id !== d.run ||
      typeof p.grants_source_write !== "boolean" || !["ask", "full"].includes(String(p.mode)) ||
      !Number.isSafeInteger(p.policy_version) || Number(p.policy_version) < 1 ||
      !Array.isArray(d.changes) || d.changes.length < 1 || d.changes.length > 10)
    throw new TypeError("Invalid delivery review");
  return { sha256: hash(r.sha256), task_id: identifier(text(p.task_id)), project_id: identifier(text(p.project_id)),
    run_id: identifier(text(p.run_id)), target: text(p.target), source_directory: text(p.source_directory, 4096),
    grants_source_write: p.grants_source_write, mode: String(p.mode), policy_version: Number(p.policy_version),
    changes: d.changes.map(raw => {
      const c = object(raw);
      return {path: text(c.path, 1024), before_sha256: c.before_sha256 === "absent" ? "absent" : hash(c.before_sha256),
        sha256: hash(c.sha256), patch: text(c.patch, 128000)};
    }) };
}
export type DeliveryReview = ReturnType<typeof deliveryReview>;
export class SourceDeliveryClient {
  #transport: TaskTransport;
  constructor(transport: TaskTransport) { this.#transport = transport; }
  private path(task: string) { return `/v1/coding-tasks/${identifier(task)}/source-delivery`; }
  async options(task: string) {
    const v = object(await this.#transport.get(this.path(task)));
    if (v.task_id !== task || !Array.isArray(v.targets) || v.targets.length > 200 || !Array.isArray(v.deliveries) || v.deliveries.length > 100)
      throw new TypeError("Invalid delivery catalogue");
    return {task_id: task, run_id: identifier(text(v.run_id)), targets: v.targets.map(t => text(t)), deliveries: v.deliveries.map(deliveryReceipt)};
  }
  async preview(task: string, target: string) {
    const result = deliveryReview(await this.#transport.post(this.path(task) + "/preview", {target}), task);
    if (result.target !== target) throw new TypeError("Delivery target changed");
    return result;
  }
  async confirm(task: string, target: string, expected_sha256: string, request_id: string) {
    return deliveryReceipt(await this.#transport.post(this.path(task) + "/confirm", {target: text(target), expected_sha256: hash(expected_sha256), request_id: text(request_id,128)}));
  }
  async request(task: string, request_id: string) {
    const v = object(await this.#transport.post(this.path(task) + "/request", {request_id: text(request_id,128)}));
    return v.delivery === null ? null : deliveryReceipt(v.delivery);
  }
  async withdraw(task: string, request_id: string) {
    const v = object(await this.#transport.post(this.path(task) + "/withdraw", {request_id: text(request_id,128)}));
    return v.delivery === null ? null : deliveryReceipt(v.delivery);
  }

}
