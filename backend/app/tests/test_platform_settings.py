from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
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
    assert client.get("/api/platform/integrations").status_code == 403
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


def test_platform_integrations_report_readiness_without_exposing_secrets(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "platform_admin_emails", "owner@example.com")
    monkeypatch.setattr(settings, "shopify_enabled", True)
    monkeypatch.setattr(settings, "shopify_client_id", "public-client-id")
    monkeypatch.setattr(settings, "shopify_client_secret", SecretStr("private-shopify-secret"))
    monkeypatch.setattr(settings, "shopify_app_url", "https://example.test")
    monkeypatch.setattr(settings, "shopify_app_install_url", "https://example.test/install")
    monkeypatch.setattr(settings, "shopify_callback_url", "https://example.test/callback")
    monkeypatch.setattr(
        settings, "shopify_token_encryption_key", SecretStr("private-encryption-key")
    )
    _signup(client, "owner@example.com")

    response = client.get("/api/platform/integrations")
    assert response.status_code == 200
    assert response.json()["shopify"]["ready"] is True
    assert all(item["configured"] for item in response.json()["shopify"]["requirements"])
    assert "private-shopify-secret" not in response.text
    assert "private-encryption-key" not in response.text


def test_mobile_application_owner_session_can_access_platform_apis(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "platform_admin_emails", "mobile-owner@example.com")
    signup = client.post(
        "/api/mobile/auth/signup",
        json={
            "email": "mobile-owner@example.com",
            "password": "correct horse battery staple",
            "name": "Mobile Owner",
        },
    )
    assert signup.status_code == 201
    headers = {"Authorization": f"Bearer {signup.json()['access_token']}"}

    session = client.get("/api/platform/session", headers=headers)
    assert session.status_code == 200
    assert session.json()["platform_admin"] is True
    assert client.get("/api/platform/integrations", headers=headers).status_code == 200

