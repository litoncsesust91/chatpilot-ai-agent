# Meta channel setup

Use this guide to configure Facebook Messenger, Instagram Messaging, or WhatsApp for a deployed ChatPilot instance. Meta callbacks require a public HTTPS URL. Keep secrets in `.env` only for local development and in the deployment's secret environment settings; never commit `.env` or secrets to source control.

## Configure ChatPilot

Set these server environment variables:

| Variable | Value |
| --- | --- |
| `META_APP_ID` | App ID from Meta App Dashboard. |
| `META_APP_SECRET` | App secret from Meta App Dashboard. |
| `META_TOKEN_ENCRYPTION_KEY` | URL-safe Base64 encoding of 32 random bytes. Keep the trailing `=` padding. |
| `META_CALLBACK_URL` | `https://<your-domain>/api/channels/oauth/callback` |
| `META_GRAPH_API_VERSION` | Graph API version configured for your Meta app (the current default is `v27.0`). |
| `META_HUMAN_AGENT_ENABLED` | Keep `false` unless Meta has granted the Human Agent permission to your app; set `true` only after approval and only for eligible manual replies. |
| `META_WEBHOOK_VERIFY_TOKEN` | A long, random string you choose and enter in the Meta Webhooks setup. |
| `META_WHATSAPP_CONFIG_ID` | Facebook Login for Business configuration ID for WhatsApp Embedded Signup. |

The channel settings screen enables Meta connection only when the app credentials, callback URL, valid token-encryption key, and webhook verification token are present. WhatsApp also requires its Embedded Signup configuration ID. These readiness indicators confirm deployment configuration only; they do not confirm Meta app review, permissions, webhook delivery, or a successful live conversation.

## Where each value comes from

- `META_APP_ID`: Meta App Dashboard > **App settings > Basic**. Copy the App ID.
- `META_APP_SECRET`: same page. Reveal and copy **App secret**. Keep it private; if it is exposed, reset it in Meta and update every deployment using it.
- `META_TOKEN_ENCRYPTION_KEY`: generate this yourself; Meta does not issue it. Keep it stable after connecting accounts because stored Meta tokens depend on it.
- `META_WHATSAPP_CONFIG_ID`: Meta App Dashboard > **Facebook Login for Business > Configurations**. Create a v4 Embedded Signup configuration for the WhatsApp Cloud API product and copy its configuration ID. It is only needed for WhatsApp. Meta's current v4 guide describes configuration creation and the required product permissions.
- `META_WEBHOOK_VERIFY_TOKEN`: generate this yourself; Meta does not issue it. Enter the same value in the Meta Webhooks setup and the server environment. Meta uses it to verify the callback endpoint.

Generate the encryption key in PowerShell:

```powershell
[Convert]::ToBase64String([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)).Replace('+','-').Replace('/','_')
```

Keep the trailing `=` padding in this encryption key. Do not use the `secrets.token_urlsafe` output below for `META_TOKEN_ENCRYPTION_KEY`; that command is only for the separate webhook verification token.

Generate a separate webhook verification token in PowerShell:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Put these values in the ignored local `.env` for development and in the deployed service's secret environment settings (for example, Render's **Environment** page). Do not commit `.env`, paste secrets into chat, or put them in `.env.example`. Set the app's **App secret** as `META_APP_SECRET`; set the generated verify token in both `META_WEBHOOK_VERIFY_TOKEN` and the Webhooks product's **Verify Token** field. The webhook callback is `https://<your-domain>/api/webhooks/meta`; it is different from the OAuth callback.

For Meta's app details, use these deployed public URLs:

- Privacy policy: `https://<your-domain>/privacy`
- User data deletion instructions: `https://<your-domain>/data-deletion`

Both pages are served as standalone HTML without requiring a ChatPilot login. The deletion URL is an instruction page, not an automated Meta deletion callback. Confirm the operator identity and contact method on the pages before submitting the app for review.

## Facebook Login for Business settings

