# Deployment runbook

This runbook prepares ChatPilot AI Agent for a first production deployment. It does not imply that a provider account, domain, or production environment has been configured. Choose one supported container host (Render, Fly.io, or Railway) and a managed PostgreSQL database before running the release steps.

## Free prototype option

For a $0 prototype, a practical combination is a Render Free Docker web service and Supabase Free PostgreSQL. Render supports Docker web services for free, but sleeps after 15 minutes idle and may take about a minute to wake. Supabase Free provides a 500 MB database and can pause projects after seven days of low activity; it does not include automatic backups. These limits make the combination suitable for a demo with synthetic data, not a dependable service for paying users. [Render free-service limits](https://render.com/docs/free), [Supabase free-plan limits](https://supabase.com/pricing).

Configure it as follows:

1. Push the repository to Git. In Render, create a Docker Web Service and set its root directory to `ChatPilot AI Agent` (the project is nested in the repository). Use the Dockerfile in that directory.
2. Create a Supabase Free project. Copy its **Session pooler** PostgreSQL connection string from the Supabase Connect panel and set it as Render's `DATABASE_URL`. This app normalizes standard PostgreSQL URLs to its Psycopg 3 driver. Use the session pooler for this long-running web service when a direct connection is unavailable; Supabase describes transaction pooling as the serverless/short-lived connection option. [Supabase connection options](https://supabase.com/docs/guides/database/connecting-to-postgres).
3. Set `APP_ENV=production`, `COOKIE_SECURE=true`, `APP_BASE_URL` to the Render HTTPS URL, and a generated `SECRET_KEY` in Render's environment settings. Keep `PAYMENTS_ENABLED=false` unless Stripe test credentials and webhook configuration are available.
4. Render's pre-deploy migration command is only available on paid web services, and Free web services don't provide Shell or one-off jobs. For a single-instance free demo only, set `RUN_MIGRATIONS_ON_START=true`; the image will log and apply migrations before starting Uvicorn on every start. This can delay startup and is not suitable for multiple instances. For a paid service, leave this unset/false and set Render's **Pre-Deploy Command** to `alembic upgrade head`. [Render deploy-command limits](https://render.com/docs/deploys), [Free service limitations](https://render.com/docs/free), [Shell access](https://render.com/docs/ssh).
5. To test real AI drafts, set `AI_ENABLED=true` and add an OpenAI-compatible provider key. This provider usage is billed separately from hosting. Leave email disconnected until Resend has a verified receiving/sending domain and webhook secret.

The Render service may be asleep when Resend sends a webhook, so inbound message delivery is not dependable on this free setup. Do not use real customer data or rely on it for support operations. Render's own Free Postgres is another demo option, but it expires after 30 days; the Supabase option avoids that specific expiry but still pauses for low activity and has no automatic backups. Railway is an alternative with $5 monthly usage credits, but its Free services sleep when idle and app/database consumption shares those credits. [Railway Free plan](https://docs.railway.com/pricing/plans).

## Required service setup

Create one web service from the repository root using the root `Dockerfile`. Attach a persistent managed PostgreSQL database and provide its connection URL as `DATABASE_URL`. Common `postgres://` and `postgresql://` URLs are normalized to the installed Psycopg 3 driver at startup.

Configure the service with:

| Setting | Value |
|---|---|
| Runtime | Docker, built from the root `Dockerfile` |
| Start command | Use the image command (`uvicorn app.main:app ... --no-access-log`) |
| Pre-deploy / release command | `alembic upgrade head` |
| Readiness path | `/ready` |
| Liveness path | `/health` |
| Port | The platform-provided `PORT` (Render defaults to 10000; Compose uses 8000) |
| Acknowledgment worker | Started automatically by each web process |

Run the release command once per release before web processes start. Never run migrations from every web replica. Use the platform's managed deployment lock or release-command facility so two releases cannot run migrations concurrently. Back up PostgreSQL before a schema change and verify the backup restore process before launch.

### Render start timeout troubleshooting

The image build and the service start are separate phases. If the image builds/pushes successfully but Render times out after `==> Deploying...`, inspect runtime logs for the new instance. The Docker image normally starts Uvicorn immediately; only a single-instance demo with `RUN_MIGRATIONS_ON_START=true` runs Alembic before opening the port. On paid Render services, use the pre-deploy command instead so database migrations don't delay the web process binding to `0.0.0.0:$PORT`. PostgreSQL connections have a 10-second connect timeout to surface unreachable or misconfigured databases promptly. If migration logs show a connection failure, verify `DATABASE_URL`, database availability, network/SSL settings, and credentials. Render's web service start command has a 15-minute timeout and the app must bind the platform `PORT` to be detected. [Render troubleshooting](https://render.com/docs/troubleshooting-deploys), [port binding](https://render.com/docs/web-services), [deploy commands](https://render.com/docs/deploys).

## Environment and secrets

Set `APP_ENV=production`, `COOKIE_SECURE=true`, `DATABASE_URL`, `SECRET_KEY`, and `APP_BASE_URL`. `APP_BASE_URL` must be the HTTPS origin of the deployed app. Generate a unique random `SECRET_KEY` with at least 32 characters. Do not put secrets in the Docker image, frontend build arguments, repository, or deployment logs.

Optional providers remain disabled unless their required server-side keys are configured:

- AI drafting: `AI_ENABLED=true`, `OPENAI_API_KEY`, and optional `OPENAI_BASE_URL`, `AI_MODEL`, and token cost settings.
- Stripe billing: `PAYMENTS_ENABLED=true`, `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, and `STRIPE_PRICE_PRO_MONTHLY` for the test-mode plan. Keep the Stripe success redirect separate from entitlement updates; signed webhooks are authoritative.
- Resend email: `RESEND_API_KEY`, `RESEND_WEBHOOK_SECRET`, `RESEND_FROM_ADDRESS`, and `EMAIL_INBOUND_DOMAIN`. Configure the sender domain and inbound webhook at Resend, and point the webhook at `/api/webhooks/resend`.
- Meta channels: configure the server-side Meta app, encryption, webhook, callback, and WhatsApp signup settings in `docs/meta-channel-setup.md`. Schedule `python -m app.tasks.refresh_instagram_tokens` to run daily using the same image, database, and `META_TOKEN_ENCRYPTION_KEY`. For Docker Compose, start the optional scheduler with `docker compose --profile maintenance up -d`; it runs the task once a day after the app is healthy. For hosted platforms, configure a daily scheduled job using the deployed image and environment. The task refreshes eligible Instagram tokens within seven days of expiry, uses database leases to prevent overlapping refreshes, and prints aggregate counts only. Expired or revoked tokens still require the account owner to reconnect; test the scheduled run with Meta test accounts before relying on it.

Automatic acknowledgment defaults are controlled by platform-admin environment settings: `AUTO_ACK_DEFAULT_ENABLED`, `AUTO_ACK_DEFAULT_DELAY_SECONDS` (15–86,400 seconds), and `AUTO_ACK_DEFAULT_MESSAGE`. Workspace owners can override or inherit all three in Settings. Each web process starts a worker automatically; it polls every `AUTO_ACK_POLL_SECONDS` (default 5 seconds), rechecks for newer customer messages/replies, and uses the existing channel delivery rules. Jobs persist in PostgreSQL and resume after an app restart.

Store values only in the host's secret manager. Do not enable billing or email until each provider endpoint has been verified in its own test environment.

## Release and smoke check

1. Build and deploy the container to a private/staging environment with a managed database and production cookie settings. Run migrations once before the web service starts.
2. Confirm `/health` returns success and `/ready` confirms database access.
3. Create a test workspace, add a synthetic FAQ, submit a representative support question, confirm the draft cites retrieved workspace content, and confirm it remains unsent until a human approves it.
4. Test an unsupported question and confirm escalation without an invented answer.
5. If Stripe test mode is enabled, complete checkout using a Stripe test card; verify entitlements change only after a valid webhook. Replay the webhook and confirm it is a no-op. Test cancellation and period-end access.
6. If Resend is enabled, use a consented test mailbox. Verify inbound signature rejection, duplicate event handling, tenant routing, threading, approved reply delivery, transient retry, and permanent failure visibility.
7. Confirm request logs contain request IDs and status metadata, but no query strings, customer message text, prompts, credentials, or email content. OAuth callback codes and state values arrive in the query string, so keep Uvicorn access logging disabled.
8. Verify the database backup and restoration process. Review privacy, retention, support, and incident-response procedures before inviting real users.

Record the public URL, deployment commit, migration revision, test results, and any provider-specific deviations in the release notes. A successful staging smoke check is not customer validation and does not validate the proposed $19 price. Complete the interview workflow in `customer-validation.md` before opening self-serve paid signup.
