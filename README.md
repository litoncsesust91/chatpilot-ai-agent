# ChatPilot AI Agent

ChatPilot AI Agent is a Python and React SaaS starter for human-reviewed, FAQ-grounded support replies. The simulated inbox is the learning MVP; a real channel and customer validation are launch gates before treating it as a paid product.

## Project layout

- `backend/` — FastAPI API, SQLAlchemy models, migrations, services, and tests.
- `frontend/` — React, Vite, and TypeScript client.
- `docs/` — phase checklist, security notes, and runbook.
- `Dockerfile` and `docker-compose.yml` — multi-stage app image and local PostgreSQL deployment profile.

## Requirements

- Python 3.12, `uv`, Node.js 22.12+, npm, and Docker Desktop for Compose.

## Quick start

1. Copy `.env.example` to `.env` and set a random `SECRET_KEY` of at least 32 characters.
2. In `backend/`, run `uv sync --extra dev`, then `uv run alembic upgrade head` and `uv run uvicorn app.main:app --reload`.
3. In `frontend/`, run `npm install` and `npm run dev`.
4. Open `http://localhost:5173`. The Vite server proxies `/api` to the backend on port 8000.

AI and payments are disabled by default. With AI disabled, draft generation uses a scripted fake model only in development/tests and returns a clear configuration error elsewhere. Never use a development secret or SQLite for a public production deployment.

## Docker Compose

Set `SECRET_KEY` in `.env`, then run `docker compose up --build`. Compose starts PostgreSQL, waits for its health check, applies migrations, and serves the built React app and API at `http://localhost:8000`. Do not scale multiple app replicas while they run startup migrations; production deployments should use the platform's single release-migration step before starting or scaling web instances.

For production, set `APP_ENV=production`, `COOKIE_SECURE=true`, a strong unique `SECRET_KEY`, managed PostgreSQL, and `APP_BASE_URL` to the HTTPS site origin. Add provider keys only through the hosting platform's secret manager. Run `alembic upgrade head` as a single release/deploy migration before starting or scaling application instances; do not run migrations in every replica. `/health` checks process availability and `/ready` checks database connectivity. Configure the hosting platform to use `/ready` as its readiness probe.

The Docker image contains the UI and API in one service. Phase 6 includes a provisional Resend email channel with signed inbound webhooks, tenant routing, human-approved replies, bounded retries, and basic product-value feedback. Interviews must confirm the channel and pricing before launch. Phase 7's public deployment and live smoke checks need a hosting account and credentials. See `docs/phase-status.md`.

## Validation commands

From `backend/`: `uv run ruff check .`, `uv run mypy app`, `uv run pytest`.

From `frontend/`: `npm run typecheck`, `npm run lint`, `npm run test`, `npm run build`.

See `docs/phase-status.md` for phase scope and implementation status.
See `docs/deployment.md` for the production release and smoke-check runbook.
See `docs/email-channel.md` for provisional Resend setup, retry behavior, and data limitations.
See `docs/customer-validation.md` for the interview and consented prototype workflow.
