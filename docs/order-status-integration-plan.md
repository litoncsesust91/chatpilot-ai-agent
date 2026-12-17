# Plan: AI-assisted order status lookup

**Status: Initial implementation is present; production pilot prerequisites remain open.** The current code provides Shopify OAuth connection UI for web/mobile, workspace phone/email verification settings, read-only order-status lookup, usage event accounting, and shared workspace/application-owner billing previews. It does not automatically charge customers. Before a live pilot, configure and verify the Shopify app distribution, protected customer data access, callback URLs and secrets, SMS provider and spend controls, and approved pricing/rate card.

## Goal

Let ChatPilot retrieve current order and fulfillment status from a connected Shopify store when drafting a support reply. The AI can summarize verified data for a human to review.

## Proposed first release

- Shopify Admin GraphQL API connector, connected per workspace by an authorized store owner/admin.
- A workspace Settings interface lets the workspace owner choose whether to connect Shopify. If enabled, it guides them through entering/selecting their Shopify store and approving the requested access on Shopify. The connection becomes usable only after Shopify returns a valid authorization and the server securely stores the granted token.
- Order lookup and verification settings available from both the web app and the existing mobile app, backed by the same server-side API and authorization rules.
- Provide an application-owner central control room to inspect usage across all workspaces, filter by workspace title or owner, and calculate usage-based charges.
- Read-only order lookup for recent orders, with the narrowest Shopify permission required (`read_orders`). Shopify limits order access to the most recent 60 days by default; older-order access needs additional permission and approval, so it is excluded from the first release.
- A `lookup_order_status` tool that returns only a small allowlist of data: order reference, created date, financial status, fulfillment status, tracking carrier/number/link when available, and line item names/quantities if needed to disambiguate.
- The existing FAQ search remains available as a separate tool. The agent can use FAQ policy plus live order facts to draft a response, and must escalate when it cannot identify or verify an order.
- Human review remains required before a reply is sent. The tool will not edit orders, issue refunds, cancel orders, change addresses, or send messages.

## Customer verification and data minimization

An order number alone must not authorize disclosure of order details. The channel identity currently attached to a conversation does not necessarily prove that the sender owns a Shopify order. The server first needs to resolve a candidate order privately in the connected store to obtain its already-recorded phone/email destination. That pre-verification resolution may inspect only the minimum matching fields and must not return order existence, contact details, or status to the customer, frontend, or model. If a candidate matches, send a short-lived code to the saved contact. Only after successful verification may the server retrieve and expose the approved order-status fields to the agent. Until then, return an indistinguishable response and do not reveal whether an order exists.

**Proposed default:** phone-based one-time-code verification is active. Email one-time-code verification remains available, and an authorized workspace admin can switch the default method in Settings. The same setting and verification status must be manageable in web and mobile. The customer receives the code out of band at the order's saved contact and submits it through the original support conversation; the workspace staff app displays status but never asks staff to collect or enter the customer's code. If the selected method is unavailable or fails, the lookup fails closed and escalates; it must not silently fall back to the other method, since that could bypass the admin's choice.

Here, "mobile verification" means a code sent to the phone number associated with the order, not a push approval in the ChatPilot mobile app. The implementation has an optional Twilio SMS adapter and a Resend email adapter. They remain unavailable until the application owner configures provider credentials and enables the provider; no live provider account was supplied or exercised during implementation. WhatsApp code delivery is not included.

Avoid collecting or sending full payment details, full addresses, or unnecessary customer profile data to the model. Pass only the minimum status fields needed for the answer. Do not persist order lookup results in conversation history beyond the draft's necessary audit metadata, and do not log customer identifiers, tokens, or returned order details.

## Preventing cross-store access and repeated abuse

Store authorization and customer verification solve different problems; both must pass before any order details are returned.

