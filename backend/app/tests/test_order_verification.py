from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from app.config import settings
from app.models.conversation import Conversation
from app.models.shopify import (
    OrderVerificationChallenge,
    ShopifyConnection,
    ShopifyCustomerConversation,
    ShopifyOrderConversation,
)
from app.models.usage_billing import MessageUsageEvent
from app.models.workspace import Workspace
from app.services.order_verification import (
    GENERIC_VERIFICATION_REPLY,
    cleanup_expired_order_verification_challenges,
    intercept_verification_reply,
    lookup_order_for_conversation,
)
from app.services.shopify_oauth import encrypt_shopify_token
from app.services.verification_delivery import CodeDeliveryResult
from app.tests.conftest import TestSession


class FakeResponse:
    status_code = 200
    headers: dict[str, str] = {}
    content = b"{}"

    def __init__(self, result: dict[str, Any]) -> None:
        self.result = result
        self.content = str(result).encode()

    def json(self) -> dict[str, Any]:
        return self.result


def _create_shopify_conversation(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> tuple[str, str]:
    signup = client.post(
        "/api/auth/signup",
        json={
            "email": "order-owner@example.com",
            "password": "correct horse battery staple",
            "name": "Order owner",
        },
    )
    assert signup.status_code == 201
    workspace_id = client.get("/api/workspace").json()["id"]
    monkeypatch.setattr(settings, "shopify_enabled", True)
    monkeypatch.setattr(settings, "shopify_api_version", "2026-10")
    monkeypatch.setattr(
        settings,
        "shopify_token_encryption_key",
        SecretStr("MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="),
    )
    monkeypatch.setattr(settings, "resend_api_key", SecretStr("resend-test-key"))
    monkeypatch.setattr(settings, "resend_from_address", "support@chatpilot.example")
    conversation_id = "order-conversation-1"
    with TestSession() as db:
        workspace = db.get(Workspace, workspace_id)
        assert workspace is not None
        workspace.order_verification_method = "email"
        connection = ShopifyConnection(
            workspace_id=workspace_id,
            shop_domain="demo-store.myshopify.com",
            shop_name="demo-store",
            token_encrypted=encrypt_shopify_token("shopify-test-token"),
            scopes=["read_orders"],
            status="connected",
        )
        conversation = Conversation(
            id=conversation_id,
            workspace_id=workspace_id,
            customer_name="Customer",
            customer_email="supporter@example.com",
            subject="Order status",
            channel="email",
            status="open",
        )
        db.add_all([connection, conversation])
        db.commit()
    return workspace_id, conversation_id


def test_order_verification_sends_code_out_of_band_and_hides_contact_and_code(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace_id, conversation_id = _create_shopify_conversation(client, monkeypatch)
    calls: list[str] = []

    def fake_graphql(url: str, **kwargs: object) -> FakeResponse:
        assert url.startswith("https://demo-store.myshopify.com/admin/api/2026-10/graphql.json")
        assert kwargs["headers"]["X-Shopify-Access-Token"] == "shopify-test-token"  # type: ignore[index]
        query = kwargs["json"]["query"]  # type: ignore[index]
        if "FindOrderCandidate" in query:
            return FakeResponse(
                {
                    "data": {
                        "orders": {
                            "edges": [
                                {
                                    "node": {
                                        "id": "gid://shopify/Order/101",
                                        "name": "#1001",
                                        "email": "buyer@example.com",
                                        "phone": "+12025550123",
                                        "customer": {"id": "gid://shopify/Customer/303"},
                                    }
                                }
                            ]
                        }
                    }
                }
            )
        return FakeResponse(
            {
                "data": {
                    "node": {
                        "id": "gid://shopify/Order/101",
                        "name": "#1001",
                        "createdAt": "2026-12-01T12:00:00Z",
                        "displayFulfillmentStatus": "FULFILLED",
                        "displayFinancialStatus": "PAID",
                    }
                }
            }
        )

    monkeypatch.setattr(httpx, "post", fake_graphql)

    def fake_delivery(method: str, destination: str, code: str, key: str) -> CodeDeliveryResult:
        assert method == "email"
        assert destination == "buyer@example.com"
        assert key.startswith("order-verification:")
        calls.append(code)
        return CodeDeliveryResult("resend", "re_test_message")

    with TestSession() as db:
        conversation = db.get(Conversation, conversation_id)
        assert conversation is not None
        result = lookup_order_for_conversation(
            db,
            workspace_id=workspace_id,
            conversation=conversation,
            order_reference="#1001",
            deliver=fake_delivery,
        )
        assert result == {"status": "verification_required"}
        assert len(calls) == 1
        challenge = db.scalar(select(OrderVerificationChallenge))
        assert challenge is not None
        challenge_id = challenge.id
        assert challenge.status == "pending"
        assert challenge.code_hash != calls[0]
        assert db.scalar(select(ShopifyOrderConversation.id)) is not None
        assert db.scalar(select(ShopifyCustomerConversation.id)) is not None
        assert "buyer@example.com" not in challenge.sender_external_id
        assert "buyer@example.com" not in str(
            db.scalar(select(MessageUsageEvent))
        )

        # A repeated draft while the code is pending cannot send another message.
        second = lookup_order_for_conversation(
            db,
            workspace_id=workspace_id,
            conversation=conversation,
            order_reference="#1001",
            deliver=fake_delivery,
        )
        assert second == {"status": "verification_required"}
        assert len(calls) == 1

        other_conversation = Conversation(
            id="other-conversation",
            workspace_id=workspace_id,
            channel=conversation.channel,
            channel_account_id=conversation.channel_account_id,
            customer_external_id=conversation.customer_external_id,
            customer_email=conversation.customer_email,
        )
        assert not intercept_verification_reply(
            db,
            workspace_id=workspace_id,
            conversation=other_conversation,
            sender_external_id="supporter@example.com",
            text=calls[0],
        )
        assert challenge.status == "pending"

        assert intercept_verification_reply(
            db,
            workspace_id=workspace_id,
            conversation=conversation,
            sender_external_id="supporter@example.com",
            text=calls[0],
        )
        assert challenge.status == "verified"
        assert calls[0] not in challenge.code_hash
        assert intercept_verification_reply(
            db,
            workspace_id=workspace_id,
            conversation=conversation,
            sender_external_id="supporter@example.com",
            text=f"My code is {calls[0]}",
        )

        verified = lookup_order_for_conversation(
            db,
            workspace_id=workspace_id,
            conversation=conversation,
            order_reference="#1001",
            deliver=fake_delivery,
        )
        assert verified["status"] == "available"
        assert verified["facts"] == {
            "order_number": "#1001",
            "fulfillment_status": "FULFILLED",
            "payment_status": "PAID",
            "created_at": "2026-12-01T12:00:00Z",
        }
        assert "buyer@example.com" not in str(verified)
        assert GENERIC_VERIFICATION_REPLY
        challenge.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        db.commit()
        cleanup_expired_order_verification_challenges(db)
        db.refresh(challenge)
        assert challenge.status == "verified"
        assert challenge.order_id == ""
        challenge.created_at = datetime.now(UTC) - timedelta(hours=2)
        db.commit()
        cleanup_expired_order_verification_challenges(db)
        db.expire_all()
        assert db.get(OrderVerificationChallenge, challenge_id) is None


def test_unmatched_or_malformed_order_references_do_not_create_challenges(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace_id, conversation_id = _create_shopify_conversation(client, monkeypatch)
    monkeypatch.setattr(
        httpx,
        "post",
        lambda *_args, **_kwargs: FakeResponse(
            {"data": {"orders": {"edges": []}}}
        ),
    )
    with TestSession() as db:
        conversation = db.get(Conversation, conversation_id)
        assert conversation is not None
        result = lookup_order_for_conversation(
            db,
            workspace_id=workspace_id,
            conversation=conversation,
            order_reference="not a valid reference",
        )
        assert result == {"status": "verification_required"}
        assert db.scalar(select(OrderVerificationChallenge)) is None


def test_shopify_disconnect_deletes_verified_order_challenges(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace_id, conversation_id = _create_shopify_conversation(client, monkeypatch)
    with TestSession() as db:
        connection = db.scalar(
            select(ShopifyConnection).where(ShopifyConnection.workspace_id == workspace_id)
        )
        assert connection is not None
        challenge = OrderVerificationChallenge(
            workspace_id=workspace_id,
            connection_id=connection.id,
            conversation_id=conversation_id,
            channel="email",
            channel_account_id=None,
            sender_external_id="safe-sender-hash",
            order_id="gid://shopify/Order/101",
            method="email",
            code_hash="safe-code-hash",
            status="verified",
            attempt_count=1,
            expires_at=datetime.now(UTC) + timedelta(minutes=5),
        )
        db.add(challenge)
        db.commit()
        challenge_id = challenge.id

    response = client.delete(
        "/api/shopify/connection",
        headers={"X-CSRF-Token": client.cookies.get("chatpilot_csrf", "")},
    )
    assert response.status_code == 204
    with TestSession() as db:
        assert db.get(OrderVerificationChallenge, challenge_id) is None
        connection = db.scalar(
            select(ShopifyConnection).where(ShopifyConnection.workspace_id == workspace_id)
        )
        assert connection is not None
        assert connection.status == "disconnected"
