import { identifier as id } from "./index.ts";
import { codingTask, type CodingTask, type TaskTransport } from "./tasks.ts";

export type CodingCommandReceipt = {
  schema_version: 1;
  conversation_id: string;
  task: CodingTask;
  request_message_id: number;
  receipt_message_id: number;
};
export type CodingObservationReceipt = {
  schema_version: 1;
  conversation_id: string;
  task: CodingTask;
  status_message_id: number;
};

function object(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}
function message(value: unknown): number {
  if (typeof value !== "number" || !Number.isSafeInteger(value) || value < 1)
    throw new TypeError("Invalid conversation message reference");
  return value;
}
function base(value: unknown, conversation: string) {
  if (
    !object(value) ||
    value.schema_version !== 1 ||
    value.conversation_id !== conversation
  )
    throw new TypeError("Invalid conversation coding receipt");
  const task = codingTask(value.task);
  if (task.session_id !== conversation)
    throw new TypeError("Task outside conversation");
  return { value, task };
}
export function codingCommand(
  value: unknown,
  conversation: string,
): CodingCommandReceipt {
  const result = base(value, conversation);
  return {
    schema_version: 1,
    conversation_id: conversation,
    task: result.task,
    request_message_id: message(result.value.request_message_id),
    receipt_message_id: message(result.value.receipt_message_id),
  };
}
function observation(
  value: unknown,
  conversation: string,
  taskId: string,
): CodingObservationReceipt {
  const result = base(value, conversation);
  if (result.task.task_id !== taskId)
    throw new TypeError("Mismatched coding task identity");
  return {
    schema_version: 1,
    conversation_id: conversation,
    task: result.task,
    status_message_id: message(result.value.status_message_id),
  };
}
function requestIdentity(value: string) {
  if (typeof value !== "string" || value.length < 1 || value.length > 256)
    throw new TypeError("Stable conversation request identity required");
  return value;
}

/** Explicit trusted-host dispatch; ordinary model replies never invoke these methods. */
export class ConversationCodingClient {
  #transport: TaskTransport;
  constructor(transport: TaskTransport) {
    this.#transport = transport;
  }

  async withdraw(
    connection: string,
    session: string,
    requestId: string,
    signal?: AbortSignal,
  ): Promise<{ withdrawn: boolean; command: CodingCommandReceipt | null }> {
    const result = await this.#transport.post(
      `/v1/conversations/${id(session)}/coding-command-withdraw`,
      { connection_id: id(connection), request_id: requestIdentity(requestId) },
      signal,
    );
    if (
      !object(result) ||
      result.schema_version !== 1 ||
      result.conversation_id !== session ||
      result.connection_id !== connection ||
      typeof result.withdrawn !== "boolean"
    )
      throw new TypeError("Invalid withdrawal receipt");
    if (result.withdrawn) {
      message(result.message_id);
      if (result.command !== null)
        throw new TypeError("Contradictory withdrawal receipt");
      return { withdrawn: true, command: null };
    }
    const command = codingCommand(result.command, session);
    if (command.task.connection_id !== connection)
      throw new TypeError("Mismatched coding connection");
    return { withdrawn: false, command };
  }

  async submit(
    connection: string,
    goal: string,
    session: string,
    requestId: string,
    signal?: AbortSignal,
  ): Promise<CodingCommandReceipt> {
    if (typeof goal !== "string" || !goal.trim() || goal.length > 8000)
      throw new TypeError("Bounded goal required");
    const result = codingCommand(
      await this.#transport.post(
        `/v1/conversations/${id(session)}/coding-commands`,
        {
          connection_id: id(connection),
          goal,
          request_id: requestIdentity(requestId),
        },
        signal,
      ),
      session,
    );
    if (result.task.connection_id !== connection)
      throw new TypeError("Mismatched coding connection");
    return result;
  }

  async lookup(
    connection: string,
    session: string,
    requestId: string,
    signal?: AbortSignal,
  ): Promise<CodingCommandReceipt | null> {
    const result = await this.#transport.post(
      `/v1/conversations/${id(session)}/coding-command-request`,
      { connection_id: id(connection), request_id: requestIdentity(requestId) },
      signal,
    );
    if (!object(result) || !Object.hasOwn(result, "command"))
      throw new TypeError("Invalid command lookup response");
    if (result.command === null) return null;
    const command = codingCommand(result.command, session);
    if (command.task.connection_id !== connection)
      throw new TypeError("Mismatched coding connection");
    return command;
  }

  async observe(
    session: string,
    taskId: string,
    signal?: AbortSignal,
  ): Promise<CodingObservationReceipt> {
    return observation(
      await this.#transport.post(
        `/v1/conversations/${id(session)}/coding-tasks/${id(taskId)}/observe`,
        undefined,
        signal,
      ),
      session,
      taskId,
    );
  }

  async cancel(
    session: string,
    taskId: string,
    signal?: AbortSignal,
  ): Promise<CodingObservationReceipt> {
    return observation(
      await this.#transport.post(
        `/v1/conversations/${id(session)}/coding-tasks/${id(taskId)}/cancel`,
        undefined,
        signal,
      ),
      session,
      taskId,
    );
  }
}
