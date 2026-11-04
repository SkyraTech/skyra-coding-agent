import { invoke, isTauri } from "@tauri-apps/api/core";
import type { TaskTransport } from "../../../packages/client/src/tasks.ts";

export class ServiceError extends Error {
  code: string;
  uncertain: boolean;
  constructor(code: string, uncertain = false) {
    const descriptions: Record<string, string> = {
      invalid_input: "The request was rejected. Review the entered values before trying again.",
      not_configured:
        "Configure the private Windows connection, then restart Skyra Code.",
      forbidden:
        "This operation is outside the approved connection or current project permissions.",
      conflict:
        "State or configuration changed. Reconcile the existing request before submitting another.",
      connection_failed:
        "The local coding service is unavailable. Check its background launcher.",
      capacity_reached: "Chat execution capacity is full. Your saved message is preserved and will be checked again.",
      service_unavailable:
        "The coding capability or background execution is not enabled in the local service.",
      unauthenticated:
        "The native credential was rejected. Update the private connection configuration.",
      response_too_large:
        "This response exceeds the display limit. Load a smaller history page.",
    };
    super(
      (descriptions[code] || "Unable to complete this service request.") +
        (uncertain
          ? " Outcome uncertain; reconcile the original request."
          : ""),
    );
    this.code = code;
    this.uncertain = uncertain;
  }
}
export const preview =
  !isTauri() && new URLSearchParams(location.search).get("preview") === "1";
export async function readiness(): Promise<{ configured: boolean }> {
  if (preview) return { configured: true };
  return isTauri() ? invoke("connection_status") : { configured: false };
}
async function call(
  method: string,
  path: string,
  body?: unknown,
  signal?: AbortSignal,
): Promise<unknown> {
  if (signal?.aborted) throw new DOMException("Aborted", "AbortError");
  if (preview) return (await import("./fixture")).dispatch(method, path, body);
  if (!isTauri()) throw new ServiceError("not_configured");
  try {
    // Cancellation of renderer observation never claims to cancel an admitted command.
    return await invoke("service_request", {
      request: { method, path, body: body ?? null },
    });
  } catch (error) {
    const e = error as { code?: string; uncertain?: boolean };
    throw new ServiceError(e?.code || "service_error", e?.uncertain === true);
  }
}
export const transport: TaskTransport = {
  get: (path, signal) => call("GET", path, undefined, signal),
  post: (path, body, signal) => call("POST", path, body, signal),
};
