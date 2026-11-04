import test from "node:test";
import assert from "node:assert/strict";
import { CodingTaskClient, codingTask } from "../packages/client/src/tasks.ts";

const receipt = () => ({
  schema_version: 1,
  task_id: "task",
  connection_id: "connection",
  project_id: "project",
  session_id: "session",
  origin: "jarvis",
  state: "queued",
  phase: "baseline",
  calls: 0,
  steps: 0,
  control: null,
  deadline: 2000,
  proposal_id: null,
  run_id: null,
});

test("task client uses the background service without exposing scope or provider overrides", async () => {
  const calls = [],
    signal = new AbortController().signal;
  const client = new CodingTaskClient({
    get: async (path, s) => {
      calls.push({ path, signal: s });
      return receipt();
    },
    post: async (path, body, s) => {
      calls.push({ path, body, signal: s });
      return path.endsWith("/task-request") ? { task: receipt() } : receipt();
    },
  });
  await client.submit(
    "connection",
    "Build useful internal product",
    "session",
    "stable-id",
    signal,
  );
  await client.task("task", signal);
  await client.lookup("connection", "stable-id", signal);
  await client.cancel("task", signal);
  assert.deepEqual(
    calls.map((call) => call.path),
    [
      "/v1/coding-connections/connection/tasks",
      "/v1/coding-tasks/task",
      "/v1/coding-connections/connection/task-request",
      "/v1/coding-tasks/task/cancel",
    ],
  );
  assert.deepEqual(calls[0].body, {
    goal: "Build useful internal product",
    session_id: "session",
    request_id: "stable-id",
  });
  assert.ok(calls.every((call) => call.signal === signal));
});

test("task decoder rejects contradictory types and strips unvalidated server fields", () => {
  for (const change of [
    { schema_version: 2 },
    { calls: true },
    { steps: -1 },
    { deadline: Infinity },
    { origin: "worker" },
    { control: "confirmed" },
    { session_id: "../other" },
    { proposal_id: undefined },
    { state: "" },
  ]) {
    assert.throws(() => codingTask({ ...receipt(), ...change }), TypeError);
  }
  const value = codingTask({
    ...receipt(),
    private_server_field: "must not reach UI",
  });
  assert.equal(Object.hasOwn(value, "private_server_field"), false);
});

test("cancellation request is preserved as pending rather than invented completion", async () => {
  const client = new CodingTaskClient({
    get: async () => receipt(),
    post: async () => ({ ...receipt(), state: "running", control: "cancel" }),
  });
  const value = await client.cancel("task");
  assert.equal(value.state, "running");
  assert.equal(value.control, "cancel");
});

test("request validation and lookup are bounded and do not retry errors", async () => {
  let calls = 0;
  const client = new CodingTaskClient({
    get: async () => {
      calls++;
      throw Error("offline");
    },
    post: async () => {
      calls++;
      return { task: null };
    },
  });
  await assert.rejects(
    client.submit("../outside", "goal", "session", "request"),
    TypeError,
  );
  await assert.rejects(
    client.submit("connection", "", "session", "request"),
    TypeError,
  );
  assert.equal(calls, 0);
  await assert.rejects(client.task("task"), /offline/);
  assert.equal(calls, 1);
  assert.equal(await client.lookup("connection", "request"), null);
});

test("responses stay bound to the selected task, connection and session", async () => {
  const client = new CodingTaskClient({
    get: async () => ({ ...receipt(), task_id: "another" }),
    post: async (path) =>
      path.endsWith("/task-request")
        ? { task: { ...receipt(), connection_id: "other" } }
        : { ...receipt(), session_id: "other", task_id: "another" },
  });
  await assert.rejects(
    client.submit("connection", "goal", "session", "request"),
    TypeError,
  );
  await assert.rejects(client.task("task"), TypeError);
  await assert.rejects(client.lookup("connection", "request"), TypeError);
  await assert.rejects(client.cancel("task"), TypeError);
});

test('task observations validate timing and expose safe recovery guidance',()=>{
 const diagnostics={observed_at:1000,last_progress_at:800,next_due:999,runner_state:'stale',runner_age_seconds:300};
 const parsed=codingTask({...receipt(),diagnostics});assert.deepEqual(parsed.diagnostics,diagnostics);
 for(const bad of [{...diagnostics,runner_state:'alive'},{...diagnostics,observed_at:NaN},{...diagnostics,runner_age_seconds:-1}])assert.throws(()=>codingTask({...receipt(),diagnostics:bad}));
 assert.equal(codingTask(receipt()).diagnostics,undefined);
});
