from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import settings
from app.db import get_db
from app.main import app
from app.models.auto_acknowledgment import AutoAcknowledgment


def _signup(client: TestClient, email: str) -> dict[str, str]:
    response = client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "correct horse battery staple",
            "name": "Account Owner",
        },
    )
    assert response.status_code == 201
    return {"X-CSRF-Token": client.cookies["chatpilot_csrf"]}


def test_application_owner_updates_defaults_inherited_by_workspace_and_new_ack(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "platform_admin_emails", "owner@example.com")
    csrf = _signup(client, "owner@example.com")

    response = client.put(
        "/api/platform/settings/automatic-acknowledgment",
        headers=csrf,
        json={
            "auto_ack_enabled": True,
            "auto_ack_delay_seconds": 120,
            "auto_ack_message": "Thanks, we received your message.",
        },
    )
    assert response.status_code == 200
    assert response.json() == {
        "auto_ack_enabled": True,
        "auto_ack_delay_seconds": 120,
        "auto_ack_message": "Thanks, we received your message.",
    }

    workspace = client.get("/api/workspace").json()
    assert workspace["auto_ack_use_defaults"] is True
    assert workspace["auto_ack_enabled"] is True
    assert workspace["auto_ack_delay_seconds"] == 120
    assert workspace["auto_ack_message"] == "Thanks, we received your message."

    conversation = client.post(
        "/api/conversations",
        headers=csrf,
        json={
            "customer_name": "Customer",
            "subject": "A question",
            "first_message": "Can you help?",
        },
    )
    assert conversation.status_code == 201
    with next(app.dependency_overrides[get_db]()) as db:
        job = db.scalar(
            select(AutoAcknowledgment).where(
                AutoAcknowledgment.conversation_id == conversation.json()["id"]
            )
        )
        assert job is not None
        assert job.message_content == "Thanks, we received your message."
        assert (job.due_at.replace(tzinfo=UTC) - datetime.now(UTC)).total_seconds() > 100


def test_only_application_owner_can_read_or_update_platform_defaults(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "platform_admin_emails", "operator@example.com")
    csrf = _signup(client, "workspace-owner@example.com")

    read = client.get("/api/platform/settings/automatic-acknowledgment")
    assert read.status_code == 403
    update = client.put(
        "/api/platform/settings/automatic-acknowledgment",
        headers=csrf,
        json={
            "auto_ack_enabled": False,
            "auto_ack_delay_seconds": 90,
            "auto_ack_message": "We received your message.",
        },
    )
    assert update.status_code == 403


def test_workspace_override_is_not_changed_when_platform_defaults_change(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "platform_admin_emails", "owner@example.com")
    csrf = _signup(client, "owner@example.com")
    override = client.patch(
        "/api/workspace",
        headers=csrf,
        json={
            "auto_ack_use_defaults": False,
            "auto_ack_enabled": False,
            "auto_ack_delay_seconds": 240,
            "auto_ack_message": "A workspace-specific message.",
        },
    )
    assert override.status_code == 200

    update_defaults = client.put(
        "/api/platform/settings/automatic-acknowledgment",
        headers=csrf,
        json={
            "auto_ack_enabled": True,
            "auto_ack_delay_seconds": 120,
            "auto_ack_message": "The new owner default.",
        },
    )
    assert update_defaults.status_code == 200
    workspace = client.get("/api/workspace").json()
    assert workspace["auto_ack_use_defaults"] is False
    assert workspace["auto_ack_enabled"] is False
    assert workspace["auto_ack_delay_seconds"] == 240
    assert workspace["auto_ack_message"] == "A workspace-specific message."


def test_invalid_platform_acknowledgment_settings_are_rejected(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "platform_admin_emails", "owner@example.com")
    csrf = _signup(client, "owner@example.com")
    response = client.put(
        "/api/platform/settings/automatic-acknowledgment",
        headers=csrf,
        json={
            "auto_ack_enabled": True,
            "auto_ack_delay_seconds": 10,
            "auto_ack_message": "   ",
        },
    )
    assert response.status_code == 422
