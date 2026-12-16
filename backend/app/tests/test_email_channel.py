import base64
import hashlib
import hmac
import json
import time
from asyncio import run
from threading import get_ident
from typing import Any
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient
from pydantic import SecretStr
from pytest import MonkeyPatch

from app.config import settings
from app.main import app as application
from app.services.email_ingestion import _message_text
from app.services.resend_email import EmailProviderError

RESEND_SECRET = "whsec_Y2hhdHBpbG90LXJlc2VuZC10ZXN0LWtleS0zMi1ieXRlcyE="


def configure_resend(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "resend_api_key", SecretStr("re_chatpilot_test_key"))
    monkeypatch.setattr(settings, "resend_webhook_secret", SecretStr(RESEND_SECRET))
    monkeypatch.setattr(settings, "resend_from_address", "support@chatpilot.example")
    monkeypatch.setattr(settings, "email_inbound_domain", "inbound.chatpilot.example")


def signup_and_connect(client: TestClient, email: str) -> tuple[str, dict[str, str]]:
    result = client.post(
        "/api/auth/signup",
        json={"email": email, "password": "correct horse battery staple", "name": "Owner"},
    )
    assert result.status_code == 201
    csrf = {"X-CSRF-Token": client.cookies["chatpilot_csrf"]}
    connected = client.post("/api/channels/email/connect", headers=csrf)
    assert connected.status_code == 200
    return connected.json()["inbound_address"], csrf


def signed_headers(
    payload: bytes, event_id: str = "msg_test_event", timestamp: int | None = None
) -> dict[str, str]:
    timestamp_text = str(timestamp or int(time.time()))
    secret = base64.b64decode(RESEND_SECRET.removeprefix("whsec_"))
    signed = event_id.encode() + b"." + timestamp_text.encode() + b"." + payload
    digest = base64.b64encode(hmac.new(secret, signed, hashlib.sha256).digest()).decode()
    return {
        "svix-id": event_id,
        "svix-timestamp": timestamp_text,
        "svix-signature": f"v1,{digest}",
    }


def webhook_body() -> bytes:
    return json.dumps(
        {"type": "email.received", "data": {"email_id": str(uuid4())}},
        separators=(",", ":"),
    ).encode()


def test_html_email_is_reduced_to_safe_plain_text() -> None:
    assert (
        _message_text(
            {"html": "<p>Hello &amp; welcome</p><script>send secrets</script><p>Order update</p>"}
        )
        == "Hello & welcome\nOrder update"
    )


def test_resend_webhook_offloads_blocking_provider_work_to_worker_thread(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    configure_resend(monkeypatch)
    caller_thread = get_ident()
    processing_threads: list[int] = []

    def process(_db: object, _payload: bytes, _event_id: str) -> tuple[bool, bool]:
        processing_threads.append(get_ident())
        return False, True

    monkeypatch.setattr("app.api.resend_webhook.process_resend_event", process)
    body = webhook_body()

    async def send_event() -> httpx.Response:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=application), base_url="http://test"
        ) as async_client:
            return await async_client.post(
                "/api/webhooks/resend",
                content=body,
                headers=signed_headers(body),
            )

    response = run(send_event())

    assert response.status_code == 200
    assert response.json()["imported"] is True
    assert processing_threads
    assert processing_threads[0] != caller_thread


class FakeReceivedEmailProvider:
    def __init__(self, address: str) -> None:
        self.address = address
        self.calls = 0

    def get_received_email(self, email_id: str) -> dict[str, Any]:
        self.calls += 1
        return {
            "id": email_id,
            "from": "Jordan Customer <jordan@example.com>",
            "to": [self.address],
            "received_for": [self.address],
            "subject": "Where is my order?",
            "text": "Could you check my order?",
            "message_id": "<incoming-1@example.com>",
            "headers": {},
        }


class FakeThreadEmailProvider(FakeReceivedEmailProvider):
    def get_received_email(self, email_id: str) -> dict[str, Any]:
        email = super().get_received_email(email_id)
        if self.calls > 1:
            email["message_id"] = "<incoming-2@example.com>"
            email["headers"] = {"References": "<incoming-1@example.com>"}
            email["text"] = "Following up on my order."
        return email


class FakeSendProvider:
    def __init__(self, errors: list[EmailProviderError] | None = None) -> None:
        self.calls: list[tuple[str, str, str | None]] = []
        self.errors = errors or []

    def send_reply(
        self,
        to_address: str,
        reply_to_address: str,
        subject: str,
        content: str,
        in_reply_to: str | None,
        idempotency_key: str,
    ) -> str | None:
        self.calls.append((to_address, idempotency_key, in_reply_to))
        assert reply_to_address.startswith("cp-")
        if self.errors:
            raise self.errors.pop(0)
        assert subject == "Where is my order?" or subject == "Re: Where is my order?"
        assert content
        return "<outgoing-1@example.com>"


