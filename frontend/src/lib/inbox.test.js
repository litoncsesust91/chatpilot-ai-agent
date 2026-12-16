import assert from "node:assert/strict";
import test from "node:test";
import {
  deliveryErrorText,
  deliveryNotice,
  inboxRefreshDelay,
  shouldMarkConversationRead,
} from "./inbox.ts";

test("marks unread messages read only while the inbox is visible and focused", () => {
  assert.equal(shouldMarkConversationRead(1, true, true), true);
  assert.equal(shouldMarkConversationRead(1, true, false), false);
  assert.equal(shouldMarkConversationRead(1, false, true), false);
  assert.equal(shouldMarkConversationRead(0, true, true), false);
});

test("refreshes quickly while focused and pauses when the inbox is hidden", () => {
  assert.equal(inboxRefreshDelay(true, true), 5_000);
  assert.equal(inboxRefreshDelay(true, false), 15_000);
  assert.equal(inboxRefreshDelay(false, false), null);
});

test("shows the actual delivery state instead of labeling failures as queued", () => {
  assert.equal(deliveryNotice("sent", "sent", "queued", "failed"), "sent");
  assert.equal(deliveryNotice("queued", "sent", "queued", "failed"), "queued");
  assert.equal(deliveryNotice("failed", "sent", "queued", "failed"), "failed");
  assert.match(deliveryNotice("unknown", "sent", "queued", "failed"), /unavailable/);
});

test("gives a safe recovery step for ambiguous and retryable delivery errors", () => {
  assert.match(deliveryErrorText("delivery_unknown"), /Check the channel conversation/);
  assert.match(deliveryErrorText("meta_connect_failed"), /retry this reply safely/);
  assert.match(deliveryErrorText("meta_thread_control_required"), /Meta Conversation Routing/);
  assert.match(deliveryErrorText("email_provider_unavailable"), /Retry this reply/);
  assert.match(deliveryErrorText("delivery_retry_window_expired"), /safe retry window/);
  assert.match(deliveryErrorText("unexpected_provider_code"), /account connection/);
});