- Keep **Native or desktop app** off for the web OAuth flow.
- Set **Authorise callback URL** (or the equivalent Valid OAuth Redirect URI field) to exactly `https://<your-domain>/api/channels/oauth/callback`. It must match the deployed `META_CALLBACK_URL` value, including scheme, host, path, and trailing-slash behavior.
- The API version selectors should match `META_GRAPH_API_VERSION` (`v27.0` by default).
- **Social Discovery** is not needed for ChatPilot's support inbox; turn it off. Leave server IP allowlists empty unless the deployment has stable outbound IPs and they are deliberately maintained.
- The **Data deletion instructions URL** in Basic app details can use `https://<your-domain>/data-deletion`. This is different from a **Data Deletion Request Callback URL**. ChatPilot currently provides manual deletion instructions and does not implement Meta's signed-request deletion callback. Do not put the instructions page in a callback field. Leave the callback unset and follow Meta's identifier review/deletion process shown in this settings page; opt out only after a real callback is implemented and verified.

Install backend dependencies, including `cryptography`, and restart ChatPilot after setting the variables. The connection screen remains unavailable when encryption is not ready.

Instagram Login tokens last 60 days and can be refreshed only while they are still valid. Schedule `python -m app.tasks.refresh_instagram_tokens` daily in the deployed app environment so eligible tokens are refreshed before expiry. If a token has already expired or Meta revoked access, the account owner must reconnect it. See the [deployment runbook](deployment.md) for scheduling and operational behavior.

Leave `META_HUMAN_AGENT_ENABLED=false` unless Meta has granted the Human Agent permission. Once approved, this setting only permits manual Messenger and Instagram replies during the eligible seven-day window; AI drafts remain limited to the standard window. Human Agent messages must be non-promotional and used only for the allowed support purpose.

