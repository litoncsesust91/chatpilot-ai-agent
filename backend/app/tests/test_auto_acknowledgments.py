from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import settings
from app.models.auto_acknowledgment import AutoAcknowledgment
from app.models.conversation import Message
from app.services.auto_acknowledgments import (
    claim_due_auto_acknowledgment,
    process_auto_acknowledgment,
)
from app.tests.conftest import TestSession


def _create_conversation(client: TestClient, email: str) -> tuple[str, dict[str, str]]:
    signup = client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "correct horse battery staple",
            "name": "Owner",
        },
    )
    assert signup.status_code == 201
    csrf = {"X-CSRF-Token": client.cookies["chatpilot_csrf"]}
    response = client.post(
        "/api/conversations",
        headers=csrf,
        json={
            "customer_name": "Customer",
            "subject": "Order question",
            "first_message": "Where is my order?",
        },
    )
    assert response.status_code == 201
    return response.json()["id"], csrf


def _make_due(job_id: str) -> None:
    with TestSession() as db:
        job = db.get(AutoAcknowledgment, job_id)
        assert job is not None
        job.due_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()


def _process_next_due_job() -> None:
    with TestSession() as db:
        job_id = claim_due_auto_acknowledgment(db)
    assert job_id is not None
    with TestSession() as db:
        process_auto_acknowledgment(db, job_id)


def test_owner_can_override_and_restore_platform_acknowledgment_defaults(
    client: TestClient,
) -> None:
    conversation_id, csrf = _create_conversation(client, "auto-ack-settings@example.com")
    del conversation_id
    defaults = client.get("/api/workspace").json()
    assert defaults["auto_ack_use_defaults"] is True
    assert defaults["auto_ack_delay_seconds"] == settings.auto_ack_default_delay_seconds
    profile_preferences = client.get("/api/auth/me").json()["workspace"]
    assert profile_preferences["auto_ack_use_defaults"] is True
    assert profile_preferences["auto_ack_delay_seconds"] == defaults["auto_ack_delay_seconds"]

    saved = client.patch(
        "/api/workspace",
        headers=csrf,
        json={
            "auto_ack_use_defaults": False,
            "auto_ack_enabled": True,
            "auto_ack_delay_seconds": 120,
            "auto_ack_message": "We received your message.",
        },
    )
    assert saved.status_code == 200
    assert saved.json()["auto_ack_use_defaults"] is False
    assert saved.json()["auto_ack_delay_seconds"] == 120
    assert saved.json()["auto_ack_message"] == "We received your message."

    restored = client.patch(
        "/api/workspace",
        headers=csrf,
        json={
            "auto_ack_use_defaults": True,
            "auto_ack_enabled": None,
            "auto_ack_delay_seconds": None,
            "auto_ack_message": None,
        },
    )
    assert restored.status_code == 200
    assert restored.json()["auto_ack_use_defaults"] is True


def test_due_acknowledgment_is_sent_once_when_no_reply_exists(
    client: TestClient,
) -> None:
    conversation_id, _ = _create_conversation(client, "auto-ack-send@example.com")
    with TestSession() as db:
        job = db.scalar(
            select(AutoAcknowledgment).where(
                AutoAcknowledgment.conversation_id == conversation_id
            )
        )
        assert job is not None
        job_id = job.id
    _make_due(job_id)

    _process_next_due_job()

    with TestSession() as db:
        job = db.get(AutoAcknowledgment, job_id)
        assert job is not None
        assert job.status == "sent"
        automatic_replies = db.scalars(
            select(Message).where(
                Message.conversation_id == conversation_id,
                Message.is_automatic_ack.is_(True),
            )
        ).all()
        assert len(automatic_replies) == 1
        assert automatic_replies[0].status == "sent"
        assert automatic_replies[0].content == settings.auto_ack_default_message


def test_due_acknowledgment_is_skipped_after_human_reply(
    client: TestClient,
) -> None:
    conversation_id, csrf = _create_conversation(client, "auto-ack-skip@example.com")
    with TestSession() as db:
        job = db.scalar(
            select(AutoAcknowledgment).where(
                AutoAcknowledgment.conversation_id == conversation_id
            )
        )
        assert job is not None
        job_id = job.id

    reply = client.post(
        f"/api/conversations/{conversation_id}/messages",
        headers=csrf,
        json={"content": "I will check that for you."},
    )
    assert reply.status_code == 201
    _make_due(job_id)
    _process_next_due_job()

    with TestSession() as db:
        job = db.get(AutoAcknowledgment, job_id)
        assert job is not None
        assert job.status == "skipped"
        automatic_replies = db.scalars(
            select(Message).where(
                Message.conversation_id == conversation_id,
                Message.is_automatic_ack.is_(True),
            )
        ).all()
        assert automatic_replies == []


def test_disabled_platform_default_does_not_schedule_acknowledgment(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "auto_ack_default_enabled", False)
    conversation_id, _ = _create_conversation(client, "auto-ack-disabled@example.com")
    with TestSession() as db:
        job = db.scalar(
            select(AutoAcknowledgment).where(
                AutoAcknowledgment.conversation_id == conversation_id
            )
        )
        assert job is None
