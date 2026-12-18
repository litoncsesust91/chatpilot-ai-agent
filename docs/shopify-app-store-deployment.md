# Shopify App Store deployment guide for ChatPilot

This guide covers preparing ChatPilot for public distribution through the Shopify App Store, from Shopify account setup to submission and release. It also records what this repository already does and what must change before a public submission.

**Requirements checked:** December 18, 2026. Shopify changes its requirements over time; recheck the linked official docs and the app's App Store review page before each submission.

**Readiness:** Not ready for App Store submission. The repository now has an embedded first-install path: Shopify-managed installation is described in `shopify.app.toml`, App Bridge sends short-lived ID tokens, the backend validates them and exchanges them for expiring offline tokens, and a workspace owner can create or choose a ChatPilot workspace to link the store. Existing staff can link to that workspace without receiving owner permissions. The path is covered by mocked tests, but it has not been run in Shopify Admin. Direct customer data-request export delivery, protected-data approval, deployment details, review assets, and real-world Shopify checks remain outstanding. Do not submit until those are closed and verified.

## 1. Distribution choice

ChatPilot is intended for unrelated merchants to connect their own stores. Choose **Public distribution** in the Shopify Dev Dashboard. Public distribution supports installation across multiple stores and requires Shopify review. Custom distribution is for one store, stores in one Plus organization, or development stores; it is not the general multi-merchant SaaS route. Distribution choice cannot be changed after selection, so choose it on the production app only after confirming the plan.

Public distribution registration currently has a one-time **$19 USD per Partner account** fee. Shopify also requires identity verification for developers submitting new apps. The app must comply with the Partner Program Agreement and Shopify API License and Terms of Use.

