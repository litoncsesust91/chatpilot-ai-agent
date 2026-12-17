# Provisional email channel setup

Email is the first implementation assumption because the product plan names support email as a likely first workflow. It is not a validated channel choice; replace it if target-user interviews point elsewhere.

## Operator setup

1. Create a Resend account and configure a receiving domain. Set its MX records so Resend can receive messages sent to the generated workspace addresses.
2. Verify a sending domain and choose a sender address on that domain.
3. Create a Resend webhook at `https://<chatpilot-host>/api/webhooks/resend` for the `email.received` event. Put its signing secret in `RESEND_WEBHOOK_SECRET`.
4. Set `RESEND_API_KEY`, `RESEND_FROM_ADDRESS`, and `EMAIL_INBOUND_DOMAIN` in the server environment. Never expose these values in frontend variables or logs.

## Password recovery

Password recovery is disabled by default. A deployment administrator can enable it in the server environment with `PASSWORD_RESET_ENABLED=true` and configure link expiry with `PASSWORD_RESET_TOKEN_TTL_MINUTES` (5 to 1,440 minutes; default 30). Set `RESEND_API_KEY`, `RESEND_FROM_ADDRESS`, and `APP_BASE_URL` to a verified Resend sender and the public app URL. Recovery is available only when both the setting and email credentials are ready. Reset links are single-use, and completing a reset revokes all active sessions. Set `PASSWORD_RESET_ENABLED=false` to disable user initiated recovery; users then need administrator assistance.
5. Restart the app, sign in as the workspace owner, and choose **Create forwarding address** in Settings. Configure the merchant's existing support mailbox to forward messages to that address.
6. Send a consented test email. The Settings page shows when the first message arrives. In the Inbox, create a grounded draft, edit it, and approve delivery. Replies use the workspace forwarding address as `Reply-To` so customer responses route back into the same workspace.

Resend's inbound webhook contains message metadata; ChatPilot fetches the body from the Receiving API only after verifying the raw-body Svix signature. Blocking provider fetch and event persistence run in a worker thread so the async webhook handler does not block the app event loop. Webhook event IDs are stored uniquely to prevent duplicate conversations. Outbound messages use a stable Resend idempotency key; retryable network errors, rate limits, server errors, and concurrent-key responses get bounded retries with backoff. Delivery is not retried after 23 hours because the provider's email idempotency window is 24 hours.

## Data and limitations

- Inbound plaintext is preferred. HTML-only email is converted to text with script/style contents discarded. Provider responses larger than 5 MB are rejected and recorded without importing the message. Attachments are not downloaded or processed.
- Customer name, email address, subject, message text, and provider message IDs are stored in the workspace database. They are not written to application logs.
- If AI drafting is enabled, the conversation text is sent to the configured AI provider. The workspace owner should use only consented test messages until the user-facing privacy notice, data-processing terms, retention policy, and target-user workflow have been reviewed.
- Outbound email uses the platform's configured sender address. Production use needs a verified sender domain and clear product branding; per-customer sending domains are not implemented.
- A provider failure remains visible as queued or failed. Queued delivery can be retried from the conversation. After eight attempts or the 23-hour retry window, an operator must reconcile provider status before sending again.

This setup has automated tests for signature rejection and replay, event deduplication, tenant routing, thread matching, delivery retry idempotency, and provider error handling. It has not been verified against a live Resend account.