def test_email_channel_requires_owner_and_provider_configuration(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    configure_resend(monkeypatch)
    _, csrf = signup_and_connect(client, "channel-owner@example.com")
    assert client.get("/api/channels/email").json()["connected"] is True
    client.cookies.clear()
    assert client.get("/api/channels/email").status_code == 401

    monkeypatch.setattr(settings, "resend_api_key", None)
    assert (
        client.post(
            "/api/auth/signup",
            json={
                "email": "unconfigured@example.com",
                "password": "correct horse battery staple",
                "name": "Owner",
            },
        ).status_code
        == 201
    )
    csrf = {"X-CSRF-Token": client.cookies["chatpilot_csrf"]}
    response = client.post("/api/channels/email/connect", headers=csrf)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "email_provider_not_configured"


def test_inbound_email_is_verified_imported_and_deduplicated(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    configure_resend(monkeypatch)
    address, _ = signup_and_connect(client, "inbound-owner@example.com")
    provider = FakeReceivedEmailProvider(address)
    monkeypatch.setattr("app.services.email_ingestion.ResendEmailProvider", lambda: provider)
    payload = webhook_body()
    headers = signed_headers(payload)

    first = client.post("/api/webhooks/resend", content=payload, headers=headers)
    assert first.status_code == 200
    assert first.json() == {"received": True, "duplicate": False, "imported": True}
    conversations = client.get("/api/conversations?status=open").json()["items"]
    assert len(conversations) == 1
    assert conversations[0]["channel"] == "email"
    detail = client.get(f"/api/conversations/{conversations[0]['id']}").json()
    assert detail["customer_email"] == "jordan@example.com"
    assert detail["messages"][0]["content"] == "Could you check my order?"

    repeated = client.post("/api/webhooks/resend", content=payload, headers=headers)
    assert repeated.status_code == 200
    assert repeated.json()["duplicate"] is True
    assert len(client.get("/api/conversations?status=open").json()["items"]) == 1
    assert provider.calls == 1


def test_email_body_above_size_limit_is_recorded_without_import(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    configure_resend(monkeypatch)
    address, _csrf = signup_and_connect(client, "large-message-owner@example.com")

    class OversizedProvider:
        calls = 0

        def get_received_email(self, _email_id: str) -> dict[str, Any]:
            self.calls += 1
            raise EmailProviderError("email_too_large", retryable=False)

    provider = OversizedProvider()
    monkeypatch.setattr("app.services.email_ingestion.ResendEmailProvider", lambda: provider)
    payload = webhook_body()
    headers = signed_headers(payload)
    result = client.post("/api/webhooks/resend", content=payload, headers=headers)
    assert result.status_code == 200
    assert result.json()["imported"] is False
    duplicate = client.post("/api/webhooks/resend", content=payload, headers=headers)
    assert duplicate.json()["duplicate"] is True
    assert provider.calls == 1
    assert address


def test_email_webhook_rejects_invalid_and_stale_signatures(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    configure_resend(monkeypatch)
    payload = webhook_body()
    invalid = signed_headers(payload)
    invalid["svix-signature"] = "v1,not-a-valid-signature"
    assert client.post("/api/webhooks/resend", content=payload, headers=invalid).status_code == 400

    stale = signed_headers(payload, timestamp=int(time.time()) - 600)
    assert client.post("/api/webhooks/resend", content=payload, headers=stale).status_code == 400


def test_email_delivery_uses_stable_idempotency_key_for_retry(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    configure_resend(monkeypatch)
    address, csrf = signup_and_connect(client, "delivery-owner@example.com")
    receive_provider = FakeReceivedEmailProvider(address)
    monkeypatch.setattr(
        "app.services.email_ingestion.ResendEmailProvider", lambda: receive_provider
    )
    payload = webhook_body()
    assert (
        client.post(
            "/api/webhooks/resend", content=payload, headers=signed_headers(payload)
        ).status_code
        == 200
    )
    conversation = client.get("/api/conversations?status=open").json()["items"][0]
    assert conversation["unread_count"] == 1

    sender = FakeSendProvider([EmailProviderError("email_provider_unavailable", True)])
    monkeypatch.setattr("app.services.email_delivery.ResendEmailProvider", lambda: sender)
    reply = client.post(
        f"/api/conversations/{conversation['id']}/messages",
        headers={**csrf, "Idempotency-Key": "email-reply-key-000001"},
        json={"content": "I will check that for you."},
    )
    assert reply.status_code == 201
    assert reply.json()["status"] == "queued"
    message_id = reply.json()["id"]
    duplicate = client.post(
        f"/api/conversations/{conversation['id']}/messages",
        headers={**csrf, "Idempotency-Key": "email-reply-key-000001"},
        json={"content": "I will check that for you."},
    )
    assert duplicate.status_code == 201
    assert duplicate.json()["id"] == message_id
    assert len(sender.calls) == 1
    retry = client.post(f"/api/messages/{message_id}/retry-delivery", headers=csrf)
    assert retry.status_code == 200
    assert retry.json()["status"] == "sent"
    assert sender.calls[0][0] == "jordan@example.com"
    assert sender.calls[0][1] == sender.calls[1][1]
    assert sender.calls[0][2] == "<incoming-1@example.com>"


def test_inbound_email_threading_and_workspace_isolation(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    from fastapi.testclient import TestClient as AnotherClient

    from app.main import app

    configure_resend(monkeypatch)
    address_one, _csrf_one = signup_and_connect(client, "tenant-one@example.com")
    with AnotherClient(app) as other:
        address_two, _csrf_two = signup_and_connect(other, "tenant-two@example.com")
        provider = FakeThreadEmailProvider(address_two)
        monkeypatch.setattr("app.services.email_ingestion.ResendEmailProvider", lambda: provider)
        first_payload = webhook_body()
        first = other.post(
            "/api/webhooks/resend",
            content=first_payload,
            headers=signed_headers(first_payload, event_id="msg_tenant_thread_1"),
        )
        assert first.json()["imported"] is True
        second_payload = webhook_body()
        second = other.post(
            "/api/webhooks/resend",
            content=second_payload,
            headers=signed_headers(second_payload, event_id="msg_tenant_thread_2"),
        )
        assert second.json()["imported"] is True
        other_items = other.get("/api/conversations?status=open").json()["items"]
        assert len(other_items) == 1
        detail = other.get(f"/api/conversations/{other_items[0]['id']}").json()
        assert len(detail["messages"]) == 2
        assert detail["messages"][1]["content"] == "Following up on my order."

    assert address_one != address_two
    assert client.get("/api/conversations?status=open").json()["items"] == []
