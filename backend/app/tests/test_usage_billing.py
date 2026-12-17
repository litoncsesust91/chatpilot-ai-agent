from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.db import get_db
from app.main import app
from app.models.membership import Membership
from app.models.usage_billing import MessageUsageEvent
from app.services.usage_billing import record_message_usage


def signup(client: TestClient, email: str, workspace: str) -> None:
    response = client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "a-very-strong-password-123",
            "name": email.split("@", maxsplit=1)[0],
            "workspace_name": workspace,
        },
    )
    assert response.status_code == 201


def _rate_card_payload(period: str) -> dict[str, object]:
    rates: list[dict[str, object]] = []
    for plan in ("free", "pro"):
        for meter in ("ai_draft", "sms", "email"):
            rates.append(
                {
                    "plan": plan,
                    "meter": meter,
                    "unit_price_micros": 1_000_000,
                    "included_units": 0,
                    "billable_outcomes": ["completed"] if meter == "ai_draft" else ["accepted"],
                }
            )
    return {"effective_month": period, "currency": "USD", "rates": rates}


def test_workspace_and_platform_views_share_usage_calculation(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.config import settings

    assert client.get("/api/platform/session").status_code == 401
    monkeypatch.setattr(settings, "platform_admin_emails", "")
    signup(client, "owner@example.com", "Workspace One")
    now = datetime.now(UTC)
    period = f"{now.year:04d}-{now.month:02d}"

    denied = client.get("/api/platform/control-room")
    assert denied.status_code == 403
    assert client.get("/api/platform/session").status_code == 403
    monkeypatch.setattr(settings, "platform_admin_emails", "owner@example.com")
    from app.services.platform_access import is_platform_admin

    assert is_platform_admin("owner@example.com")

    created = client.post(
        "/api/platform/billing/rate-cards",
        json=_rate_card_payload(period),
        headers={"X-CSRF-Token": client.cookies.get("chatpilot_csrf", "")},
    )
    assert created.status_code == 201
    assert created.json()["version"] == 1

    database = next(app.dependency_overrides[get_db]())
    try:
        context = client.get("/api/auth/me").json()
        workspace_id = context["workspace"]["id"]
        record_message_usage(
            database,
            workspace_id=workspace_id,
            event_key="test-email-event",
            channel="email",
            purpose="customer_reply",
            provider="resend",
            outcome="accepted",
            provider_message_id="resend-message-1",
            occurred_at=now,
        )
        database.commit()
    finally:
        database.close()

    workspace_preview = client.get(f"/api/usage/billing?period={period}")
    assert workspace_preview.status_code == 200
    preview = workspace_preview.json()
    assert preview["configured"] is True
    assert preview["total_micros"] == 1_000_000
    assert preview["message_count"] == 1

    central = client.get(f"/api/platform/control-room?period={period}&search=Workspace%20One")
    assert central.status_code == 200
    row = central.json()["workspaces"][0]
    assert row["billing"]["calculation_id"] == preview["calculation_id"]
    assert row["billing"]["total_micros"] == preview["total_micros"]
    assert row["filtered_message_groups"] == [
        {
            "channel": "email",
            "purpose": "customer_reply",
            "provider": "resend",
            "outcome": "accepted",
            "quantity": 1,
            "provider_cost_micros": 0,
        }
    ]
    assert central.json()["summary"]["workspace_count"] == 1
    assert central.json()["summary"]["total_micros"] == preview["total_micros"]
    assert central.json()["summary"]["filtered_message_count"] == 1

    filtered = client.get(
        f"/api/platform/control-room?period={period}&provider=twilio"
    )
    assert filtered.status_code == 200
    filtered_row = filtered.json()["workspaces"][0]
    assert filtered_row["filtered_message_groups"] == []
    assert filtered_row["billing"]["message_groups"] == preview["message_groups"]
    assert filtered_row["billing"]["total_micros"] == preview["total_micros"]
    assert filtered.json()["summary"]["filtered_message_count"] == 0

    signup(client, "owner2@example.com", "Workspace Two")
    monkeypatch.setattr(settings, "platform_admin_emails", "owner@example.com,owner2@example.com")
    all_workspaces = client.get(f"/api/platform/control-room?period={period}&limit=1")
    assert all_workspaces.status_code == 200
    assert len(all_workspaces.json()["workspaces"]) == 1
    assert all_workspaces.json()["summary"]["workspace_count"] == 2
    assert all_workspaces.json()["summary"]["total_micros"] == preview["total_micros"]
    assert all_workspaces.json()["summary"]["message_count"] == 1


def test_scheduled_rate_card_uses_latest_effective_month_even_if_created_earlier(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.config import settings

    monkeypatch.setattr(settings, "platform_admin_emails", "owner@example.com")
    signup(client, "owner@example.com", "Scheduled Rates")
    now = datetime.now(UTC)
    current_month = datetime(now.year, now.month, 1, tzinfo=UTC)
    if current_month.month == 12:
        next_month = datetime(current_month.year + 1, 1, 1, tzinfo=UTC)
    else:
        next_month = datetime(current_month.year, current_month.month + 1, 1, tzinfo=UTC)
    future_period = next_month.strftime("%Y-%m")
    current_period = current_month.strftime("%Y-%m")
    csrf = {"X-CSRF-Token": client.cookies.get("chatpilot_csrf", "")}

    future = client.post(
        "/api/platform/billing/rate-cards",
        json=_rate_card_payload(future_period),
        headers=csrf,
    )
    current = client.post(
        "/api/platform/billing/rate-cards",
        json=_rate_card_payload(current_period),
        headers=csrf,
    )
    assert future.status_code == current.status_code == 201
    assert future.json()["version"] < current.json()["version"]

    preview = client.get(f"/api/usage/billing?period={future_period}")
    assert preview.status_code == 200
    assert preview.json()["rate_card"]["id"] == future.json()["id"]


def test_workspace_member_cannot_read_billing_preview(client: TestClient) -> None:
    signup(client, "member-role@example.com", "Member Workspace")
    workspace_id = client.get("/api/workspace").json()["id"]
    with next(app.dependency_overrides[get_db]()) as db:
        membership = db.scalar(
            select(Membership).where(Membership.workspace_id == workspace_id)
        )
        assert membership is not None
        membership.role = "member"
        db.commit()

    response = client.get("/api/usage/billing")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "owner_required"


def test_platform_admin_control_room_does_not_require_workspace_membership(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.config import settings

    monkeypatch.setattr(settings, "platform_admin_emails", "operator@example.com")
    signup(client, "operator@example.com", "Temporary Workspace")
    with next(app.dependency_overrides[get_db]()) as db:
        membership = db.scalar(select(Membership))
        assert membership is not None
        db.delete(membership)
        db.commit()

    response = client.get("/api/platform/control-room")
    assert response.status_code == 200
    assert response.json()["summary"]["workspace_count"] == 1
    session = client.get("/api/platform/session")
    assert session.status_code == 200
    assert session.json()["platform_admin"] is True


def test_message_usage_event_key_is_idempotent_and_only_updates_status(client: TestClient) -> None:
    signup(client, "ledger@example.com", "Ledger Workspace")
    workspace_id = client.get("/api/auth/me").json()["workspace"]["id"]
    database = next(app.dependency_overrides[get_db]())
    try:
        first = record_message_usage(
            database,
            workspace_id=workspace_id,
            event_key="reply-1",
            channel="email",
            purpose="customer_reply",
            provider="resend",
            outcome="unknown",
        )
        first_id = first.id
        record_message_usage(
            database,
            workspace_id=workspace_id,
            event_key="reply-1",
            channel="email",
            purpose="customer_reply",
            provider="resend",
            outcome="accepted",
            provider_message_id="provider-1",
        )
        database.commit()
        count = database.scalar(
            select(func.count()).select_from(MessageUsageEvent).where(
                MessageUsageEvent.workspace_id == workspace_id
            )
        )
        event = database.get(MessageUsageEvent, first_id)
        assert count == 1
        assert event is not None and event.outcome == "accepted"
        assert event.provider_message_id == "provider-1"
        assert not hasattr(event, "recipient")
    finally:
        database.close()
