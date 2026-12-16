import base64
import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import SecretStr
from pytest import MonkeyPatch, raises
from sqlalchemy import select

from app.config import settings
from app.models.channel_account import ChannelAccount
from app.models.channel_delivery_failure import ChannelDeliveryFailure
from app.models.channel_webhook_event import ChannelWebhookEvent
from app.models.conversation import Conversation, Message
from app.services.channel_delivery import deliver_channel_message
from app.services.meta_channels import (
    MetaProviderError,
    complete_whatsapp_signup,
    decrypt_access_token,
    encrypt_access_token,
    meta_oauth_ready,
    oauth_url,
    send_channel_text,
    verify_meta_signature,
)
from app.services.meta_ingestion import (
    _customer_display_name,
    _is_click_to_message_ad,
    _social_message_events,
    _whatsapp_events,
    process_meta_event,
)
from app.tests.conftest import TestSession


def signup(client: TestClient, email: str) -> str:
    response = client.post(
        "/api/auth/signup",
        json={"email": email, "password": "correct horse battery staple", "name": "Owner"},
    )
    assert response.status_code == 201
    workspace_id: str = client.get("/api/auth/me").json()["workspace"]["id"]
    return workspace_id


def test_meta_webhook_signature_uses_app_secret(monkeypatch: MonkeyPatch) -> None:
    secret = "meta-test-app-secret"
    monkeypatch.setattr(settings, "meta_app_secret", SecretStr(secret))
    body = b'{"object":"page"}'
    signature = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

    assert verify_meta_signature(body, f"sha256={signature}")
    assert not verify_meta_signature(body + b"!", f"sha256={signature}")
    assert not verify_meta_signature(body, "sha1=bad")


def test_meta_webhook_signature_rejects_blank_app_secret(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "meta_app_secret", None)

    assert not verify_meta_signature(b'{"object":"page"}', "sha256=anything")


def test_meta_oauth_requests_only_permissions_used_by_channel_workflows(
    monkeypatch: MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "meta_app_id", "meta-app-id")
    monkeypatch.setattr(settings, "meta_callback_url", "https://chatpilot.example/callback")
    monkeypatch.setattr("app.services.meta_channels.require_meta_oauth", lambda: None)

    facebook_scopes = set(
        parse_qs(urlsplit(oauth_url("facebook", "facebook-state")).query)["scope"][0].split(",")
    )
    instagram_scopes = set(
        parse_qs(urlsplit(oauth_url("instagram", "instagram-state")).query)["scope"][0].split(",")
    )

    assert facebook_scopes == {"pages_show_list", "pages_manage_metadata", "pages_messaging"}
    assert instagram_scopes == {"instagram_business_basic", "instagram_business_manage_messages"}


def test_meta_token_encryption_round_trips_and_rejects_tampering(
    monkeypatch: MonkeyPatch,
) -> None:
    key = base64.urlsafe_b64encode(b"0123456789abcdef0123456789abcdef").decode("ascii")
    monkeypatch.setattr(settings, "meta_app_id", "meta-app-id")
    monkeypatch.setattr(settings, "meta_app_secret", SecretStr("meta-app-secret"))
    monkeypatch.setattr(settings, "meta_callback_url", "https://chatpilot.example/oauth/callback")
    monkeypatch.setattr(settings, "meta_token_encryption_key", SecretStr(key))

    assert meta_oauth_ready()
    ciphertext = encrypt_access_token("provider-access-token")
    assert ciphertext.startswith("v1:")
    assert ciphertext != "provider-access-token"
    assert decrypt_access_token(ciphertext) == "provider-access-token"

    payload = bytearray(base64.urlsafe_b64decode(ciphertext[3:].encode("ascii")))
    payload[-1] ^= 1
    tampered = "v1:" + base64.urlsafe_b64encode(payload).decode("ascii")
    with raises(MetaProviderError) as error:
        decrypt_access_token(tampered)
    assert error.value.code == "stored_token_invalid"


