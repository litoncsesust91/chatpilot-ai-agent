# Shopify order lookup: live pilot setup

The application code is ready for configuration, but this repository currently has no Shopify app credentials, protected-customer-data grant, or live SMS/email provider credentials. Use a non-production workspace and development store for the first end-to-end test. Do not paste secrets into source files, issues, or chat.

## 1. Choose Shopify distribution

ChatPilot is a multi-tenant SaaS intended to connect stores owned by unrelated businesses. Shopify's current custom-distribution option is limited to one store or stores in the same Plus organization. Use public distribution for a general merchant-facing release; that path requires Shopify review and protected-customer-data approval. A custom app can be used for a constrained development-store pilot, but it does not provide the general SaaS distribution model.

**First-test decision:** use custom distribution for one authorized development store. This validates the connection and order flow only; public distribution and its review/privacy requirements remain necessary before onboarding unrelated merchants.

Shopify currently states that custom apps created after November 20, 2026 need an IP allowlist to install outside their own organization, and that the allowlist requirement expands to all custom apps on January 1, 2027. Confirm the applicable distribution and IP requirements in the Dev Dashboard before selecting a pilot path. [Shopify distribution options](https://shopify.dev/docs/apps/launch/distribution/select-distribution-method)

## 2. Create and configure the Shopify app

In the Shopify Dev Dashboard, create the app and set its application URL and allowed callback URL on an app version. The callback must exactly match the URL configured below. Shopify's standalone-app flow uses a merchant authorization-code grant and a one-time `state` value; the store owner approves the app on Shopify. This implementation requires expiring offline access tokens plus refresh-token expiry fields, which Shopify requires for new apps created on or after December 1, 2026. [Shopify standalone app authorization](https://shopify.dev/docs/apps/build/authentication-authorization/authenticate-standalone-apps)

Configure the narrow requested Admin API scope: `read_orders`. Do not add write scopes or `read_all_orders` for this feature. For the phone/email verification step, request Level 1 customer/order data and separately request Level 2 protected email and phone fields. State that each field is used only to send a one-time code to the matching order contact. Public apps need Shopify review for both levels, including a Level 2 data-protection review; do not enable the feature for merchants until the fields are approved. [Shopify protected customer data](https://shopify.dev/docs/apps/launch/protected-customer-data), [Shopify access scopes](https://shopify.dev/docs/api/usage/access-scopes)

Set `SHOPIFY_APP_INSTALL_URL` to the installation entry point for the selected distribution (the Shopify-generated custom install link for a constrained custom pilot, or the public app listing/install URL for a reviewed public app). Never use a URL that asks a merchant to paste a permanent Admin API token.

Subscribe the app to `app/uninstalled` and point it to `https://api.example.com/api/shopify/webhooks/app/uninstalled`. Also subscribe to `customers/data_request`, `customers/redact`, and `shop/redact` at `https://api.example.com/api/shopify/webhooks/privacy`. These handlers verify Shopify's HMAC against the raw payload. The privacy request is made available to the workspace owner in ChatPilot for a bounded export and completion; redaction removes message content and Shopify mappings. [Shopify webhook subscriptions](https://shopify.dev/docs/apps/build/webhooks/subscribe), [privacy law compliance](https://shopify.dev/docs/apps/build/compliance/privacy-law-compliance)

## 3. Configure backend secrets

Set these values in the backend's secret manager or local ignored `.env` file. The app URL and callback must use the same HTTPS host and the exact paths shown:

```dotenv
SHOPIFY_ENABLED=true
SHOPIFY_CLIENT_ID=<Shopify app client ID>
SHOPIFY_CLIENT_SECRET=<Shopify app client secret>
SHOPIFY_APP_URL=https://api.example.com/api/shopify/install
SHOPIFY_APP_INSTALL_URL=<Shopify-generated install or app listing URL>
SHOPIFY_CALLBACK_URL=https://api.example.com/api/shopify/callback
SHOPIFY_API_VERSION=2026-10
SHOPIFY_TOKEN_ENCRYPTION_KEY=<base64url-encoded 32-byte key>
PLATFORM_ADMIN_EMAILS=<application-owner email addresses>
```

Generate a new token-encryption key once and save it in the secret manager. Keep it stable; changing it without re-encrypting connected-store tokens will make those tokens unreadable:

```powershell
python -c "import base64,secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"
```

Apply the database migration before enabling the feature:

```powershell
cd backend
python -m alembic upgrade head
```

## 4. Configure a verification delivery provider

Phone OTP is the default. This project currently has an optional Twilio SMS adapter and a Resend email adapter. Configure at least one provider in the backend environment. For Twilio, create a Messaging Service and sender, then set `SMS_PROVIDER=twilio`, `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, and either `TWILIO_FROM_NUMBER` or `TWILIO_MESSAGING_SERVICE_SID`. Configure destination-country permissions, spend alerts/limits, and any sender registration required for the test destinations. [Twilio Messaging Services](https://www.twilio.com/docs/messaging/services)

For the email alternative, set `RESEND_API_KEY` and `RESEND_FROM_ADDRESS` to an address on a verified sending domain. [Resend verified domains](https://resend.com/docs/dashboard/domains/introduction)

The code limits OTP sends per support-channel sender and limits guesses. Those checks are not a provider spend cap; set provider-side limits before sending live texts.

## 5. Run the staging test

1. Run the migration and deploy the backend/frontend/mobile builds to a staging host with HTTPS.
2. In staging, confirm `/api/shopify/status` reports `configured: true` without exposing any secret or access token.
3. Sign in to ChatPilot as a workspace owner. Open Shopify in the same browser (or the mobile system browser) as a store owner or authorized app installer, then choose **Connect Shopify**.
4. Approve the app on Shopify. Confirm ChatPilot shows the connected store and `read_orders` scope.
5. Create a test order with a phone number and email you control. From a connected support channel, ask for its status. Confirm the first reply is generic and the code is sent only to the contact saved on that Shopify order.
6. Submit the code in the original conversation. Confirm the order status appears in a human-review draft, and that the code itself is absent from the saved customer message and AI context. Try a wrong code, expired code, replay, ambiguous reference, and a different workspace/store.
7. As the application owner, configure a test rate card in the control room. Verify the selected phone/email method is honored without fallback, that usage appears under the correct workspace/channel/purpose/provider, and that the same calculation ID and charge appear in workspace Settings and the application-owner control room.
8. In the control room, verify provider, purpose, channel, outcome, workspace/owner, and month filters; compare platform totals before and after pagination. Confirm the report is still a preview and has not issued a charge.

The application-owner control room is available at `/adminpanel` on the deployed ChatPilot host. Access is restricted server-side to authenticated accounts listed in `PLATFORM_ADMIN_EMAILS`.

## Release gates still requiring implementation or external review

- Test the complete Shopify approval, order lookup, and OTP delivery against an authorized development store; mocked provider tests do not establish live compatibility.
- Public distribution is still required for unrelated merchants; obtain protected-customer-data approval before relying on order contact fields.
- The three mandatory privacy-topic handlers are implemented, but Shopify webhook subscriptions, delivery, and the owner export/redaction workflow still need end-to-end staging verification. Public App Store readiness also depends on Shopify-provided billing, production static egress allowlisting, verified identity, listing materials, and review credentials. [Shopify privacy-law compliance](https://shopify.dev/docs/apps/build/compliance/privacy-law-compliance)
- Establish provider-side SMS spend limits and reconcile reported message delivery/costs before a paid pilot.
- Approve final rates and perform billing reconciliation. The current feature calculates previews and does not issue invoices or charges.