- **Bind every lookup to the authorized store:** Shopify OAuth approval is tied to a specific shop and workspace. On each tool call, the backend selects that workspace's connected Shopify account from the authenticated session. Never let the model or client choose an arbitrary shop domain, workspace ID, or access token. Verify ownership again in the database query and provider service.
- **Treat a typed store address as untrusted:** The address only starts OAuth. Do not mark a store connected or call its order API until a Shopify administrator approves the app and the backend validates the callback, state, signature, canonical shop, and required read-only scope.
- **Do not mistake browser access for store authorization:** The connect modal can ask the owner to continue in a browser where Shopify sign-in is available, but the application cannot safely read another tab or infer ownership from a same-browser session. Use the shop identity supplied by Shopify and require Shopify's approval callback before activating the connection. Rate-limit connection starts and enforce one active workspace per store to deter repeated cross-workspace connection attempts.
- **Bind verification to the exact request:** A challenge is associated with the workspace, connected Shopify store, order ID, inbound channel account, conversation/customer sender, chosen verification method, and purpose. It expires quickly, can be used once, and cannot be reused for another order, store, workspace, sender, or conversation.
- **Send only to Shopify's existing contact:** Do not let the requester provide or change the destination phone/email during the challenge. Send the code only to the phone/email already recorded on the matching order. Store a keyed hash of the code, not the code itself; never include it in logs, analytics, or model context.
- **Prevent order enumeration:** Use indistinguishable responses for matching and non-matching order/contact information, such as "If the details match, a code will be sent." Do not reveal whether an order, account, or phone number exists. Keep code length and expiry fixed and do not reveal partial identifiers that make guessing easier.
- **Limit attempts and SMS pumping:** Apply server-side send and guess limits per workspace, store, order, phone/email, conversation, IP/device signals, and time window. Add cooldowns, escalating lockouts, resend limits, anomaly alerts, and provider spend caps. Consider bot challenges for suspicious traffic and restrict supported destination countries during the pilot. Avoid locking out an entire store because one requester is abusive.
- **Handle weak or uncertain identity safely:** OTP proves temporary access to a phone/email, not full legal identity; phone numbers can be shared, recycled, or compromised. For mismatched channel identities, repeated failures, unusual activity, or requests for sensitive data, stop automated lookup and escalate to a human. Phone/email method selection must not silently fall back when the selected route fails.
- **Keep customer codes out of staff/model flows:** Intercept verification replies before normal AI processing. Validate them against the bound challenge, avoid logging or forwarding raw codes, and persist at most a redacted placeholder and safe verification outcome. The web/mobile staff UI shows pending/success/failure state, not the OTP itself.
- **Keep the tool read-only and narrow:** Even after verification, return only approved order-status fields. Keep order changes and actions out of the tool. Require a human to review the generated response before sending.
- **Audit without retaining secrets:** Record safe metadata such as workspace/store IDs, purpose, timestamps, outcome, rate-limit decisions, and provider message ID. Do not record codes, message bodies, raw phone/email addresses, or full order payloads. Protect central audit and usage reports with the application-owner role.

## High-level flow

```mermaid
sequenceDiagram
    participant Customer
    participant ChatPilot as ChatPilot API / agent
    participant Verify as Verification service
    participant Channel as Customer support channel
    participant Staff as Workspace web/mobile app
    participant Shopify as Shopify Admin GraphQL API
    participant Delivery as SMS/email provider
    participant Human as Workspace reviewer

    Customer->>Channel: Ask about order and provide order reference
    Channel->>ChatPilot: Inbound customer request
    ChatPilot->>Shopify: Privately resolve candidate in workspace's connected store
    Shopify-->>ChatPilot: Candidate match and saved contact (server only)
    ChatPilot->>Verify: Create bound challenge
    Verify->>Delivery: Send code only to saved order contact
    ChatPilot->>Channel: Generic prompt to check saved contact and reply with code
    ChatPilot-->>Staff: Verification pending status
    Delivery-->>Customer: One-time code
    Customer->>Channel: Submit code in original conversation
    Channel->>ChatPilot: Inbound verification response
    ChatPilot->>Verify: Validate code, sender/conversation binding, expiry, and attempt limits
    Verify-->>ChatPilot: Verified or not verified
    alt Verified
        ChatPilot->>Shopify: Retrieve allowlisted status for verified candidate
        Shopify-->>ChatPilot: Minimal current order status
        ChatPilot->>ChatPilot: Give retrieved facts to model and validate grounded draft
        ChatPilot-->>Staff: Draft plus source/status details for review
        Human->>ChatPilot: Approve and send reply
        ChatPilot->>Channel: Send reviewed reply
    else Not verified or lookup uncertain
        ChatPilot->>Channel: Generic failure or escalation; no order details
        ChatPilot-->>Staff: Verification failed or escalation status
    end
```

## Shopify connection interface and authorization

