import { invoke, isTauri } from "@tauri-apps/api/core";
import type { TaskTransport } from "../../../packages/client/src/tasks.ts";

export class ServiceError extends Error {
  code: string;
  uncertain: boolean;
  constructor(code: string, uncertain = false) {
    const descriptions: Record<string, string> = {
      invalid_input: "The request was rejected. Review the entered values before trying again.",
      not_configured:
        "Configure the private connection, then restart Skyra Code.",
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
        "The session token was missing or rejected. Sign in to an authorized development session.",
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
  !isTauri() &&
  typeof location !== "undefined" &&
  new URLSearchParams(location.search).get("preview") === "1";

// Session / in-memory storage for developer authentication (NOT localStorage for tokens)
let inMemoryToken: string | null = null;
let inMemoryPrincipal: { actor: string; role: string } | null = null;

export function isValidLocalApiBase(url: string): boolean {
  try {
    const parsed = new URL(url);
    return (
      (parsed.protocol === "http:" || parsed.protocol === "https:") &&
      (parsed.hostname === "127.0.0.1" || parsed.hostname === "localhost")
    );
  } catch {
    return false;
  }
}

export function getApiBase(): string {
  const param =
    typeof window !== "undefined" && typeof window.location !== "undefined"
      ? new URLSearchParams(window.location.search).get("api_url")
      : null;
  if (param && isValidLocalApiBase(param)) return param.replace(/\/+$/, "");
  const stored =
    typeof sessionStorage !== "undefined"
      ? sessionStorage.getItem("skyra.api_base")
      : null;
  if (stored && isValidLocalApiBase(stored)) return stored.replace(/\/+$/, "");
  return "http://127.0.0.1:8000";
}

export function setApiBase(base: string): void {
  if (!isValidLocalApiBase(base)) {
    throw new Error("Rejected: API base must be a trusted loopback origin (127.0.0.1 or localhost)");
  }
  if (typeof sessionStorage !== "undefined") {
    sessionStorage.setItem("skyra.api_base", base.replace(/\/+$/, ""));
  }
}

export function getAuthToken(): string | null {
  if (inMemoryToken) return inMemoryToken;
  return typeof sessionStorage !== "undefined"
    ? sessionStorage.getItem("skyra.auth_token")
    : null;
}

export function setAuthToken(token: string | null): void {
  inMemoryToken = token;
  if (typeof sessionStorage !== "undefined") {
    if (token) {
      sessionStorage.setItem("skyra.auth_token", token);
    } else {
      sessionStorage.removeItem("skyra.auth_token");
      inMemoryPrincipal = null;
    }
  }
}

export function getAuthPrincipal(): { actor: string; role: string } | null {
  if (inMemoryPrincipal) return inMemoryPrincipal;
  if (typeof sessionStorage !== "undefined") {
    const stored = sessionStorage.getItem("skyra.auth_principal");
    if (stored) {
      try {
        return JSON.parse(stored);
      } catch {
        return null;
      }
    }
  }
  return null;
}

export function setAuthPrincipal(
  principal: { actor: string; role: string } | null,
): void {
  inMemoryPrincipal = principal;
  if (typeof sessionStorage !== "undefined") {
    if (principal) {
      sessionStorage.setItem("skyra.auth_principal", JSON.stringify(principal));
    } else {
      sessionStorage.removeItem("skyra.auth_principal");
    }
  }
}

export async function readiness(): Promise<{ configured: boolean }> {
  if (preview) return { configured: true };
  if (isTauri()) return invoke("connection_status");
  try {
    const res = await fetch(`${getApiBase()}/ready`);
    return { configured: res.ok };
  } catch {
    return { configured: false };
  }
}

async function call(
  method: string,
  path: string,
  body?: unknown,
  signal?: AbortSignal,
): Promise<unknown> {
  if (signal?.aborted) throw new DOMException("Aborted", "AbortError");
  if (preview) return (await import("./fixture")).dispatch(method, path, body);
  if (isTauri()) {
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

  // Standalone Web Client Mode: direct HTTP fetch to FastAPI service
  const base = getApiBase();
  const token = getAuthToken();
  const headers: Record<string, string> = {
    "Accept": "application/json",
  };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }

  let res: Response;
  try {
    res = await fetch(`${base}${path}`, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal,
    });
  } catch {
    if (signal?.aborted) throw new DOMException("Aborted", "AbortError");
    throw new ServiceError("connection_failed");
  }

  if (res.status === 401) {
    throw new ServiceError("unauthenticated");
  }
  if (res.status === 403) {
    throw new ServiceError("forbidden");
  }
  if (res.status === 404) {
    throw new ServiceError("invalid_input");
  }
  if (res.status === 409) {
    throw new ServiceError("conflict");
  }
  if (res.status === 503) {
    throw new ServiceError("service_unavailable");
  }
  if (!res.ok) {
    let errDetail = "service_error";
    try {
      const errJson = await res.json();
      errDetail = errJson.detail || errJson.error || errDetail;
    } catch {}
    throw new ServiceError(errDetail);
  }

  const contentType = res.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    return await res.json();
  }
  return await res.text();
}

export const api = {
  get: (path: string, signal?: AbortSignal) => call("GET", path, undefined, signal),
  post: (path: string, body?: unknown, signal?: AbortSignal) => call("POST", path, body, signal),
  put: (path: string, body?: unknown, signal?: AbortSignal) => call("PUT", path, body, signal),
  delete: (path: string, signal?: AbortSignal) => call("DELETE", path, undefined, signal),
};

export const transport: TaskTransport = {
  get: (path, signal) => call("GET", path, undefined, signal),
  post: (path, body, signal) => call("POST", path, body, signal),
};
