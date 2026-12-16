import assert from "node:assert/strict";
import test from "node:test";
import { channelStatusSummary } from "./channels.ts";

const now = Date.parse("2026-12-16T00:00:00Z");

test("summarizes connected and reconnect-required accounts separately", () => {
  assert.equal(channelStatusSummary([
    { status: "connected", connected_at: "2026-12-15T23:00:00Z" },
    { status: "reauth_required", connected_at: "2026-12-15T22:00:00Z" },
  ], now), "1 connected · 1 reconnect required");
});

test("explains pending Page selection and a stalled connection", () => {
  assert.equal(channelStatusSummary([
    { status: "pending_selection", connected_at: "2026-12-15T23:00:00Z" },
    { status: "connecting", connected_at: "2026-12-15T23:57:00Z" },
  ], now), "1 Page to choose · 1 connection to resume");
});

test("shows an empty state when there are no active channel accounts", () => {
  assert.equal(channelStatusSummary([]), "Not connected");
});
