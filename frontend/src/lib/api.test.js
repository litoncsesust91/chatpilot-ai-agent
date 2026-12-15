import assert from "node:assert/strict";
import { afterEach, test } from "node:test";

import { api, ApiError } from "./api.ts";

const originalFetch = globalThis.fetch;
const originalDocument = Object.getOwnPropertyDescriptor(globalThis, "document");

afterEach(() => {
  globalThis.fetch = originalFetch;
  if (originalDocument) {
    Object.defineProperty(globalThis, "document", originalDocument);
  } else {
    delete globalThis.document;
  }
});

test("maps a structured API error and sends CSRF and credentials", async () => {
  let request;
  Object.defineProperty(globalThis, "document", {
    configurable: true,
    value: { cookie: "chatpilot_csrf=token%20value" },
  });
  globalThis.fetch = async (input, init) => {
    request = { input, init };
    return Response.json(
      { error: { code: "draft_limit_reached", message: "Upgrade to continue." } },
      { status: 402 },
    );
  };

  await assert.rejects(api("/api/conversations", { method: "POST", body: "{}" }), (error) => {
    assert.ok(error instanceof ApiError);
    assert.equal(error.status, 402);
    assert.equal(error.code, "draft_limit_reached");
    assert.equal(error.message, "Upgrade to continue.");
    return true;
  });
  assert.equal(request.input, "/api/conversations");
  assert.equal(request.init.credentials, "include");
  assert.equal(new Headers(request.init.headers).get("X-CSRF-Token"), "token value");
});

test("uses a safe fallback when an error response is not JSON", async () => {
  globalThis.fetch = async () => new Response("upstream failure", { status: 502 });

  await assert.rejects(api("/api/health"), (error) => {
    assert.ok(error instanceof ApiError);
    assert.equal(error.status, 502);
    assert.equal(error.code, "request_error");
    assert.equal(error.message, "The request could not be completed.");
    return true;
  });
});

test("returns undefined for no-content success responses", async () => {
  globalThis.fetch = async () => new Response(null, { status: 204 });

  assert.equal(await api("/api/messages/1/feedback"), undefined);
});