def test_meta_webhook_imports_and_deduplicates_messenger_messages(client: TestClient) -> None:
    workspace_id = signup(client, "meta-webhook-owner@example.com")
    account_id = str(uuid4())
    with TestSession() as db:
        db.add(
            ChannelAccount(
                id=account_id,
                workspace_id=workspace_id,
                provider="facebook",
                external_account_id="page-123",
                display_name="Northwind Page",
                access_token_encrypted="encrypted",
            )
        )
        db.commit()

    body = json.dumps(
        {
            "object": "page",
            "entry": [
                {
                    "id": "page-123",
                    "messaging": [
                        {
                            "sender": {"id": "customer-456", "name": "Jordan Lee"},
                            "timestamp": 1797358717000,
                            "message": {
                                "mid": "mid.001",
                                "text": "Where is my order?",
                                "referral": {"source": "ADS", "ad_id": "ad-123"},
                            },
                        }
                    ],
                }
            ],
        }
    ).encode()

    with TestSession() as db:
        assert process_meta_event(db, body) == (1, 1)
        assert process_meta_event(db, body) == (1, 0)
        conversations = db.scalars(select(Conversation)).all()
        messages = db.scalars(select(Message)).all()
        events = db.scalars(select(ChannelWebhookEvent)).all()
        assert len(conversations) == 1
        assert conversations[0].channel == "facebook"
        assert conversations[0].channel_account_id == account_id
        assert conversations[0].customer_external_id == "customer-456"
        assert conversations[0].customer_name == "Jordan Lee"
        assert conversations[0].last_customer_message_at is not None
        assert conversations[0].meta_click_to_message_started_at == (
            conversations[0].last_customer_message_at
        )
        assert conversations[0].unread_count == 1
        assert len(messages) == 1
        assert messages[0].content == "Where is my order?"
        assert messages[0].external_message_id == "mid.001"
        assert len(events) == 1
        conversation_id = conversations[0].id

    response = client.post(
        f"/api/conversations/{conversation_id}/read",
        headers={"X-CSRF-Token": client.cookies["chatpilot_csrf"]},
    )
    assert response.status_code == 204
    with TestSession() as db:
        conversation = db.get(Conversation, conversation_id)
        assert conversation is not None
        assert conversation.unread_count == 0


def test_meta_sender_display_name_uses_provider_fields_then_safe_id_fallback() -> None:
    sender = {"id": "customer-456", "name": "Jordan Lee", "username": "jordan.shop"}

    assert _customer_display_name(sender, "customer-456", "facebook") == "Jordan Lee"
    assert _customer_display_name(sender, "customer-456", "instagram") == "jordan.shop"
    assert _customer_display_name({"id": "customer-456"}, "customer-456", "facebook") == (
        "customer-456"
    )


def test_click_to_message_ad_referral_requires_ads_source_and_ad_id() -> None:
    assert _is_click_to_message_ad({"source": "ADS", "ad_id": "ad-123"})
    assert not _is_click_to_message_ad({"source": "SHORTLINK", "ad_id": "ad-123"})
    assert not _is_click_to_message_ad({"source": "ADS"})
    assert not _is_click_to_message_ad({"source": "ADS", "ad_id": "   "})