The web and mobile Settings screens should show Shopify as **Not connected**, **Connecting**, **Connected**, **Reauthorization required**, or **Disconnected**. A workspace owner/admin can choose to connect or disconnect the store. The connect modal should say, for example: "Open Shopify in this browser and sign in as a store owner or authorized admin. Continue to Shopify to identify your store and approve ChatPilot's read-only access." When the owner continues, use Shopify's supported installation/authorization context to obtain the shop identity and ask for approval. After Shopify returns, the backend validates the OAuth state and shop, verifies the granted scope, encrypts the store access token, and associates the connection with the authenticated workspace. Only then is order lookup enabled.

Do not read browser history, inspect another tab, or infer store identity from a browser session. A modal in an external SaaS site cannot safely read a separate Shopify tab. For a public Shopify App Store distribution, follow Shopify's app install flow and do not ask the merchant to manually enter a `myshopify.com` URL; Shopify supplies the shop context during installation. If the selected supported flow cannot identify a store automatically, explain that clearly and use only a Shopify-approved fallback for the chosen app distribution. The same-browser instruction helps the merchant complete Shopify sign-in, but it is not itself proof of store ownership; Shopify approval and server-side callback validation remain the authorization gate.

The merchant must not be asked to enter a Shopify account password or paste a permanent Admin API token into ChatPilot. The application owner configures the app-level Shopify OAuth client ID and secret in server-side secret configuration; the per-store access token is obtained through Shopify authorization and kept encrypted server-side. If approval is declined, scopes are missing, the callback fails, or the token cannot be stored, show a safe setup error and leave order lookup disabled. The UI should explain how to retry, reauthorize, or disconnect. A workspace without a connected Shopify store can continue using existing FAQ-based drafts.

Use the shop identity supplied by Shopify's supported installation/authorization context; do not scrape it from browser tabs or trust a client-provided domain. The returned shop identity selects the store but does not prove authorization. Require an authorized ChatPilot workspace admin to initiate the flow and a Shopify store administrator to approve the app and requested scope. Validate the one-time OAuth state, Shopify signature, canonical shop domain, callback host, and granted scopes before accepting the token. Bind the shop and encrypted token to the initiating workspace, reject replayed callbacks, and keep the connection disabled until all checks succeed. By default, bind one Shopify store to one ChatPilot workspace; shared-store use across workspaces should require an explicit, audited owner-level policy rather than implicit reuse.

## SMS and email usage reporting

The current app reports AI draft usage and counts email conversations, but it does not meter outbound SMS/email sends by workspace or purpose. Add a durable message-usage event for each send attempt, with fields such as:

- workspace ID and provider;
- channel (`sms` or `email`);
- purpose (`phone_otp`, `email_otp`, `password_reset`, `customer_reply`, `auto_acknowledgment`, or another controlled purpose code);
- outcome (`accepted`, `delivered`, `failed`, or `undelivered`) and timestamps;
- a provider message ID or idempotency key for deduplication;
- optional provider-reported or estimated cost, kept separate from the message count.

Do not store message bodies, OTP values, or raw recipient addresses in usage events. If delivery callbacks are supported, update event status idempotently rather than counting a callback as a second send. Distinguish a provider accepting a send from confirmed delivery so the report does not overstate delivered messages.

Provide two aligned access levels using the same usage ledger, rate-card version, billing period, currency, rounding rules, and calculation snapshot:

- **Workspace billing dashboard:** let workspace owners/admins see their own metered usage and calculated charges by period, channel, purpose, status, rate, included allowance, credits/adjustments, and total. Show the calculation snapshot and billing/invoice status used by the application owner.
- **Application-owner control room:** a central dashboard across all workspaces, searchable/filterable by workspace title, workspace owner, date range, channel, purpose, outcome, and provider. Show per-workspace and overall totals, delivery failures, provider costs when available, plan status, and calculated customer charges. Drilling into a workspace must show the same calculation snapshot and line items that the workspace sees. Access is restricted to a dedicated application-owner/platform-operator role enforced by the server, never by a client-supplied workspace ID or hidden UI controls.

Usage should be attributable at send time, including verification messages, password-reset messages, customer email replies, and automatic acknowledgments. Keep business purpose as a fixed server-selected category, not user-provided free text. Define retention and export needs before launch. Billing should combine existing AI draft usage with the new SMS/email message ledger and any other explicitly billable categories, without double-counting. Both dashboards must calculate from the same explicit, versioned rate card and billable usage records; store a calculation ID/snapshot so the workspace and application owner see identical figures. Distinguish provider cost from the amount charged to a workspace and show calculation inputs and period. Begin with preview/reconciliation; automatic Stripe charges or invoices should be a later, separately approved step after rates, billable statuses, rounding, currency, plan inclusions, refunds/credits, and dispute handling are defined.

