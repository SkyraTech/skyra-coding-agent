import test from "node:test";
import assert from "node:assert/strict";
import { CodingClient } from "../packages/client/src/index.ts";

test("independent client routes project and session reads through one injected transport", async () => {
  const calls = [];
  const client = new CodingClient({
    get: async (path, signal) => {
      calls.push({ path, signal });
      return { source: "fixture" };
    },
  });
  const signal = new AbortController().signal;
  await client.projects(signal);
  await client.project("project-1", signal);
  await client.jobs("project-1", signal);
  await client.messages("session-2", signal);
  await client.codingHistory("session-2", signal);
  assert.deepEqual(
    calls.map((call) => call.path),
    [
      "/v1/projects",
      "/v1/projects/project-1/dashboard",
      "/v1/projects/project-1/build-jobs",
      "/v1/conversations/session-2/messages",
      "/v1/conversations/session-2/coding-history",
    ],
  );
  assert.ok(calls.every((call) => call.signal === signal));
});

test("resource identifiers cannot inject paths, query arguments or host names", () => {
  const client = new CodingClient({
    get: () => {
      throw Error("Transport must not be reached");
    },
  });
  for (const id of [
    "",
    "../other",
    "http://example.test",
    "a?limit=200",
    "a#b",
    "a/b",
    "a\nb",
    "a".repeat(65),
    null,
  ]) {
    for (const operation of ["project", "jobs", "messages", "codingHistory"]) {
      assert.throws(() => client[operation](id), TypeError);
    }
  }
});

test("transport failures propagate without retry or credential-bearing error replacement", async () => {
  let calls = 0;
  const failure = new Error("Controlled transport failure");
  const client = new CodingClient({
    get: async () => {
      calls++;
      throw failure;
    },
  });
  await assert.rejects(client.projects(), (error) => error === failure);
  assert.equal(calls, 1);
});