def test_social_and_whatsapp_attachment_text_preserves_caption_and_safe_type() -> None:
    social = _social_message_events(
        {
            "id": "page-123",
            "messaging": [
                {
                    "sender": {"id": "customer-456"},
                    "message": {
                        "mid": "mid.with-attachment",
                        "text": "Is this item available?",
                        "attachments": [
                            {"type": "image"},
                            {"type": "unexpected-type"},
                        ],
                    },
                },
                {
                    "sender": {"id": "customer-456"},
                    "timestamp": 1797358718000,
                    "postback": {"mid": "mid.postback", "title": "Track my order"},
                },
            ],
        },
        "facebook",
    )
    whatsapp = _whatsapp_events(
        {
            "changes": [
                {
                    "value": {
                        "metadata": {"phone_number_id": "wa-phone-100"},
                        "messages": [
                            {
                                "from": "8801700000000",
                                "id": "wamid.image-caption",
                                "type": "image",
                                "image": {"caption": "The red one, please."},
                            },
                            {
                                "from": "8801700000000",
                                "id": "wamid.interactive",
                                "type": "interactive",
                                "interactive": {
                                    "button_reply": {"id": "track", "title": "Track order"}
                                },
                            },
                        ],
                    }
                }
            ]
        }
    )

    assert len(social) == 2
    assert "Is this item available?" in social[0]["text"]
    assert "2 attachments (image, file)" in social[0]["text"]
    assert social[1]["message_id"] == "mid.postback"
    assert social[1]["text"] == "Customer selected: Track my order"
    assert "The red one, please." in whatsapp[0]["text"]
    assert "image message" in whatsapp[0]["text"]
    assert whatsapp[1]["text"] == "Customer selected: Track order"


def test_meta_webhook_rejects_bad_signature(client: TestClient, monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "meta_app_secret", SecretStr("meta-test-secret"))

    response = client.post(
        "/api/webhooks/meta",
        content=b'{"object":"page","entry":[]}',
        headers={"X-Hub-Signature-256": "sha256=invalid"},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_webhook_signature"


def test_meta_webhook_verifies_subscription_challenge(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "meta_webhook_verify_token", SecretStr("verify-test-token"))

    response = client.get(
        "/api/webhooks/meta",
        params={
            "hub.mode": "subscribe",
            "hub.verify_token": "verify-test-token",
            "hub.challenge": "challenge-value",
        },
    )

    assert response.status_code == 200
    assert response.text == "challenge-value"


def test_whatsapp_webhook_routes_by_business_phone_number(client: TestClient) -> None:
    workspace_id = signup(client, "whatsapp-webhook-owner@example.com")
    account_id = str(uuid4())
    with TestSession() as db:
        db.add(
            ChannelAccount(
                id=account_id,
                workspace_id=workspace_id,
                provider="whatsapp",
                external_account_id="wa-phone-100",
                display_name="Northwind WhatsApp",
                access_token_encrypted="encrypted",
            )
        )
        db.commit()
        body = json.dumps(
            {
                "object": "whatsapp_business_account",
                "entry": [
                    {
                        "id": "waba-200",
                        "changes": [
                            {
                                "field": "messages",
                                "value": {
                                    "metadata": {"phone_number_id": "wa-phone-100"},
                                    "contacts": [
                                        {"wa_id": "8801700000000", "profile": {"name": "Rina"}}
                                    ],
                                    "messages": [
                                        {
                                            "from": "8801700000000",
                                            "id": "wamid.001",
                                            "timestamp": "1797358717",
                                            "type": "text",
                                            "text": {"body": "Do you ship to Dhaka?"},
                                        }
                                    ],
                                },
                            }
                        ],
                    }
                ],
            }
        ).encode()

        assert process_meta_event(db, body) == (1, 1)
        conversation = db.scalar(select(Conversation))
        assert conversation is not None
        assert conversation.channel == "whatsapp"
        assert conversation.channel_account_id == account_id
        assert conversation.customer_name == "Rina"
        assert conversation.customer_external_id == "8801700000000"

        follow_up = json.loads(body)
        follow_up["entry"][0]["changes"][0]["value"]["contacts"] = []
        follow_up["entry"][0]["changes"][0]["value"]["messages"][0]["id"] = "wamid.002"
        follow_up["entry"][0]["changes"][0]["value"]["messages"][0]["text"]["body"] = (
            "And what about returns?"
        )
        assert process_meta_event(db, json.dumps(follow_up).encode()) == (1, 1)
        db.refresh(conversation)
        assert conversation.customer_name == "Rina"


def test_whatsapp_failure_status_before_send_response_is_applied_afterward(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    workspace_id = signup(client, "whatsapp-status-race@example.com")
    account_id, conversation_id, message_id = (str(uuid4()) for _ in range(3))
    status_body = json.dumps(
        {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "metadata": {"phone_number_id": "wa-status-phone"},
                                "statuses": [{"id": "wamid.status-race", "status": "failed"}],
                            }
                        }
                    ]
                }
            ],
        }
    ).encode()
    monkeypatch.setattr(
        "app.services.channel_delivery.decrypt_access_token", lambda _value: "token"
    )
    monkeypatch.setattr(
        "app.services.channel_delivery.send_channel_text",
        lambda *_args, **_kwargs: "wamid.status-race",
    )
    with TestSession() as db:
        db.add(
            ChannelAccount(
                id=account_id,
                workspace_id=workspace_id,
                provider="whatsapp",
                external_account_id="wa-status-phone",
                display_name="Northwind WhatsApp",
                access_token_encrypted="ciphertext",
            )
        )
        db.commit()
        assert process_meta_event(db, status_body) == (1, 1)
        assert db.query(ChannelDeliveryFailure).count() == 1
        db.add(
            Conversation(
                id=conversation_id,
                workspace_id=workspace_id,
                customer_name="Customer",
                customer_external_id="8801700000000",
                channel="whatsapp",
                channel_account_id=account_id,
                subject="Customer message",
                status="open",
                last_customer_message_at=datetime.now(UTC),
            )
        )
        db.add(
            Message(
                id=message_id,
                conversation_id=conversation_id,
                workspace_id=workspace_id,
                role="human",
                content="Your order is ready.",
                status="queued",
            )
        )
        db.commit()

        sent_message = deliver_channel_message(db, message_id, workspace_id)

        assert sent_message.external_message_id == "wamid.status-race"
        assert sent_message.status == "failed"
        assert sent_message.delivery_error_code == "whatsapp_delivery_failed"
        assert db.query(ChannelDeliveryFailure).count() == 0
        assert process_meta_event(db, status_body) == (1, 0)


