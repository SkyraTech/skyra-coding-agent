import test from "node:test";
import assert from "node:assert/strict";
import {
  ConversationCodingClient,
  codingCommand,
} from "../packages/client/src/conversation.ts";

const task = () => ({
  schema_version: 1,
  task_id: "task",
  connection_id: "connection",
  project_id: "project",
  session_id: "session",
  origin: "jarvis",
  state: "running",
  phase: "baseline",
  calls: 0,
  steps: 1,
  control: "cancel",
  deadline: 2000,
  proposal_id: null,
  run_id: null,
});
const receipt = () => ({
  schema_version: 1,
  conversation_id: "session",
  task: task(),
  request_message_id: 1,
  receipt_message_id: 2,
});

test("conversation client dispatches explicit commands, reconciles and records actual pending cancellation", async () => {
  const calls = [],
    signal = new AbortController().signal;
  const client = new ConversationCodingClient({
    get: async () => assert.fail("No implicit read or UI automation"),
    post: async (path, body, currentSignal) => {
      calls.push({ path, body, currentSignal });
      if (path.endsWith("coding-command-request"))
        return { command: receipt() };
      if (path.endsWith("coding-commands")) return receipt();
      return {
        schema_version: 1,
        conversation_id: "session",
        task: task(),
        status_message_id: 3,
      };
    },
  });
  await client.submit(
    "connection",
    "Build useful product",
    "session",
    "persisted-intent",
    signal,
  );
  assert.equal(
    (await client.lookup("connection", "session", "persisted-intent", signal))
      .receipt_message_id,
    2,
  );
  await client.observe("session", "task", signal);
  assert.equal(
    (await client.cancel("session", "task", signal)).task.control,
    "cancel",
  );
  assert.deepEqual(
    calls.map((c) => c.path),
    [
      "/v1/conversations/session/coding-commands",
      "/v1/conversations/session/coding-command-request",
      "/v1/conversations/session/coding-tasks/task/observe",
      "/v1/conversations/session/coding-tasks/task/cancel",
    ],
  );
  assert.deepEqual(calls[0].body, {
    connection_id: "connection",
    goal: "Build useful product",
    request_id: "persisted-intent",
  });
  assert.ok(calls.every((c) => c.currentSignal === signal));
});

test("receipt decoder checks message references and conversation binding and strips server extras", () => {
  for (const change of [
    { request_message_id: true },
    { receipt_message_id: 0 },
    { conversation_id: "other" },
    { task: { ...task(), session_id: "other" } },
  ])
    assert.throws(
      () => codingCommand({ ...receipt(), ...change }, "session"),
      TypeError,
    );
  assert.equal(
    Object.hasOwn(
      codingCommand({ ...receipt(), private: "secret" }, "session"),
      "private",
    ),
    false,
  );
});

test("client rejects unsafe identities and mismatched connections without retry", async () => {
  let calls = 0;
  const client = new ConversationCodingClient({
    get: async () => ({}),
    post: async () => {
      calls++;
      return { ...receipt(), task: { ...task(), connection_id: "other" } };
    },
  });
  await assert.rejects(
    client.submit("connection", "Goal", "../session", "intent"),
    TypeError,
  );
  assert.equal(calls, 0);
  await assert.rejects(
    client.submit("connection", "Goal", "session", "intent"),
    TypeError,
  );
  assert.equal(calls, 1);
});

test('withdrawal receipt either seals an absent intent or recovers its admitted command', async () => {
  let existing = false;
  const client = new ConversationCodingClient({ get: async () => ({}), post: async () => ({
    schema_version: 1, conversation_id: 'session', connection_id: 'connection',
    withdrawn: !existing, command: existing ? receipt() : null, message_id: 4
  }) });
  assert.deepEqual(await client.withdraw('connection', 'session', 'intent'), { withdrawn: true, command: null });
  existing = true;
  assert.equal((await client.withdraw('connection', 'session', 'intent')).command.task.task_id, 'task');
});