Messenger and Instagram replies normally have a 24-hour standard messaging window. Meta also permits up to seven days for conversations that start from Click-to-Messenger or Click-to-Direct ads; the extended period starts when the person sends their first message after clicking the ad. ChatPilot applies this longer standard window only when the signed webhook contains an ad referral with `source=ADS` and an `ad_id`. Conversations from other entry points keep the 24-hour window. See [Meta's messaging changelog](https://developers.facebook.com/documentation/business-messaging/instagram-messaging/changelog) for the current rule.

## Configure Facebook Messenger

1. Add the Messenger and Webhooks products to the Meta app.
2. Add `META_CALLBACK_URL` to the app's valid OAuth redirect URIs. Request `pages_show_list`, `pages_manage_metadata`, and `pages_messaging`.
3. Configure the Webhooks product for the **Page** object and subscribe the app to `messages` and `messaging_postbacks`.
4. Set the callback URL to `https://<your-domain>/api/webhooks/meta` and enter the same verify token as `META_WEBHOOK_VERIFY_TOKEN`.
5. In ChatPilot, open **Settings > Channels** and connect the Facebook account. If Meta returns multiple Pages, select which ones to add to the inbox.

## Configure Instagram Messaging

1. Add Instagram API with Instagram Login and Webhooks to the Meta app.
2. Add `META_CALLBACK_URL` as a valid OAuth redirect URI. Request `instagram_business_basic` and `instagram_business_manage_messages`.
3. Configure Instagram webhooks in the app dashboard for `messages` and `messaging_postbacks`, using the same callback URL and verify token above.
4. In ChatPilot, open **Settings > Channels** and connect a professional Instagram account. Meta requires Advanced Access and business verification when serving businesses outside the app's own test users.

Meta Conversation Routing may assign a thread to Meta Business Agent or another inbox. If Meta returns error `100` with subcode `2534037`, ChatPilot shows that the conversation is controlled elsewhere; wait until control is handed to ChatPilot or ask the owner to review the Meta routing configuration before retrying. ChatPilot does not force a thread takeover.

## Configure WhatsApp

Meta currently documents Embedded Signup for Solution Partners, Tech Providers, and Tech Partners. Complete the applicable partner onboarding and Meta's required business verification, App Review, and access verification before onboarding customer businesses. A Solution Partner's line-of-credit setup is a separate option; ChatPilot's current flow expects the customer to add a payment method when Meta requires one.

1. Add Facebook Login for Business and WhatsApp to the Meta app. Create a **WhatsApp Embedded Signup v4** configuration and select the Cloud API product only. Meta's v4 configuration selects the associated assets and permissions; obtain Advanced Access for the permissions Meta lists for that configuration. Avoid requesting unrelated permissions. Set its ID as `META_WHATSAPP_CONFIG_ID`. For standard Cloud API onboarding, ChatPilot exchanges the code server-side, subscribes the app to the customer's Messaging account webhooks, and registers the phone number. The WhatsApp Business app coexistence path skips phone registration and requires its own Meta configuration and live verification before it is supported for customers.
2. Add the deployed ChatPilot domain to the app's allowed domains and valid OAuth redirect URIs. Enable HTTPS and JavaScript SDK login in Facebook Login for Business settings.
3. Configure WhatsApp Business Account webhooks for `messages` and `account_update`, with the same callback URL and verify token.
4. In ChatPilot, open **Settings > Channels**, choose a six-digit registration PIN, and start WhatsApp signup. Keep the PIN in the business's records.
5. Have the business add a payment method to its WhatsApp Messaging account if Meta requires it before sending messages. A Meta account can be active in one ChatPilot workspace at a time; disconnect it there before moving it to another workspace.

## Validate a connection

Use an app role account and a test business first. For each channel:

1. Connect the business account in ChatPilot and confirm the correct account name appears.
2. Send a message from a separate customer account and confirm it appears once in the unified inbox with the right channel and business account labels.
3. Reply in ChatPilot and confirm the customer receives it from the connected business account.
4. Try a second message and an out-of-window reply to confirm delivery errors are understandable and no message is silently lost.
5. Disconnect the channel and confirm ChatPilot removes its webhook subscription where the provider allows it.
6. For WhatsApp, confirm a provider `failed` status updates the reply in ChatPilot and gives a clear next step. The app also buffers a status callback briefly if it arrives before ChatPilot saves the provider message ID.

Meta access, webhook delivery, permission review, business billing, and token behavior cannot be verified until the app is configured with real test accounts. Re-run this procedure after Meta changes app permissions or webhook settings.

## Official references

- [Meta Graph API User Accounts permissions](https://developers.facebook.com/docs/graph-api/reference/user/accounts/)
- [Meta Webhooks for Pages permissions](https://developers.facebook.com/docs/graph-api/webhooks/getting-started/webhooks-for-pages/)
- [Meta Messenger Platform quick start](https://developers.facebook.com/docs/messenger-platform/getting-started/quick-start/)
- [Meta Page Messages and the Human Agent tag](https://developers.facebook.com/docs/graph-api/reference/page/messages/)
- [Meta Instagram Messaging API changelog](https://developers.facebook.com/documentation/business-messaging/instagram-messaging/changelog/)
- [Meta Instagram webhook setup](https://developers.facebook.com/documentation/instagram-platform/webhooks/setup)
- [Meta Instagram send messages](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-instagram-login/messaging-api)
- [Meta Instagram Login and token refresh](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-instagram-login/business-login)
- [Meta WhatsApp Embedded Signup overview](https://developers.facebook.com/documentation/business-messaging/whatsapp/embedded-signup/overview)
- [Meta WhatsApp Embedded Signup implementation](https://developers.facebook.com/documentation/business-messaging/whatsapp/embedded-signup/implementation)
- [Meta onboarding customers as a Tech Provider](https://developers.facebook.com/documentation/business-messaging/whatsapp/embedded-signup/onboarding-customers-as-a-tech-provider)
- [Meta Embedded Signup v4 and its product permissions](https://developers.facebook.com/documentation/business-messaging/whatsapp/embedded-signup/version-4)
- [Meta Embedded Signup implementation and partner prerequisites](https://developers.facebook.com/documentation/business-messaging/whatsapp/embedded-signup/implementation)
- [Meta WhatsApp delivery-failure webhook example](https://developers.facebook.com/docs/whatsapp/api/messages/address-messages/)
- [Meta webhook signatures and delivery behavior](https://developers.facebook.com/docs/graph-api/webhooks/getting-started/)