Official references: [distribution options](https://shopify.dev/docs/apps/launch/distribution), [select a distribution method](https://shopify.dev/docs/apps/launch/distribution/select-distribution-method), [revenue share and registration](https://shopify.dev/docs/apps/launch/distribution/revenue-share).

## 2. Launch readiness assessment for this repository

The current Shopify integration provides a useful starting point, but it is **not ready for public App Store submission**.

| Area | Current state | Required before public launch |
| --- | --- | --- |
| Per-workspace store connection | Implemented. The database allows one Shopify store per workspace and prevents an active store from being attached to another workspace. | End-to-end staging and review testing with real Shopify development stores. |
| OAuth and store authorization | Legacy authorization-code flow remains available for non-public pilots. Public-app embedded first install validates the Shopify ID token before showing onboarding, retries once with a refreshed token when Shopify requests it, and exchanges the token for expiring offline access after workspace authorization; a workspace owner creates or chooses the workspace connection. | Run managed install, invalid-session retry, token exchange, workspace selection, token refresh, reinstall, and active app reopen in a Shopify development store. |
| Token storage | Access and refresh tokens are encrypted at rest, and refresh logic exists. | Confirm expiry, refresh rotation, failure recovery, and secret rotation in staging. Keep the encryption key stable or migrate encrypted tokens before changing it. |
| Admin API | Uses GraphQL and only requests `read_orders`. | Keep scopes minimal. Verify that the feature works with this scope and does not require `read_all_orders`. |
| Embedded Shopify Admin experience | App Bridge, ID-token authentication, backend token exchange, first-workspace creation/selection, and role-preserving staff linking are implemented. Public mode does not require third-party cookies. | Verify app launch and the complete install/link/reopen flow in Shopify Admin, including Chrome incognito, and use Shopify's current app review checks. |
| Protected customer data | The feature uses order email/phone for customer verification. | Request Level 1 customer/order data and Level 2 protected email and phone fields separately in Dev Dashboard. Public apps need review for both levels; Level 2 includes a data-protection review. Obtain approval before relying on those fields in production. Handle redacted or unavailable fields. |
| App uninstall webhook | Signed `app/uninstalled` handler clears stored tokens, pending verification challenges, unused OAuth states, and pending install credentials for the shop. | Register the webhook in the Shopify app configuration and verify its subscription and delivery. |
| Mandatory privacy webhooks | Signed handler is implemented for `customers/data_request`, `customers/redact`, and `shop/redact`. Workspace owners can view pending export requests, download a bounded export, and mark it complete. Durable tenant-scoped customer and order mappings retain the link needed for privacy requests after short-lived verification challenges expire. | Shopify says customer/order data must be sent directly to the store owner. The current portal authorizes a ChatPilot workspace owner, whose identity is not verified as the Shopify store owner, so the current delivery path is not established as compliant. Establish a direct owner delivery method or get Shopify confirmation for the portal flow; then verify delivery, response timing, idempotency, and data removal. |
| Shopify IP allowlist | No public-app allowlist configuration is present in the application; enforcement is configured in Dev Dashboard, not source code. | Select a production host, add its stable IP/CIDR or supported ASN/country restrictions, enable enforcement, and test all Admin API calls from production. As of December 18, 2026, the delisting window has passed and Shopify's removal deadline is January 15, 2027. |
| Billing | The user selected a free launch. The Shopify public-app runtime now forces Free entitlements and disables Stripe checkout, portal, and webhook processing. | Configure Shopify App Pricing with a $0 free plan in the Partner Dashboard, ensure the listing clearly says free, and test that no off-platform payment path is available. Paid plans require separate Shopify subscription entitlements before launch. |
| Public policy pages | Privacy and data-deletion pages exist and now describe Shopify data handling. Terms and support pages are available as drafts. | Replace every bracketed legal/contact placeholder, choose the legal operator and governing terms, and publish reviewed pages plus monitored support and emergency contacts before listing submission. |
| App name and organization eligibility | `shopify.app.toml` currently names the app **ChatPilot AI Agent**. The public Shopify App Store already has apps named [**ChatPilot**](https://apps.shopify.com/chatpilot-1) and [**ChatPilot AI Live Chat Upsell**](https://apps.shopify.com/chat-pilot). | Shopify requires a distinctive, non-confusing name. Confirm whether this project is an update to a listing your organization owns; otherwise select a more distinctive brand before submission. Also check the Partner Dashboard's new-app submission limit: if this organization has published apps, each must have at least 10 qualifying active paid-store installs before another new app can be submitted. Complete developer identity verification. |
| Operational App Store materials | Draft listing copy, submission checklist, and reviewer-walkthrough template are included below; listing art, real product screenshots, demo store, test credentials, contacts, and production monitoring are not established by this repository. | Resolve the app name and actual feature availability, publish real policy/support contacts, prepare accurate assets and a working demo/reviewer account, and establish monitoring before submission. |

Do not market order email or phone verification as available until Shopify grants the corresponding protected customer data access and the behavior is tested with approved access. This permission is separate from the `read_orders` API scope. Do not submit while the embedded installation/token-exchange flow or direct customer-data export delivery gap remains unresolved.

## 3. Accounts, information, and credentials to prepare

Use a Shopify Partner organization and the Shopify Dev Dashboard. The person completing registration needs the organization permissions Shopify requires for app development and financial setup; only organization owners/admins have the financial-management permission needed for App Store registration.

Prepare these items:

1. **Verified developer identity and organization details** for the Partner account.
2. **A production Shopify app** created in the Dev Dashboard and configured for public distribution. Keep development/staging app credentials separate from production credentials.
3. **App client ID** and **client secret** shown in the app's credentials. Treat the secret as a backend secret. Never put it in React/mobile code, source control, logs, or support instructions.
4. **Production app URL** and exact **OAuth redirect/callback URL**. Use HTTPS and register the callback URL exactly as deployed. For this repository, the callback path is `/api/shopify/callback`; the signed Shopify install-entry path is `/api/shopify/install`.
5. **Install/listing URL** for `SHOPIFY_APP_INSTALL_URL`, using the production app's Shopify-provided installation/listing URL appropriate to its public distribution setup. Do not ask merchants to paste permanent Admin API tokens.
6. **Production backend egress identity** for Shopify's public-app IP allowlist: stable outbound IP/CIDR where available, or a Shopify-supported hosting ASN limited to the countries where the app runs. A fixed inbound domain/IP is not enough.
7. **A token-encryption key**, generated for this environment and stored in the hosting secret manager. The existing application expects a URL-safe Base64-encoded 32-byte key. Generate one with:

   ```powershell
   python -c "import base64,secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"
   ```

8. **Public privacy policy, terms of service, and support pages** on a stable developer-controlled HTTPS domain. The privacy policy must accurately describe data processed by ChatPilot, purposes, sharing, retention/deletion, where data is processed, and real contact details. The current privacy page has no privacy email address; the terms and support pages also contain placeholders.
9. **Support and emergency developer contacts**, including a working support email and phone number. Shopify requires at least one merchant support channel and an emergency contact. The API contact email must not contain the word “Shopify.” The repository's support and terms pages currently contain placeholders that must be replaced before they are published as final terms or listed for review.
10. **Listing/review material:** unique app name, 1200×1200 JPEG/PNG icon, accurate listing copy, real product UI screenshots, English onboarding/features screencast, app demo, and a dedicated reviewer account with working credentials and instructions. Ensure reviewer access does not depend on external SSO, OTP, or an unavailable test provider.
11. **Protected customer data justification:** explain why order email and phone are needed for ChatPilot's order-verification feature, how they are minimized, secured, retained, and deleted.
12. **Commercial plan:** free at launch with no trial, subscription fee, or usage charge. Configure a $0 free plan in Shopify App Pricing and keep the listing and in-app plan display consistent. Any future paid or metered offering needs a Shopify billing integration and renewed review of the pricing terms.
13. **Partner API credentials if adding paid plans later:** create a Partner API client with the minimum access needed for the `activeSubscription` query, then store its Partner ID and access token in the backend secret manager. Also record the Shopify app GID. These are separate from the app's OAuth client credentials. Do not request broad Partner API access unless the exact query requires it.

### Shopify credentials versus merchant credentials

The app client ID and client secret identify **ChatPilot's app** and are shared backend configuration. They are not a merchant's store access token. For public distribution, the merchant installs and approves the app from Shopify's own App Store/Admin surface. In the embedded app, App Bridge provides a short-lived ID token; ChatPilot validates it before showing sign-in/onboarding, then exchanges it for expiring Shopify access tokens when a workspace owner connects the store. ChatPilot encrypts the store token and scopes it to that workspace. The separate authorization-code flow is for non-public pilot deployments only.

Never collect a merchant's Shopify password or ask for a manually created permanent Admin API token.

## 4. Configure the Shopify app

In Dev Dashboard:

1. Create or select the production app. Give it a distinct name that matches the app listing name and ChatPilot's branding.
2. Select **Public distribution** for the multi-merchant product. Complete the App Store registration and identity verification steps.
3. Replace the example client ID and `example.com` host in `shopify.app.toml` with the production values. The embedded application URL is the HTTPS origin that serves the frontend. The config declares Shopify-managed installation, the `read_orders` scope, and the required webhooks. Use `shopify app deploy` to publish the config. Managed installation does not use the legacy authorization-code callback for installs; the callback entry is retained only for the legacy pilot route. Do not set the public app URL to `/api/shopify/install`.

   The legacy pilot callback is:

   ```text
   https://<api-domain>/api/shopify/callback
   ```

   The legacy pilot install entry is:

   ```text
   https://<api-domain>/api/shopify/install
   ```

   Both legacy pilot URLs must use valid HTTPS. Public App Store production should use Shopify-managed installation and the root embedded app URL in `shopify.app.toml`.
4. Build the merchant-facing app as an embedded Shopify Admin experience. Include Shopify's current `app-bridge.js` before other scripts, use App Bridge navigation and resource fetching, validate the short-lived ID token on the backend before showing sign-in or onboarding UI, and exchange it for Shopify access tokens when the store is linked. If the backend returns `X-Shopify-Retry-Invalid-Session-Request: 1`, fetch a fresh App Bridge ID token and retry once. Keep ChatPilot account/workspace authorization tenant-safe; a Shopify session must not silently give every store staff member workspace-owner permissions. Do not depend on third-party cookies inside Shopify Admin.
5. Declare only the required Admin API scope, currently `read_orders`. The scope authorizes order lookup; it does not itself grant access to protected email/phone values. Avoid `read_all_orders` unless a real feature requires it and Shopify approves the justification. The current order service uses GraphQL, as required for new public apps.
6. Under **Settings → Access requests**, request Level 1 customer/order data and separately request the Level 2 protected **email** and **phone** fields. Explain that email or phone is used only to deliver a one-time verification code to the matching Shopify order contact. Complete the Level 1 and Level 2 data-protection details and reviews. Public-app access is reviewed; don't assume the fields will be returned until Shopify approves them.
7. Add the three mandatory compliance webhook subscriptions: `customers/data_request`, `customers/redact`, and `shop/redact`. Also subscribe to `app/uninstalled`. Use deployed HTTPS endpoint URLs and verify actual deliveries. Shopify requires valid HMAC handling; invalid signatures should receive `401 Unauthorized`.
8. Enforce the production app's IP allowlist in Dev Dashboard, then verify Shopify Admin API requests originate from an allowed source. As checked December 18, 2026, public apps without enforcement were delisted and blocked from new installs on November 20, 2026; Shopify began merchant notices December 15 and says it will revoke API access, uninstall them, and remove them from the App Store on January 15, 2027. Use stable IP/CIDR entries where the host provides them, or Shopify-supported ASN entries restricted to the countries where the app runs when egress is dynamic. Configure and test the actual production host before submission.
9. Set the currently supported Shopify Admin API version in the app configuration. This project defaults to `2026-10`; pin and test one supported version, then schedule quarterly version upgrades.
10. Confirm the app is a regular app rather than a Sales Channel. ChatPilot provides merchant support software, not a sales channel that creates and manages a merchant's sales channel.

Official references: [protected customer data](https://shopify.dev/docs/apps/launch/protected-customer-data), [scopes](https://shopify.dev/docs/apps/build/authentication-authorization/manage-access-scopes), [privacy law compliance](https://shopify.dev/docs/apps/build/compliance/privacy-law-compliance), [webhook subscriptions](https://shopify.dev/docs/apps/build/webhooks/subscribe), [IP allowlists](https://shopify.dev/docs/apps/build/dev-dashboard/ip-allowlist), [API versioning](https://shopify.dev/docs/api/usage/versioning).

## 5. Hosting and production environment

Deploy the API and frontend on stable production domains with valid TLS, and use a production database with backups. Configure and enforce the production API's stable outbound IP/CIDR or supported hosting ASN allowlist for Shopify Admin API calls. Staging and production must use separate app credentials, encryption keys, databases, and allowlist entries where the egress differs.

Set these values in the **backend** production secret manager, not in the frontend build environment:

```dotenv
SHOPIFY_ENABLED=true
SHOPIFY_CLIENT_ID=<production app client ID>
SHOPIFY_CLIENT_SECRET=<production app client secret>
SHOPIFY_APP_URL=https://<app-domain>/
APP_BASE_URL=https://<app-domain>
SHOPIFY_APP_INSTALL_URL=
SHOPIFY_CALLBACK_URL=
SHOPIFY_API_VERSION=2026-10
SHOPIFY_TOKEN_ENCRYPTION_KEY=<unique stable URL-safe Base64 32-byte key>
PAYMENTS_ENABLED=false
SHOPIFY_PUBLIC_APP=true
```

For public mode, `SHOPIFY_APP_URL` is the embedded app's HTTPS origin, and `APP_BASE_URL` must be the same HTTPS origin without a trailing slash. Startup rejects a localhost, HTTP, path-based, or mismatched `APP_BASE_URL` in public Shopify mode. This setting is used for CORS and application redirects such as password-reset and channel setup. `SHOPIFY_APP_INSTALL_URL` and `SHOPIFY_CALLBACK_URL` are only required for the legacy, non-public pilot. Keep `SHOPIFY_CLIENT_SECRET` and `SHOPIFY_TOKEN_ENCRYPTION_KEY` in the backend secret manager. The app client ID is public and also belongs in `shopify.app.toml`; never put the client secret there. Apply database migrations before enabling production use.

Also configure the rest of ChatPilot's production services (authentication, database, email/SMS providers, monitoring, backups, and domain). Shopify App Store approval does not configure those dependencies for you.

## 6. Required implementation work before submission

Complete these code and product tasks before asking Shopify to review the app:

### 6.1 Expiring offline access tokens

The legacy authorization-code exchange and the public embedded ID-token exchange both request expiring offline tokens. Access and rotating refresh tokens are encrypted at rest, and the refresh worker path persists expiry data. Before release, verify initial managed installation, refresh, expiry, revocation, reconnect, and concurrent requests in staging, and recheck Shopify's token documentation.

### 6.2 Mandatory privacy webhooks and data lifecycle

The repository now has an HMAC-verified handler for:

- `customers/data_request`: records a minimal encrypted request for the workspace owner. A workspace owner can download a size-limited export through authenticated ChatPilot UI/API and mark the request complete. Durable order/customer-to-conversation mappings cover unverified and guest-order conversations after OTP challenges expire. This does not yet establish delivery directly to the Shopify store owner: a ChatPilot workspace owner may be a different person. Shopify's GraphQL `Shop` object documents separate `email` (shop-owner email) and `contactEmail` (public-facing store contact) fields; confirm the approved scope returns the appropriate destination in staging and that the delivery method satisfies Shopify before implementing it. Do not assume the webhook's customer email is the store-owner address.
- `customers/redact`: removes matching retained message content, clears customer fields, anonymizes the conversation subject, and deletes Shopify mappings, verification challenges, and queued requests. The conversation row and its AI usage metadata remain.
- `shop/redact`: applies the same content-removal policy to conversations mapped to the shop and deletes the Shopify connection and OAuth state. The conversation shells remain, and linked `AiRun` usage metadata (model, token counts, cost, status, and timestamp) remains because the current conversation rows are retained.

The handler verifies raw-body HMAC, rejects invalid signatures, limits payload and export sizes, and does not include customer data in webhook responses. Subscribe the three topics and `app/uninstalled` in the production app version; verify real delivery, retries/idempotency, owner export completion, and Shopify's deletion deadlines. The current redaction path removes messages and Shopify mappings but keeps anonymized conversation shells and associated AI usage metadata. **This does not establish that all Merchant Data for the shop is deleted.** Shopify requires all Merchant Data stored for that shop, including personal data, to be deleted within 30 days of uninstall. Resolve the retention behavior and test complete deletion before submission; do not claim compliance based only on anonymization. Migration `0025_shopify_order_conversations` adds the durable order-to-conversation link used by export and redaction.

### 6.3 Shopify Admin API IP allowlist (urgent)

Shopify requires an enforced IP allowlist for every public app that calls the Admin API. As of December 18, 2026, public apps without enforcement have already been delisted and blocked from new installs. Shopify began notifying merchants on December 15; on January 15, 2027 it plans to revoke API access, uninstall affected apps, and permanently remove them from the App Store. Do not submit or launch without enforcement enabled in the Dev Dashboard.

The deployment host must provide a stable egress IP/CIDR, or a supported hosting-provider ASN with country restrictions when egress addresses are dynamic. Add the actual production egress identity to the Shopify app's IP allowlist, enable enforcement, then test every Admin API operation from production before review. This repository cannot configure that setting: the app owner must select the host and configure its production values in Shopify's Dev Dashboard.

### 6.4 Shopify billing

The launch choice is **free**. Configure Shopify App Pricing with a $0 free plan in the Partner Dashboard, and list ChatPilot as free. This public-app runtime forces every workspace to the Free entitlement, disables Stripe checkout and the Stripe portal, and rejects Stripe webhook processing. Set `PAYMENTS_ENABLED=false` and `SHOPIFY_PUBLIC_APP=true` in production; startup validation rejects a Shopify public deployment that enables Stripe. Before launch, check the Stripe dashboard and cancel any existing live subscriptions: this flag blocks new Stripe billing but cannot cancel subscriptions at Stripe.

Do not enable paid plans or usage charges until the Partner API subscription check, Shopify plan-selection routing, and paid-plan entitlements are implemented. That future work needs the Partner ID, a Partner API client access token, the Shopify app GID, and each connected shop's Shopify GID. The current connection record does not yet persist the shop GID needed by `activeSubscription`.

### 6.5 Data protection and customer-facing behavior

Document exactly which Shopify order fields ChatPilot reads, where those fields are retained, who can access them, how long they remain, and how merchants disconnect/delete them. Keep protected information out of logs and unnecessary AI prompts. Handle missing/redacted fields and denied access safely. Explain clearly to merchants when an order lookup uses Shopify and when human approval is required before a customer receives a consequential response.

### 6.6 Embedded product experience and reviewer access

Shopify expects a working merchant-facing app with an operational UI. The embedded flow validates App Bridge ID tokens, exchanges them for expiring offline tokens, and stores encrypted tokens server-side. During first launch, a ChatPilot workspace owner who is authenticated in Shopify Admin can create a ChatPilot workspace or choose one they own; the store connection and staff mapping are committed together. Later, workspace members can link their Shopify staff identities while retaining their ChatPilot roles. Embedded sign-out removes only that staff mapping. This flow has not yet been tested against Shopify's production install experience or verified in Admin/Chrome incognito.

After that implementation, provide the reviewer a full walkthrough from install through the app's core features, a persistent test login, seeded demo data where appropriate, and working test channels/providers. Avoid requiring the reviewer to configure private third-party accounts. Keep the reviewer account and instructions valid after publication.

## 7. App Store listing, policy, and support preparation

Complete the listing in the Dev Dashboard/App Store review page:

- Use a unique, consistent app name and truthful descriptions. State supported workflows, data requirements, geographic/plan limitations, and what the app does not do.
- **Resolve the name before submission.** The current TOML name, `ChatPilot AI Agent`, is close to existing App Store names `ChatPilot` and `ChatPilot AI Live Chat Upsell`. If this project belongs to the developer of an existing listing, determine whether it should be an update to that app instead of a separate listing; otherwise choose a clearly distinct brand-led name and use it consistently in TOML, the app UI, legal pages, and listing.
- Use accurate category/tags, languages, and pricing. Do not use unsupported performance statistics, guarantees, testimonials, reviews, or keyword stuffing.
- Follow the current listing asset sizes and limits: 3–6 desktop screenshots at 1600×900 including actual app UI; a 1200×1200 PNG/JPEG icon without text or Shopify marks; and an optional 2–3 minute promotional feature video or a 1600×900 feature image. Crop browser chrome, remove PII, and never use fabricated screens. Keep the instructional screencast to at most 25% of a feature video.
- Provide original screenshots of the actual UI and a 1200×1200 PNG/JPEG app icon. Do not misuse Shopify trademarks or use screenshots that are only logos, desktop/browser frames, or duplicates.
- Publish a privacy policy and link it in the listing. Include data collected, use, sharing, retention, deletion, and contact information. Publish terms of service and dedicated support/help pages.
- Provide support contact details and an emergency developer contact. Maintain a timely support process after launch.
- Add an English screencast (or English subtitles) showing onboarding and the features claimed in the listing.
- Provide a demo and reviewer credentials plus step-by-step testing instructions. Reviewers install and launch the app from their Shopify test store; provide a stable ChatPilot reviewer account that does not require email verification or an unavailable external identity provider. If a tested flow uses an OTP, provide a stable review-only code through Shopify's secure reviewer fields, never in public documentation.
- Complete protected-customer-data requests and disclose those requirements in the listing/onboarding as appropriate.
- Configure Shopify App Pricing or another Shopify-provided billing setup accepted for the app.
- Complete all automated checks shown on the App Store review page.

### Listing text draft

These fields are character-limited and must be edited after the app name is resolved and the described behavior is verified in the production build. Do not submit the current `ChatPilot AI Agent` name until the name-conflict check above is resolved. Do not publish pricing outside Shopify's designated pricing section.

**App introduction (99/100 characters):**

> Manage support conversations with Shopify order context; review AI-generated drafts before sending.

**App details (442/500 characters):**

> ChatPilot helps support teams manage customer conversations in a shared inbox. Add FAQs and policies, review AI-generated drafts with source context, and send replies only after a person approves them. Connect a Shopify store to look up order status. Shopify access is read-only. Requires a ChatPilot workspace and separately connected support channels. Shopify customer email and phone verification requires protected customer data approval.

**Feature list drafts (each under 80 characters):**

- Review AI reply drafts before sending
- Use FAQs and policies to ground drafts
- Look up Shopify order status (read-only)
- Manage connected support channels in one workspace
- Verify customers with matching order contact details (only after Shopify approval)

Only list social/email channels under **Integrations** after their production connection setup and review path are complete. Use Shopify's pricing section to state **Free**, with no trial, subscription, or usage fee. Capture actual UI screenshots only after staging and core flows pass.

### Reviewer walkthrough template (draft only)

This is a preparation template, not a submission-ready review guide. Fill every bracketed field, verify the walkthrough on the production review build, and do not submit while any blocker in the readiness table remains open. Put passwords and one-time review codes only in Shopify's secure reviewer fields, never in this repository.

**Review environment:** `[production review URL / Shopify test store]`  
**ChatPilot reviewer account:** `[account configured in Shopify's secure review fields]`  
**Workspace:** `[workspace with synthetic FAQ and test data]`  
**Test Shopify order:** `[synthetic order number and test customer contact]`  
**Support contact:** `[monitored support email and response hours]`

1. From the Shopify test store, install ChatPilot through Shopify's review/install surface and approve the declared `read_orders` permission. Open ChatPilot from Shopify Admin.
2. Sign in with the supplied ChatPilot reviewer account, create/select the prepared workspace, and confirm the Shopify store appears under **Settings** with connected status.
3. Open **Knowledge**, inspect the seeded FAQ/policy entry, and confirm its content is synthetic and contains no personal data.
4. Open the seeded **simulated** conversation or create one with synthetic text. Generate a reply draft, inspect its FAQ citation, edit it, and confirm it remains a draft until a person approves it. Approve the simulated reply; this stores a demo response without contacting a customer.
5. In a synthetic conversation, ask about the prepared Shopify test order and generate a draft. Confirm any returned order status is limited to the available read-only status fields and ChatPilot makes no order changes. Only demonstrate email/phone verification if the required protected customer data fields are approved and the documented review-only verification path is working.
6. Open **Settings → Billing** and confirm the plan is **Free**, with no checkout, subscription, trial, or usage charge.
7. Use the privacy-policy, terms, support, and data-deletion links. Explain any privacy workflow that is not yet approved or fully implemented; do not present a portal-only customer export or anonymization as Shopify-compliant direct delivery/deletion.

**Expected result:** `[record tested build, date, pass/fail for each step, and any required reviewer account reset procedure]`

Official references: [App Store requirements](https://shopify.dev/docs/apps/launch/shopify-app-store/app-store-requirements), [listing best practices](https://shopify.dev/docs/apps/launch/shopify-app-store/best-practices), [privacy requirements](https://shopify.dev/docs/apps/launch/privacy-requirements), [mandatory privacy webhooks and deletion requirements](https://shopify.dev/docs/apps/build/compliance/privacy-law-compliance), [Shop GraphQL fields](https://shopify.dev/docs/api/admin-graphql/latest/objects/shop), [support requirements](https://shopify.dev/docs/apps/launch/distribution/support-your-customers), [Admin API IP allowlists](https://shopify.dev/docs/apps/build/dev-dashboard/ip-allowlist), [billing](https://shopify.dev/docs/apps/launch/billing), [submit for review](https://shopify.dev/docs/apps/launch/app-store-review/submit-app-for-review).

## 8. Staging and pre-submission verification

Use a Shopify development store and an isolated ChatPilot staging workspace. Do not use real customer data for routine verification.

1. Run the database migrations and deploy staging API/frontend over HTTPS.
2. Confirm the Shopify client ID, application URL, scope, webhook URLs, and managed-install configuration match the staging app. The rendered app HTML should contain the public client ID in `meta[name="shopify-api-key"]`; confirm the client secret and access/refresh tokens never appear in API responses, browser bundles, or logs. Legacy callback URLs are used only by non-public pilot mode.
3. Install and approve from Shopify's merchant-facing surface. Verify that App Bridge ID-token validation happens before the app shows sign-in/onboarding, that a stale ID token triggers one retry with a fresh token, and that the workspace owner can select/create the correct ChatPilot workspace. Test the managed install redirect and app reopen in Shopify Admin.
4. Verify the token response is expiring and includes refresh metadata; test refresh, refresh-token rotation, expiry, revoke/reconnect, and concurrent requests.
5. Confirm the granted scope is only `read_orders`. Verify order lookup works; verify phone/email behavior only with the appropriate protected data grant and fields.
6. Verify a second workspace can connect its own store. Verify one workspace cannot see another workspace's store data and a store cannot be actively attached to multiple workspaces.
7. Test uninstall, all three privacy webhooks, invalid HMAC responses, duplicate deliveries, deletion completion, and recovery from temporary database/provider failures.
8. Confirm Admin API calls originate from the allowlisted IP/CIDR or supported ASN and country range.
9. Verify the public listing and Shopify App Pricing plan show $0, workspace entitlements stay Free even if stale Stripe subscription rows exist, and Stripe checkout/portal/webhook processing remain unavailable. Do not claim paid or metered features.
10. Test onboarding, support, privacy-policy and terms links, and all reviewer instructions with a clean reviewer account.
11. Run the repository's relevant build, type, lint, and automated test checks before release; also run Shopify's App Store automated checks. Fix failures before submission.

   After replacing the placeholders and authenticating Shopify CLI, run `shopify app config validate` and `shopify app security check`. When invoking the security scan from this repository, exclude `.env`, generated databases/caches, virtual environments, and `node_modules`; include `backend/app` so the server code is scanned. Then complete Shopify's App Store review-page checks and self-review. These Shopify CLI checks require a logged-in Shopify developer account.

## 9. Submit and publish

1. In the Dev Dashboard, complete the App Store review page and all configuration, contact, privacy, listing, pricing, and compliance-webhook sections.
2. Run Shopify's automated checks and resolve every blocker.
3. Submit the app for review only when the production build, demo, reviewer account, and instructions are ready. Shopify reviews both app behavior and listing content.
4. Monitor the review email and dashboard status. Reply promptly to reviewer questions and make requested fixes before resubmitting.
5. Shopify publishes the listing after approval. Verify the listing, install flow, billing, protected-data access, support link, and production monitoring with a fresh merchant installation.
6. Maintain the app after launch: monitor errors and webhook delivery, answer support requests, rotate credentials safely, delete data on schedule, watch API version deadlines and Shopify security notices, and keep listing claims accurate.

Shopify currently limits new app submissions: only one new app may be in review at a time, and if the organization has published apps, each must have at least 10 installs from active stores on paid plans before an additional new app can be submitted. New app submissions also require developer identity verification. Check the submission page for the current organization-specific status and any cooldown.

## 10. Official Shopify references

- [About app distribution](https://shopify.dev/docs/apps/launch/distribution)
- [App Store requirements](https://shopify.dev/docs/apps/launch/shopify-app-store/app-store-requirements) (embedded experience, App Bridge, and GraphQL Admin API)
- [ID tokens](https://shopify.dev/docs/apps/build/authentication-authorization/id-tokens)
- [Token exchange for embedded apps](https://shopify.dev/docs/apps/build/authentication-authorization/implement-token-exchange)
- [Shopify-managed installation](https://shopify.dev/docs/apps/build/authentication-authorization/app-installation)
- [Shopify CLI app configuration](https://shopify.dev/docs/apps/build/cli-for-apps/app-configuration)
- [Select a distribution method](https://shopify.dev/docs/apps/launch/distribution/select-distribution-method)
- [Shopify App Store requirements](https://shopify.dev/docs/apps/launch/shopify-app-store/app-store-requirements)
- [Prepare and submit an app for review](https://shopify.dev/docs/apps/launch/app-store-review/submit-app-for-review)
- [App review process](https://shopify.dev/docs/apps/launch/app-store-review/review-process)
- [Protected customer data](https://shopify.dev/docs/apps/launch/protected-customer-data)
- [Privacy-law compliance webhooks](https://shopify.dev/docs/apps/build/compliance/privacy-law-compliance)
- [Privacy requirements and policy contents](https://shopify.dev/docs/apps/launch/privacy-requirements)
- [Expiring offline access tokens](https://shopify.dev/docs/apps/build/security/credentials-and-data/use-expiring-offline-access-tokens)
- [IP allowlists](https://shopify.dev/docs/apps/build/dev-dashboard/ip-allowlist)
- [Shopify App Pricing and billing](https://shopify.dev/docs/apps/launch/billing), [App Pricing integration and active-subscription checks](https://shopify.dev/docs/apps/launch/billing/shopify-app-pricing), [Partner API authentication](https://shopify.dev/docs/api/partner/latest)
- [Privacy requirements](https://shopify.dev/docs/apps/launch/privacy-requirements)
- [Support requirements](https://shopify.dev/docs/apps/launch/distribution/support-your-customers)
- [App Store registration and revenue share](https://shopify.dev/docs/apps/launch/distribution/revenue-share)

