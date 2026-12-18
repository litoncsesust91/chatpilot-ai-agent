# ChatPilot AI Agent

ChatPilot AI Agent is a Python and React SaaS starter for human-reviewed, FAQ-grounded support replies. The simulated inbox is the learning MVP; a real channel and customer validation are launch gates before treating it as a paid product.

## Project layout

- `backend/` — FastAPI API, SQLAlchemy models, migrations, services, and tests.
- `frontend/` — React, Vite, and TypeScript client.
- `mobile/` — Expo and React Native Android client, using the same FastAPI API with secure mobile sessions.
- `docs/` — phase checklist, security notes, and runbook.
- `Dockerfile` and `docker-compose.yml` — multi-stage app image and local PostgreSQL deployment profile.

## Requirements

- Python 3.12, `uv`, Node.js 22.12+, npm, and Docker Desktop for Compose.

## Quick start

1. Copy `.env.example` to `.env` and set a random `SECRET_KEY` of at least 32 characters.
2. In `backend/`, run `uv sync --extra dev`, then `uv run alembic upgrade head` and `uv run uvicorn app.main:app --reload --no-access-log`.
3. In `frontend/`, run `npm install` and `npm run dev`.
4. Open `http://localhost:5173`. The Vite server proxies `/api` to the backend on port 8000. The backend starts its acknowledgment worker automatically.

AI and payments are disabled by default. With AI disabled, draft generation uses a scripted fake model only in development/tests and returns a clear configuration error elsewhere. Never use a development secret or SQLite for a public production deployment.

## Docker Compose

Set `SECRET_KEY` in `.env`, then run `docker compose up --build`. Compose starts PostgreSQL, applies migrations, serves the built React app and API at `http://localhost:8000`, and runs the delayed-acknowledgment worker. The image itself starts Uvicorn without running migrations; production deployments should use the platform's single pre-deploy/release migration step before starting or scaling web instances. `RUN_MIGRATIONS_ON_START=true` is a single-instance demo fallback for hosts without release commands, not a production setting.

For production, set `APP_ENV=production`, `COOKIE_SECURE=true`, a strong unique `SECRET_KEY`, managed PostgreSQL, and `APP_BASE_URL` to the HTTPS site origin. Add provider keys only through the hosting platform's secret manager. Run `alembic upgrade head` as a single release/deploy migration before starting or scaling application instances; do not run migrations in every replica. `/health` checks process availability and `/ready` checks database connectivity. Configure the hosting platform to use `/ready` as its readiness probe.

The Docker image contains the UI and API in one service. Phase 6 implements a shared inbox with separate Facebook Messenger, Instagram, and WhatsApp business accounts, plus the provisional Resend email connector. Meta callbacks, App Review/Tech Provider onboarding, consented live channel checks, and target-user validation are still required; the implementation is not evidence of demand or production readiness. Use `docs/omnichannel-inbox-plan.md` for the product objective, `docs/customer-validation.md` to recruit and interview target users, and `docs/phase-6-pilot-guide.md` to compare the real workflow. Phase 7's public deployment and live smoke checks need a hosting account and credentials. See `docs/phase-status.md`.

The automatic acknowledgment feature stores delayed jobs in PostgreSQL. The backend starts the worker automatically, including in Docker Compose and hosted deployments. Platform defaults are set with `AUTO_ACK_DEFAULT_*`; workspace owners can override or inherit them in Settings.

## Validation commands

From `backend/`: `uv run ruff check .`, `uv run mypy app`, `uv run pytest`.

From `frontend/`: `npm run typecheck`, `npm run lint`, `npm run test`, `npm run build`.

See `docs/phase-status.md` for phase scope and implementation status.
See `docs/deployment.md` for the production release and smoke-check runbook.
See `docs/email-channel.md` for provisional Resend setup, retry behavior, and data limitations.
See `docs/meta-channel-setup.md` for Meta configuration, permissions, and test-account setup.
See `docs/customer-validation.md` for the interview and consented prototype workflow.

## Android mobile app

The separate `mobile/` app uses Expo Router and Expo SecureStore. It calls the existing FastAPI service over HTTPS; it does not connect to Supabase directly and contains no server or AI credentials. The API origin is configured in `mobile/app.json` under `expo.extra.apiUrl`.

For development, install Node.js 22.13+ and Android Studio with an Android SDK, then run `npm install` in `mobile/` and `npm run android`. You can also run `npm start` and open the project with Expo Go on an Android device. See `mobile/README.md` for auth and build details. A Play Store release still needs an EAS/Android signing build, device testing, and store setup.
