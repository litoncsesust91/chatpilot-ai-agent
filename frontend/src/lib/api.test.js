import assert from "node:assert/strict";
import { afterEach, test } from "node:test";

import { api, ApiError } from "./api.ts";

const originalFetch = globalThis.fetch;
const originalDocument = Object.getOwnPropertyDescriptor(globalThis, "document");
const originalWindow = Object.getOwnPropertyDescriptor(globalThis, "window");

afterEach(() => {
  globalThis.fetch = originalFetch;
  if (originalDocument) {
    Object.defineProperty(globalThis, "document", originalDocument);
  } else {
    delete globalThis.document;
  }
  if (originalWindow) {
    Object.defineProperty(globalThis, "window", originalWindow);
  } else {
    delete globalThis.window;
  }
});

test("uses a Shopify ID token for embedded requests when browser cookies are unavailable", async () => {
  let request;
  Object.defineProperty(globalThis, "window", {
    configurable: true,
    value: {
      self: {},
      top: {},
      location: { search: "?host=admin-store" },
      shopify: { idToken: async () => "short-lived-shopify-id-token" },
    },
  });
  Object.defineProperty(globalThis, "document", {
    configurable: true,
    value: { cookie: "" },
  });
  globalThis.fetch = async (input, init) => {
    request = { input, init };
    return Response.json({ linked: true });
  };

  assert.deepEqual(await api("/api/shopify/embedded/link", { method: "POST", body: "{}" }), {
    linked: true,
  });
  assert.equal(
    new Headers(request.init.headers).get("Authorization"),
    "Bearer short-lived-shopify-id-token",
  );
});

test("retries an embedded request once when Shopify asks for a refreshed session token", async () => {
  let tokenCalls = 0;
  const authorizationHeaders = [];
  Object.defineProperty(globalThis, "window", {
    configurable: true,
    value: {
      self: {},
      top: {},
      location: { search: "?host=admin-store" },
      shopify: { idToken: async () => `session-token-${++tokenCalls}` },
    },
  });
  Object.defineProperty(globalThis, "document", {
    configurable: true,
    value: { cookie: "" },
  });
  let requests = 0;
  globalThis.fetch = async (_input, init) => {
    requests += 1;
    authorizationHeaders.push(new Headers(init.headers).get("Authorization"));
    if (requests === 1) {
      return Response.json(
        { error: { code: "shopify_session_invalid", message: "Refresh the session." } },
        { status: 401, headers: { "X-Shopify-Retry-Invalid-Session-Request": "1" } },
      );
    }
    return Response.json({ linked: true });
  };

  assert.deepEqual(await api("/api/shopify/embedded/link", { method: "POST", body: "{}" }), {
    linked: true,
  });
  assert.equal(requests, 2);
  assert.deepEqual(authorizationHeaders, ["Bearer session-token-1", "Bearer session-token-2"]);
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
