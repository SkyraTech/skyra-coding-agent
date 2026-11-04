/** Inject an authenticated transport in the native/service host, never credentials in UI state. */
export interface ReadTransport {
  get(path: string, signal?: AbortSignal): Promise<unknown>;
}

export function identifier(value: string): string {
  if (typeof value !== "string" || !/^[a-zA-Z0-9_-]{1,64}$/.test(value)) {
    throw new TypeError("Invalid resource identifier");
  }
  return value;
}

/** Read-only adapter to the current core. Responses require product-specific decoding. */
export class CodingClient {
  #transport: ReadTransport;
  constructor(transport: ReadTransport) {
    this.#transport = transport;
  }
  projects(signal?: AbortSignal): Promise<unknown> {
    return this.#transport.get("/v1/projects", signal);
  }
  project(project: string, signal?: AbortSignal): Promise<unknown> {
    return this.#transport.get(
      `/v1/projects/${identifier(project)}/dashboard`,
      signal,
    );
  }
  jobs(project: string, signal?: AbortSignal): Promise<unknown> {
    return this.#transport.get(
      `/v1/projects/${identifier(project)}/build-jobs`,
      signal,
    );
  }
  messages(session: string, signal?: AbortSignal): Promise<unknown> {
    return this.#transport.get(
      `/v1/conversations/${identifier(session)}/messages`,
      signal,
    );
  }
  codingHistory(session: string, signal?: AbortSignal): Promise<unknown> {
    return this.#transport.get(
      `/v1/conversations/${identifier(session)}/coding-history`,
      signal,
    );
  }
}
