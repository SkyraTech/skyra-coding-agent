import test from "node:test";
import assert from "node:assert/strict";

// Mock minimal DOM/sessionStorage environment for Node
globalThis.window = {
  location: { search: "" },
};
const store = new Map();
globalThis.sessionStorage = {
  getItem: (k) => store.get(k) || null,
  setItem: (k, v) => store.set(k, String(v)),
  removeItem: (k) => store.delete(k),
  clear: () => store.clear(),
};

import {
  getApiBase,
  setApiBase,
  getAuthToken,
  setAuthToken,
  getAuthPrincipal,
  setAuthPrincipal,
  ServiceError,
} from "../apps/desktop/src/transport.ts";

test("client bridge stores API base in sessionStorage", () => {
  sessionStorage.clear();
  assert.equal(getApiBase(), "http://127.0.0.1:8000");
  setApiBase("http://127.0.0.1:9090/");
  assert.equal(getApiBase(), "http://127.0.0.1:9090");
});

test("client bridge isolates session tokens in memory and sessionStorage", () => {
  sessionStorage.clear();
  setAuthToken(null);
  assert.equal(getAuthToken(), null);

  const fakeToken = "a".repeat(64);
  setAuthToken(fakeToken);
  assert.equal(getAuthToken(), fakeToken);
  assert.equal(sessionStorage.getItem("skyra.auth_token"), fakeToken);

  setAuthToken(null);
  assert.equal(getAuthToken(), null);
  assert.equal(sessionStorage.getItem("skyra.auth_token"), null);
});

test("client bridge preserves authenticated principal metadata safely", () => {
  sessionStorage.clear();
  setAuthPrincipal(null);
  assert.equal(getAuthPrincipal(), null);

  const p = { actor: "dev_controller", role: "controller" };
  setAuthPrincipal(p);
  assert.deepEqual(getAuthPrincipal(), p);

  setAuthPrincipal(null);
  assert.equal(getAuthPrincipal(), null);
});

test("client bridge rejects non-loopback untrusted API bases", () => {
  sessionStorage.clear();
  assert.throws(() => {
    setApiBase("https://malicious-external-site.com");
  }, /Rejected: API base must be a trusted loopback origin/);
  assert.equal(getApiBase(), "http://127.0.0.1:8000");
});

test("ServiceError maps HTTP error codes to descriptive developer messages", () => {
  const errUnauth = new ServiceError("unauthenticated");
  assert.match(errUnauth.message, /session token was missing or rejected/i);

  const errForbid = new ServiceError("forbidden");
  assert.match(errForbid.message, /outside the approved connection/i);

  const errConn = new ServiceError("connection_failed");
  assert.match(errConn.message, /coding service is unavailable/i);

  const errConflict = new ServiceError("conflict");
  assert.match(errConflict.message, /State or configuration changed/i);
});