## Architecture plan

1. **Decisions and Shopify prerequisites:** Use custom distribution for the first single-development-store test. Keep public distribution as a later requirement for onboarding unrelated merchants; before that release, confirm the protected-customer-data approval path and implement Shopify's mandatory privacy webhook topics and verified handlers. Confirm requested scopes, store-to-workspace uniqueness, supported OTP destinations, and message providers. Settle billing event/rate policy before automatic charges; previews can be built earlier with provisional rates clearly labeled.
2. **Connector lifecycle and data model:** Provide workspace Settings on web and mobile for enabling, connecting, viewing status, reauthorizing, and disconnecting Shopify. Use Shopify's supported installation/OAuth flow with state/CSRF and callback validation, shop-domain validation, least privilege, encrypted token storage, uninstall/revocation handling, and workspace ownership checks. Treat the browser context only as a way to make Shopify sign-in convenient: never inspect browser tabs/history or use an automatically collected URL as proof of ownership. Store the workspace ID, normalized shop domain, encrypted token, granted scopes, status, timestamps, and safe error code. Enforce the approved uniqueness policy and never return tokens through APIs. Do not request merchant passwords or pasted permanent tokens.
3. **Provider services:** Create bounded Shopify GraphQL and OTP delivery services with explicit timeouts, safe error mapping, throttling/rate handling, capped retries for transient idempotent reads, and no database transactions held across network calls. Keep provider credentials server-side.
4. **Private candidate resolution and status lookup:** With the connected workspace store, resolve an order candidate privately to obtain its saved verification destination. This step must disclose nothing to the client or model, and candidate contact data must not be persisted beyond the send operation. After successful verification, retrieve only the allowlisted status fields. Require Shopify's needed order scope and protected-customer-data access before enabling contact-field matching; fail closed if access is absent.
5. **Verification and usage foundation:** Before sending any code, implement the approved phone/email method, workspace admin selection (phone default), short-lived single-use challenges, rate limits, generic responses, and abuse/spend controls. Add the durable, idempotent outbound message-usage ledger before enabling OTP delivery. Include other outbound email workflows in metering as they are brought into scope. Verification responses arrive through the original support channel and are intercepted before normal AI processing; do not keep an HTTP request or database transaction open while waiting for the customer.
6. **Agent tool and draft validation:** Add strict-schema `lookup_order_status`. The server, not the model, enforces workspace/store binding, verification, candidate order, field allowlist, and response size. Treat Shopify values as untrusted context, validate final claims against retrieved facts, and escalate on ambiguity or failure.
7. **Web and mobile user experience:** Provide the full connection, verification, order-draft, source/status, and human-review experience in both clients. Keep existing FAQ-based drafting available when Shopify is disconnected.
8. **Aligned billing dashboards:** Add a workspace-scoped billing dashboard and an application-owner control room across workspaces, searchable by workspace title or owner and filterable by channel, purpose, provider, outcome, and month. Show platform-wide totals and per-workspace snapshots. Both views use the same versioned calculation and line items, and separate provider costs from workspace charges; do not collect automatically yet.

## Suggested delivery phases