def test_channel_delivery_uses_the_conversation_account(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    workspace_id = signup(client, "meta-delivery-owner@example.com")
    account_id = str(uuid4())
    conversation_id = str(uuid4())
    message_id = str(uuid4())
    sent: list[tuple[str, str, str, str, str]] = []

    def fake_send(provider: str, account: str, customer: str, text: str, token: str) -> str:
        sent.append((provider, account, customer, text, token))
        return "external-reply-123"

    monkeypatch.setattr(
        "app.services.channel_delivery.decrypt_access_token", lambda _value: "token"
    )
    monkeypatch.setattr("app.services.channel_delivery.send_channel_text", fake_send)
    with TestSession() as db:
        db.add(
            ChannelAccount(
                id=account_id,
                workspace_id=workspace_id,
                provider="instagram",
                external_account_id="ig-business-123",
                display_name="Northwind IG",
                access_token_encrypted="ciphertext",
            )
        )
        db.add(
            Conversation(
                id=conversation_id,
                workspace_id=workspace_id,
                customer_name="Customer",
                customer_external_id="ig-customer-456",
                channel="instagram",
                channel_account_id=account_id,
                subject="Customer message",
                status="open",
                last_customer_message_at=datetime.now(UTC),
            )
        )
        db.add(
            Message(
                id=message_id,
                conversation_id=conversation_id,
                workspace_id=workspace_id,
                role="agent",
                content="Your order is on the way.",
                status="draft",
            )
        )
        db.commit()

        sent_message = deliver_channel_message(db, message_id, workspace_id)

        assert sent_message.status == "sent"
        assert sent_message.external_message_id == "external-reply-123"
        assert sent == [
            (
                "instagram",
                "ig-business-123",
                "ig-customer-456",
                "Your order is on the way.",
                "token",
            )
        ]


def test_channel_delivery_blocks_expired_reply_windows(client: TestClient) -> None:
    workspace_id = signup(client, "expired-reply-owner@example.com")
    account_id = str(uuid4())
    conversation_id = str(uuid4())
    message_id = str(uuid4())
    with TestSession() as db:
        db.add(
            ChannelAccount(
                id=account_id,
                workspace_id=workspace_id,
                provider="whatsapp",
                external_account_id="wa-phone-123",
                display_name="Northwind WhatsApp",
                access_token_encrypted="ciphertext",
            )
        )
        db.add(
            Conversation(
                id=conversation_id,
                workspace_id=workspace_id,
                customer_name="Customer",
                customer_external_id="8801700000000",
                channel="whatsapp",
                channel_account_id=account_id,
                subject="Customer message",
                status="open",
                last_customer_message_at=datetime.now(UTC) - timedelta(hours=25),
            )
        )
        db.add(
            Message(
                id=message_id,
                conversation_id=conversation_id,
                workspace_id=workspace_id,
                role="human",
                content="Hello",
                status="queued",
            )
        )
        db.commit()

        with raises(HTTPException) as error:
            deliver_channel_message(db, message_id, workspace_id)

        assert error.value.status_code == 409
        detail = error.value.detail
        assert isinstance(detail, dict)
        assert detail.get("code") == "reply_window_expired"


def test_click_to_message_ad_window_allows_social_reply_for_seven_days(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    workspace_id = signup(client, "click-to-message-window@example.com")
    account_id, conversation_id, message_id = (str(uuid4()) for _ in range(3))
    sent: list[bool] = []

    def fake_send(
        _provider: str,
        _account: str,
        _customer: str,
        _text: str,
        _token: str,
        *,
        human_agent_tag: bool = False,
    ) -> str:
        sent.append(human_agent_tag)
        return "click-to-message-reply"

    monkeypatch.setattr(settings, "meta_human_agent_enabled", False)
    monkeypatch.setattr(
        "app.services.channel_delivery.decrypt_access_token", lambda _value: "token"
    )
    monkeypatch.setattr("app.services.channel_delivery.send_channel_text", fake_send)
    six_days_ago = datetime.now(UTC) - timedelta(days=6)
    with TestSession() as db:
        db.add(
            ChannelAccount(
                id=account_id,
                workspace_id=workspace_id,
                provider="facebook",
                external_account_id="page-click-to-message",
                display_name="Northwind Page",
                access_token_encrypted="ciphertext",
            )
        )
        db.add(
            Conversation(
                id=conversation_id,
                workspace_id=workspace_id,
                customer_name="Customer",
                customer_external_id="customer-click-to-message",
                channel="facebook",
                channel_account_id=account_id,
                subject="Ad started conversation",
                status="open",
                last_customer_message_at=six_days_ago,
                meta_click_to_message_started_at=six_days_ago,
            )
        )
        db.add(
            Message(
                id=message_id,
                conversation_id=conversation_id,
                workspace_id=workspace_id,
                role="human",
                content="Following up on your question.",
                status="queued",
            )
        )
        db.commit()

        delivered = deliver_channel_message(db, message_id, workspace_id)

        assert delivered.status == "sent"
        assert sent == [False]


def test_click_to_message_ad_window_expires_after_seven_days(client: TestClient) -> None:
    workspace_id = signup(client, "expired-click-ad-window@example.com")
    account_id, conversation_id, message_id = (str(uuid4()) for _ in range(3))
    eight_days_ago = datetime.now(UTC) - timedelta(days=8)
    with TestSession() as db:
        db.add(
            ChannelAccount(
                id=account_id,
                workspace_id=workspace_id,
                provider="instagram",
                external_account_id="ig-expired-click-ad",
                display_name="Northwind Instagram",
                access_token_encrypted="ciphertext",
            )
        )
        db.add(
            Conversation(
                id=conversation_id,
                workspace_id=workspace_id,
                customer_name="Customer",
                customer_external_id="customer-expired-click-ad",
                channel="instagram",
                channel_account_id=account_id,
                subject="Expired ad window",
                status="open",
                last_customer_message_at=eight_days_ago,
                meta_click_to_message_started_at=eight_days_ago,
            )
        )
        db.add(
            Message(
                id=message_id,
                conversation_id=conversation_id,
                workspace_id=workspace_id,
                role="human",
                content="Following up.",
                status="queued",
            )
        )
        db.commit()

        with raises(HTTPException) as error:
            deliver_channel_message(db, message_id, workspace_id)

        assert error.value.status_code == 409
        assert isinstance(error.value.detail, dict)
        assert error.value.detail.get("code") == "reply_window_expired"


def test_human_agent_window_is_disabled_without_explicit_permission_config(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    workspace_id = signup(client, "human-agent-disabled@example.com")
    monkeypatch.setattr(settings, "meta_human_agent_enabled", False)

    def unexpected_decrypt(_value: str) -> str:
        raise AssertionError("must reject before sending")

    monkeypatch.setattr(
        "app.services.channel_delivery.decrypt_access_token",
        unexpected_decrypt,
    )
    with TestSession() as db:
        for provider in ("facebook", "instagram"):
            account_id, conversation_id, message_id = (str(uuid4()) for _ in range(3))
            db.add(
                ChannelAccount(
                    id=account_id,
                    workspace_id=workspace_id,
                    provider=provider,
                    external_account_id=f"{provider}-human-agent-disabled",
                    display_name=f"Northwind {provider}",
                    access_token_encrypted="ciphertext",
                )
            )
            db.add(
                Conversation(
                    id=conversation_id,
                    workspace_id=workspace_id,
                    customer_name="Customer",
                    customer_external_id=f"{provider}-customer",
                    channel=provider,
                    channel_account_id=account_id,
                    subject="Customer message",
                    status="open",
                    last_customer_message_at=datetime.now(UTC) - timedelta(days=2),
                )
            )
            db.add(
                Message(
                    id=message_id,
                    conversation_id=conversation_id,
                    workspace_id=workspace_id,
                    role="human",
                    content="Following up on your question.",
                    status="queued",
                )
            )
        db.commit()

        for message_id in db.scalars(select(Message.id)).all():
            with raises(HTTPException) as error:
                deliver_channel_message(db, message_id, workspace_id)
            detail = error.value.detail
            assert isinstance(detail, dict)
            assert detail.get("code") == "reply_window_expired"


def test_channel_delivery_uses_human_agent_tag_outside_standard_window(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    workspace_id = signup(client, "human-agent-window@example.com")
    account_id, conversation_id, message_id = (str(uuid4()) for _ in range(3))
    sent: list[bool] = []
    monkeypatch.setattr(settings, "meta_human_agent_enabled", True)

    def fake_send(
        _provider: str,
        _account: str,
        _customer: str,
        _text: str,
        _token: str,
        *,
        human_agent_tag: bool = False,
    ) -> str:
        sent.append(human_agent_tag)
        return "human-agent-reply"

    monkeypatch.setattr(
        "app.services.channel_delivery.decrypt_access_token", lambda _value: "token"
    )
    monkeypatch.setattr("app.services.channel_delivery.send_channel_text", fake_send)
    with TestSession() as db:
        db.add(
            ChannelAccount(
                id=account_id,
                workspace_id=workspace_id,
                provider="instagram",
                external_account_id="ig-human-agent",
                display_name="Northwind IG",
                access_token_encrypted="ciphertext",
            )
        )
        db.add(
            Conversation(
                id=conversation_id,
                workspace_id=workspace_id,
                customer_name="Customer",
                customer_external_id="ig-customer-1",
                channel="instagram",
                channel_account_id=account_id,
                subject="Customer message",
                status="open",
                last_customer_message_at=datetime.now(UTC) - timedelta(days=3),
            )
        )
        db.add(
            Message(
                id=message_id,
                conversation_id=conversation_id,
                workspace_id=workspace_id,
                role="human",
                content="I have an update for you.",
                status="queued",
            )
        )
        db.commit()

        sent_message = deliver_channel_message(db, message_id, workspace_id)

        assert sent_message.status == "sent"
        assert sent == [True]


def test_instagram_rejects_text_over_1000_utf8_bytes() -> None:
    with raises(MetaProviderError) as error:
        send_channel_text(
            "instagram", "ig-account", "ig-customer", "é" * 501, "token"
        )

    assert error.value.code == "instagram_message_too_long"


def test_meta_thread_control_rejection_has_specific_delivery_code(
    monkeypatch: MonkeyPatch,
) -> None:
    def reject_send(_url: str, **_kwargs: object) -> httpx.Response:
        return httpx.Response(
            400,
            json={"error": {"code": 100, "error_subcode": 2534037}},
            request=httpx.Request("POST", "https://graph.instagram.com/messages"),
        )

    monkeypatch.setattr("app.services.meta_channels.httpx.post", reject_send)

    with raises(MetaProviderError) as error:
        send_channel_text("instagram", "ig-account", "ig-customer", "Hello", "token")

    assert error.value.code == "meta_thread_control_required"


def test_whatsapp_embedded_signup_uses_business_token_and_registers_phone(
    monkeypatch: MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "meta_app_id", "meta-app-id")
    monkeypatch.setattr(settings, "meta_app_secret", SecretStr("meta-app-secret"))
    monkeypatch.setattr("app.services.meta_channels.require_meta_oauth", lambda: None)
    calls: list[tuple[str, str, dict[str, str] | None]] = []

    def fake_request(
        method: str,
        url: str,
        *,
        params: dict[str, str],
        token: str | None = None,
        json_body: dict[str, str] | None = None,
    ) -> dict[str, object]:
        calls.append((method, url, json_body))
        if url.endswith("/oauth/access_token"):
            assert params["code"] == "signup-code"
            return {"access_token": "business-token"}
        if url.endswith("/phone_numbers"):
            assert token == "business-token"
            return {"data": [{"id": "phone-id"}]}
        if url.endswith("/phone-id"):
            assert token == "business-token"
            return {"id": "phone-id", "display_phone_number": "+15550001111"}
        assert token == "business-token"
        return {"success": True}

    monkeypatch.setattr("app.services.meta_channels._request_json", fake_request)

    account, expires_at = complete_whatsapp_signup(
        "signup-code", "waba-id", "phone-id", "123456"
    )

    assert account == {
        "id": "phone-id",
        "name": "+15550001111",
        "token": "business-token",
        "parent_id": "waba-id",
    }
    assert expires_at is None
    assert len(calls) == 5
    assert calls[-1][1].endswith("/phone-id/register")
    assert calls[-1][2] == {"messaging_product": "whatsapp", "pin": "123456"}


def test_channel_delivery_rejects_a_second_attempt_while_first_is_in_flight(
    client: TestClient,
) -> None:
    workspace_id = signup(client, "in-flight-owner@example.com")
    account_id = str(uuid4())
    conversation_id = str(uuid4())
    message_id = str(uuid4())
    with TestSession() as db:
        db.add(
            ChannelAccount(
                id=account_id,
                workspace_id=workspace_id,
                provider="facebook",
                external_account_id="page-in-flight",
                display_name="Northwind Page",
                access_token_encrypted="ciphertext",
            )
        )
        db.add(
            Conversation(
                id=conversation_id,
                workspace_id=workspace_id,
                customer_name="Customer",
                customer_external_id="customer-456",
                channel="facebook",
                channel_account_id=account_id,
                subject="Customer message",
                status="open",
                last_customer_message_at=datetime.now(UTC),
            )
        )
        db.add(
            Message(
                id=message_id,
                conversation_id=conversation_id,
                workspace_id=workspace_id,
                role="human",
                content="Hello",
                status="queued",
                delivery_attempts=1,
                delivery_started_at=datetime.now(UTC),
            )
        )
        db.commit()

        with raises(HTTPException) as error:
            deliver_channel_message(db, message_id, workspace_id)

        detail = error.value.detail
        assert isinstance(detail, dict)
        assert detail.get("code") == "delivery_in_progress"
