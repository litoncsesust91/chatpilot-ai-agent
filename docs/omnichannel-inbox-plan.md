# Omnichannel inbox plan

## Objective

Let a small business connect its Facebook Messenger, Instagram, and WhatsApp business accounts to ChatPilot as separate channel accounts. Staff handle conversations from one inbox; each reply is sent through the same connected account and channel that received it.

## Product principles

- **Better than switching apps:** prioritize fast loading, a unified conversation list, clear unread and delivery states, useful search, and reliable notifications. Measure whether ChatPilot reduces time to find and answer a conversation.
- **Interactive and clear:** make the inbox feel live with immediate message updates, visible channel/account badges, typing or drafting feedback where useful, and clear sent, failed, and retry states. Keep motion subtle and accessible.
- **Simple for both sides:** guide account connection one step at a time; use familiar inbox patterns; show one clear next action; keep AI replies as editable drafts that require human approval.
- **Keep account identity visible:** show which business account and channel a conversation belongs to before the user replies. Never silently switch the sending account.
- **Match only with evidence:** keep conversations separate across channels unless the customer identity is reliably confirmed. Do not merge people based only on similar names.

## Simple user flow

1. The owner opens **Settings > Channels** and chooses Connect for a channel.
2. ChatPilot guides them through the provider's authorization and account selection.
3. The connected account appears with its name and connection status. Repeat for other accounts as needed.
4. New conversations from connected accounts appear in one inbox with channel and account labels.
5. Staff open a conversation, review the history and any AI draft, edit or write a reply, then select **Send**.
6. ChatPilot sends through the conversation's source account and displays success or a clear recovery action if delivery fails.

## Delivery plan

1. **Validate demand:** interview target small businesses about channels used, message volume, current app switching, and the most frustrating parts. Pick a first channel based on actual usage; do not assume all three are equally important.
2. **Design the shared workflow:** define channel/account labels, unified inbox behavior, unread state, search, reply approval, delivery errors, and safe conversation identity handling. Reuse the existing inbox and email channel patterns where they fit.
3. **Build the connection foundation:** support multiple channel accounts per workspace, secure authorization/token storage, connection health, disconnect/reconnect, and tenant isolation. Keep credentials out of logs and client code.
4. **Integrate one channel end to end:** receive messages, create or update conversations idempotently, draft grounded replies, require human approval, send replies, and track delivery status. Test with provider test accounts and consented users.
5. **Pilot and improve:** observe real tasks with a small group of target businesses. Fix setup friction, slow inbox actions, confusing account selection, and delivery recovery before expanding.
6. **Add remaining channels:** implement each as a separate connector using the shared inbox workflow. Respect each provider's current permissions, messaging windows, templates, and review requirements.

## What to measure

- Time from opening ChatPilot to finding the right conversation and sending a reply.
- Time and completion rate for connecting an account without developer help.
- Message arrival and send success rates, duplicate conversations, and time to recover from failures.
- Draft acceptance, edits, and escalation rates; user feedback on usefulness and trust.
- Whether pilot users return to the unified inbox instead of switching back to separate apps.

## Completion criteria

The first channel is ready for broader use when target users can connect it, handle a real or consented test conversation, identify the sending account, approve and deliver a reply, and understand how to recover from a failure without developer help. Pilot evidence should show that the inbox makes their support workflow faster or easier. Add more channels after this workflow is reliable and user feedback supports the expansion.

## Constraints and dependencies

Each provider requires its own business account authorization, webhook setup, permissions, and messaging rules. WhatsApp Embedded Signup requires the applicable Meta partner onboarding (currently documented for Solution Partners, Tech Providers, and Tech Partners); customer billing setup may also be required before messaging works. Verify current platform requirements before implementation. The unified experience belongs in ChatPilot, while sending still occurs through the provider account connected by the business.

## Implementation status

The current implementation adds separate channel-account records, account labels, channel filters, and unread counts in the inbox; the Settings panel exposes non-secret Meta and WhatsApp setup-readiness flags and disables unavailable connect actions; owner-managed connect/disconnect flows; single-use OAuth state; encrypted token storage; signed webhook handling; deduplicated inbound messages; and channel-aware outbound text delivery. Human reply submissions carry a workspace-scoped idempotency key: a replay returns the original message, and reusing the key with different content is rejected. Social postbacks and WhatsApp interactive button/list selections are saved as readable customer messages with provider IDs for deduplication. When Meta includes a customer name or username in a social webhook, ChatPilot uses it; otherwise the inbox keeps the provider ID as a fallback. Text and available media captions are preserved with an attachment summary, but media itself is not rendered yet. The paginated conversation list fetches each latest-message preview in the list query, so database query count does not grow with the number of conversations displayed. It returns 25 conversations per page, reports unread totals across all matches, and preserves an open thread when it is outside the visible page. Composite workspace/status/channel/update indexes support inbox filtering and ordering; a composite message index supports latest-message previews. A Meta account can be active in only one ChatPilot workspace at a time so provider webhooks route to an unambiguous tenant; after disconnecting, the business can connect it to another workspace while the first workspace retains its history. When Facebook login returns multiple Pages, the owner chooses which Pages to subscribe and add; unselected Page tokens expire after 24 hours. Instagram's 1,000-byte text limit is checked before delivery. A daily runnable job refreshes connected Instagram Login tokens within seven days of expiry using a database lease; deployments must schedule it, and expired or revoked tokens still need owner reconnection. Facebook and Instagram customer messages with an ad referral (`source=ADS` and an `ad_id`) receive the documented up-to-seven-day standard reply window, starting from that inbound message; other entry points retain the 24-hour window. Separately, eligible manual replies may use Meta's seven-day Human Agent path when that permission is enabled. WhatsApp uses the customer-scoped business token from Embedded Signup, registers the phone with the business-selected six-digit PIN, and subscribes the messaging account to webhooks. WhatsApp delivery-failure status callbacks update the sent message; callbacks that race ahead of saving the provider message ID are buffered briefly and then reconciled. WhatsApp and AI draft sends remain inside the standard 24-hour window. Inbox updates poll every five seconds while focused, every 15 seconds while visible but unfocused, pause while hidden, and refresh on focus/visibility changes; they are not push-based realtime updates. Background polling does not clear unread state unless the inbox is visible and focused; explicitly opening a conversation also marks it read. See [Meta channel setup](meta-channel-setup.md) for configuration and the [Phase 6 pilot guide](phase-6-pilot-guide.md) for measuring whether the workflow is faster and usable with target businesses. Meta app credentials, webhook/app configuration, Tech Provider onboarding and payment setup, required permission review (including Human Agent where used), production scheduling and real-token verification of the Instagram refresh job, consented live tests, and target-user validation are still required before calling this feature production-ready.