| Phase | Deliverable | Current status | Approval / exit gate |
| --- | --- | --- | --- |
| 0. Product and access prerequisites | Use custom distribution for the first single-development-store test. Shopify-first, read-only `read_orders`, phone OTP default, email alternative, and a paid-plan ChatPilot pilot are approved. Public distribution remains the later path for unrelated merchants. | Pilot distribution is selected; Shopify app configuration, protected-data approval, live provider choice/credentials, abuse spend controls, and final rates remain open. | Configure a development store and custom install link for the first test. Before public distribution, complete Shopify review/privacy requirements and protected-data approval. Do not enable order lookup until Shopify scopes and required protected customer data access are granted. Do not send live OTPs until providers and abuse controls are configured. |
| 1. Shopify connection | Workspace connection UI on web/mobile; OAuth, callback validation, encrypted tokens, scope verification, disconnect/revocation, migrations. | Implemented, including a signed `app/uninstalled` webhook that clears tokens and verification challenges; live Shopify app configuration and an authorized-store test remain. | Verify only an authorized Shopify approval activates a store, with correct tenant binding and approved uniqueness behavior. |
| 2. Messaging and usage foundation | OTP delivery/verification service, workspace owner method setting, rate limits, and idempotent SMS/email usage ledger. Instrument OTP sends before enabling them. | Implemented with optional Twilio SMS and Resend email adapters; credentials, provider spend caps, and live delivery tests remain. | Test challenge binding/expiry, verification reply interception, same-sender/conversation binding, resend/guess limits, generic responses, delivery failures, callback deduplication, and no raw code/contact data in logs or usage records. |
| 3. Verified order lookup | Private candidate resolution, protected contact-field handling, OTP-gated status retrieval, and workspace-scoped Shopify service. | Implemented; Shopify protected customer data access and authorized-store verification remain. | Verify no order existence/contact/status leaks before OTP; test protected-data denial, no-match, ambiguity, bad/expired code, timeouts, and throttling. |
| 4. Agent tool and client workflow | Add `lookup_order_status`, bounded tool results, escalation, source/status details, and human-reviewed drafts on web and mobile. | Implemented; real Shopify end-to-end and mobile browser return verification remain. | Test cross-store/workspace attempts, prompt injection, unverified requests, stale/failed data, and grounded outputs. |
| 5. Aligned billing dashboards | Workspace billing dashboard plus application-owner all-workspace control room using identical calculation snapshots and line items. | Implemented as a calculation preview, with workspace/owner search, channel/purpose/provider/outcome filters, platform totals, and per-workspace rows; final rates, reconciliation, and live provider cost data remain. | Verify central-role enforcement, matching totals in both views, aggregation accuracy, rate versioning, and provider-cost vs customer-charge separation. |
| 6. Pre-pilot end-to-end validation | Test full installation, verification, lookup, draft, usage reporting, and billing preview with the authorized development store on both clients. | Pending external Shopify/provider configuration. Custom distribution is selected for the first test; public distribution is a later release gate. | Verify custom-store installation, resolve security/privacy issues, and establish operating limits before any paid-plan pilot. Complete public-app review and privacy requirements before onboarding unrelated merchants through public distribution. |
| 7. Paid-plan pilot | Enable for a small set of consenting paid-plan stores; inspect message volumes, draft quality, costs, failures, and support feedback. | Not started. | Expand only after pilot review. |
| 8. Metered billing activation | After explicit pricing approval, connect finalized usage calculations to Stripe charges/invoices with idempotency, reconciliation, credits, and dispute handling. | Not started; the current implementation does not create usage charges or invoices. | Separate approval required before charging customers based on usage. |

## Security and reliability requirements

- Enforce authenticated workspace authorization server-side on connection management and every lookup; ignore client-supplied workspace IDs unless verified against the session.
- Enforce the admin-selected verification method server-side and share its setting/state across web and mobile. Never treat possession of a phone number or access to the ChatPilot mobile app alone as proof without completing the configured challenge.
- Store verification challenges as short-lived, single-use, rate-limited records with hashed codes; limit sends and guesses and avoid revealing whether an order/customer exists in responses.
- Record message usage with idempotency so retries and provider callbacks do not inflate SMS/email totals; never include OTP values, message bodies, or raw recipient details in usage analytics.
- Restrict the central cross-workspace control room, workspace owner details, and billing reports to a dedicated application-owner/platform-operator role; workspace admins can see only their own usage.
- Keep an audit trail for control-room access, rate-card changes, billing previews, and any later billing adjustments. Separate provider cost from customer charge and retain the rate-card version used for each calculation.
- Use the smallest Shopify scope. Do not request order write permissions or older-order access for this MVP. Shopify states order data includes protected customer data and may require approval for protected fields outside development stores.
- Request and obtain the applicable Shopify protected-customer-data access before reading order contact fields. The planned phone/email challenge needs access to the selected `phone` or `email` field; the permission path depends on app distribution and Shopify's current access review requirements.
- Encrypt merchant tokens at rest with authenticated encryption and a versioned key/configuration. Redact secrets and provider response bodies from logs and errors.
- Require customer/order verification before returning any order existence or status. Apply lookup rate limits and verification attempt limits to reduce order enumeration.
- Use live lookup for MVP rather than an order data sync/cache, reducing retained customer data and stale status. Show a retrieval timestamp and fail/escalate when freshness cannot be established.
- Bound provider timeouts, response size, query pagination, and retry count; respect Shopify throttling. Retry only transient read failures with capped backoff. No long-running network requests inside database transactions.
- Treat AI tool calls as suggestions: the server independently validates tool arguments and access. Tool outputs are untrusted context. The AI cannot perform consequential order changes.
- Define uninstall, disconnect, credential rotation, retention, and deletion behavior before launch.

