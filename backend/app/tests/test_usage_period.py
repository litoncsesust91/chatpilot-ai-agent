from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models.subscription import Subscription
from app.services.usage import current_period_start
from app.tests.conftest import TestSession


def test_pro_uses_current_billing_period_and_free_uses_calendar_month(
    client: TestClient,
) -> None:
    client.post(
        "/api/auth/signup",
        json={
            "email": "period-owner@example.com",
            "password": "correct horse battery staple",
            "name": "Owner",
        },
    )
    workspace_id = client.get("/api/auth/me").json()["workspace"]["id"]
    now = datetime(2025, 8, 20, 12, tzinfo=UTC)
    billing_start = now - timedelta(days=7)
    billing_end = now + timedelta(days=23)
    calendar_start = datetime(now.year, now.month, 1, tzinfo=UTC)

    with TestSession() as db:
        subscription = db.scalar(
            select(Subscription).where(Subscription.workspace_id == workspace_id)
        )
        assert subscription is not None
        subscription.current_period_start = billing_start
        subscription.current_period_end = billing_end
        db.commit()

        assert current_period_start(db, workspace_id, "pro", now) == billing_start
        assert current_period_start(db, workspace_id, "free", now) == calendar_start
        assert (
            current_period_start(db, workspace_id, "pro", billing_start - timedelta(seconds=1))
            == datetime(
                (billing_start - timedelta(seconds=1)).year,
                (billing_start - timedelta(seconds=1)).month,
                1,
                tzinfo=UTC,
            )
        )