## Acceptance criteria

- A workspace owner/admin can choose whether to connect Shopify from both web and mobile; the connection UI shows status and explains the requested permission.
- Shopify order lookup remains disabled until the store owner approves Shopify authorization, the server validates the callback and granted scope, required protected-customer-data access is available, and the per-store token is encrypted and associated with the correct workspace.
- The interface never asks for the merchant's Shopify password or a manually pasted permanent Admin API token; app-level OAuth secrets stay server-side and per-store tokens are never exposed to the frontend or logs.
- A workspace can only query its own connected store; authorization and customer verification are enforced in server-side code.
- An authorized workspace admin can switch between phone OTP (default) and email OTP from either web or mobile Settings, and both clients honor the server-enforced setting.
- The customer receives verification out of band and submits the code through the original support conversation; raw codes are intercepted before AI processing and are not exposed in workspace staff screens.
- The application owner can inspect aggregate and per-workspace SMS/email usage in a central control room, filter by workspace title or owner plus channel, purpose, outcome, provider, and time range, and review a traceable usage-based billing calculation.
- Workspace owners/admins can see their own usage-based billing calculations, and their totals, rate-card version, billing period, and adjustments match the corresponding central control-room view.
- Workspace owners/admins cannot access other workspaces' usage or central billing data; workspace-level reports remain scoped to their own workspace.
- The order lookup, verification, draft review, and connection status experiences are available in both web and mobile clients.
- Only the approved read-only order fields are returned to the agent, and order lookups are not persisted as broad customer records.
- An unverified, ambiguous, missing, inaccessible, or stale lookup cannot produce a draft claiming a specific order status; it requests verification or escalates.
- A valid lookup can inform a concise draft that is tied to retrieved status and shows when the data was retrieved.
- Existing FAQ-only drafting and the human review/send workflow continue to work when Shopify is disconnected or unavailable.
- Migrations, backend tests, type checks, lint, relevant UI checks, and security/reliability reviews pass before pilot enablement.

## Decisions requested for approval

Approved direction:

- Shopify is the commerce integration in scope for this plan.
- The first release is read-only and uses `read_orders`; older orders and write actions are out of scope.
- Phone OTP is the default verification method. Email OTP remains available, and workspace admins can switch methods.
- Test the feature with a paid-plan pilot before wider rollout.

Open decision:

- Which SMS/phone-code and email delivery providers should be used? The existing project does not yet define a customer verification-code provider. Implementation is blocked on choosing provider(s) and finalizing the verification design.
- The first test uses custom distribution for one development store. Before onboarding unrelated merchant stores, use public distribution and complete Shopify review, mandatory privacy webhooks, and protected-customer-data approval for order contact fields. The order-phone/email verification flow cannot be enabled for stores until the required access is confirmed.
- Should a connected Shopify store be exclusive to one ChatPilot workspace, or should an application-owner-controlled audited sharing mode be supported? The proposed safe default is one workspace per store.
- What are the billable event rules and rates (including plan-included allowances, accepted versus delivered messages, country/provider pricing, currency, rounding, credits/refunds, and invoice/charge timing)? The control room can show usage and a draft calculation first; automatic usage billing must wait for these rules and separate approval.

## Current Shopify references

- [Shopify API access scopes and order permissions](https://shopify.dev/docs/api/usage/access-scopes): documents `read_orders`, the default 60-day access window, and additional approval for older-order access.
- [Shopify authentication and authorization](https://shopify.dev/docs/apps/build/authentication-authorization): describes app authentication and merchant-granted scopes.
- [Shopify app installation](https://shopify.dev/docs/apps/build/authentication-authorization/app-installation): describes Shopify-managed installation and installation context.
- [Shopify App Store requirements](https://shopify.dev/docs/apps/launch/shopify-app-store/app-store-requirements): includes installation flow requirements, including not requesting manual shop-domain entry during App Store installation/configuration.
- [Shopify protected customer data requirements](https://shopify.dev/docs/apps/launch/protected-customer-data): describes access levels and requirements for customer data, including phone and email fields.
