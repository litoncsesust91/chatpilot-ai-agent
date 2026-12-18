import base64
import hashlib
import hmac
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from app.config import settings
from app.models.conversation import Conversation, Message
from app.models.membership import Membership
from app.models.shopify import (
    OrderVerificationChallenge,
    ShopifyConnection,
    ShopifyCustomerConversation,
    ShopifyOrderConversation,
    ShopifyPendingInstallation,
    ShopifyPrivacyRequest,
    ShopifyStaffLink,
)
from app.models.user import User
from app.services.shopify_oauth import (
    ShopifyOAuthError,
    ShopifyTokenBundle,
    _token_bundle,
    decrypt_shopify_token,
    encrypt_shopify_token,
    exchange_shopify_id_token,
    normalize_shop_domain,
    shopify_customer_id_digest,
    verify_shopify_request,
)
from app.tests.conftest import TestSession


def _signed_query(values: dict[str, str], secret: str) -> str:
    message = "&".join(f"{key}={values[key]}" for key in sorted(values))
    signature = hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()
    return urlencode({**values, "hmac": signature})


def _configure_shopify(monkeypatch) -> str:  # type: ignore[no-untyped-def]
    secret = "shopify-test-secret"
    monkeypatch.setattr(settings, "shopify_enabled", True)
    monkeypatch.setattr(settings, "shopify_client_id", "test-client-id")
    monkeypatch.setattr(settings, "shopify_client_secret", SecretStr(secret))
    monkeypatch.setattr(settings, "shopify_app_url", "https://api.example.test/api/shopify/install")
    monkeypatch.setattr(settings, "shopify_app_install_url", "https://apps.shopify.com/chatpilot")
    monkeypatch.setattr(settings, "shopify_callback_url", "https://api.example.test/api/shopify/callback")
    monkeypatch.setattr(
        settings,
        "shopify_token_encryption_key",
        SecretStr("MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="),
    )
    monkeypatch.setattr(settings, "app_base_url", "https://chatpilot.example.test")
    return secret


def test_shopify_domain_validation_and_token_encryption(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    _configure_shopify(monkeypatch)
    assert normalize_shop_domain(" Demo-Store.myshopify.com ") == "demo-store.myshopify.com"
    try:
        normalize_shop_domain("demo.myshopify.com.attacker.example")
    except ShopifyOAuthError as error:
        assert str(error) == "shop_domain_invalid"
    else:
        raise AssertionError("A non-Shopify hostname was accepted.")
    encrypted = encrypt_shopify_token("shopify-access-token")
    assert "shopify-access-token" not in encrypted
    assert decrypt_shopify_token(encrypted) == "shopify-access-token"


def test_shopify_token_bundle_tracks_rotating_token_expiry() -> None:
    before = datetime.now(UTC)
    bundle = _token_bundle(
        {
            "access_token": "access",
            "scope": "read_orders",
            "expires_in": 3600,
            "refresh_token": "refresh",
            "refresh_token_expires_in": 90 * 24 * 60 * 60,
        }
    )
    assert bundle is not None
    assert bundle.refresh_token == "refresh"
    assert bundle.expires_at is not None
    assert before + timedelta(seconds=3599) <= bundle.expires_at <= before + timedelta(seconds=3601)
    assert bundle.refresh_token_expires_at is not None


def test_authorization_code_exchange_requests_expiring_tokens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure_shopify(monkeypatch)
    from app.services import shopify_oauth

    class Response:
        status_code = 200

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, object]:
            return {
                "access_token": "access",
                "scope": "read_orders",
                "expires_in": 3600,
                "refresh_token": "refresh",
                "refresh_token_expires_in": 90 * 24 * 60 * 60,
            }

    def fake_post(_url: str, **kwargs: object) -> Response:
        assert kwargs["data"]["expiring"] == "1"  # type: ignore[index]
        return Response()

    monkeypatch.setattr(httpx, "post", fake_post)
    bundle = shopify_oauth.exchange_authorization_code("demo.myshopify.com", "code")
    assert bundle.refresh_token == "refresh"


def test_embedded_id_token_exchange_requests_expiring_offline_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure_shopify(monkeypatch)

    class Response:
        status_code = 200

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, object]:
            return {
                "access_token": "embedded-access",
                "scope": "read_orders",
                "expires_in": 3600,
                "refresh_token": "embedded-refresh",
                "refresh_token_expires_in": 90 * 24 * 60 * 60,
            }

    def fake_post(url: str, **kwargs: object) -> Response:
        assert url == "https://demo.myshopify.com/admin/oauth/access_token"
        data = kwargs["data"]
        assert isinstance(data, dict)
        assert data["grant_type"] == "urn:ietf:params:oauth:grant-type:token-exchange"
        assert data["subject_token"] == "verified-id-token"
        assert data["subject_token_type"] == "urn:shopify:params:oauth:token-type:id_token"
        assert data["requested_token_type"] == (
            "urn:shopify:params:oauth:token-type:offline-access-token"
        )
        assert data["expiring"] == "1"
        return Response()

    monkeypatch.setattr(httpx, "post", fake_post)
    bundle = exchange_shopify_id_token("demo.myshopify.com", "verified-id-token")

    assert bundle.access_token == "embedded-access"
    assert bundle.refresh_token == "embedded-refresh"


def test_shopify_token_bundle_rejects_non_expiring_offline_tokens() -> None:
    assert _token_bundle({"access_token": "access", "scope": "read_orders"}) is None


def test_shopify_signature_rejects_stale_and_duplicate_security_fields(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    secret = _configure_shopify(monkeypatch)
    current = int(time.time())
    values = {"shop": "demo.myshopify.com", "timestamp": str(current)}
    query = [(key, value) for key, value in values.items()]
    message = "&".join(f"{key}={values[key]}" for key in sorted(values))
    signature = hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()
    assert verify_shopify_request([*query, ("hmac", signature)], now=current)
    assert not verify_shopify_request(
        [*query, ("hmac", signature), ("hmac", signature)], now=current
    )
    stale = {**values, "timestamp": str(current - 301)}
    stale_message = "&".join(f"{key}={stale[key]}" for key in sorted(stale))
    stale_signature = hmac.new(secret.encode(), stale_message.encode(), hashlib.sha256).hexdigest()
    assert not verify_shopify_request(
        [(key, value) for key, value in stale.items()] + [("hmac", stale_signature)],
        now=current,
    )


def test_mobile_shopify_install_keeps_workspace_binding_and_saves_encrypted_token(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = _configure_shopify(monkeypatch)
    signup = client.post(
        "/api/auth/signup",
        json={
            "email": "shopify-owner@example.com",
            "password": "correct horse battery staple",
            "name": "Store owner",
        },
    )
    assert signup.status_code == 201
    csrf = {"X-CSRF-Token": client.cookies["chatpilot_csrf"]}
    started = client.post(
        "/api/shopify/connect/start",
        headers=csrf,
        json={"client": "mobile"},
    )
    assert started.status_code == 200
    handoff_url = started.json()["handoff_url"]
    state = handoff_url.split("state=", 1)[1]
    handoff = client.get(
        f"/api/shopify/connect/handoff?state={state}", follow_redirects=False
    )
    assert handoff.status_code == 303
    assert handoff.headers["location"] == "https://apps.shopify.com/chatpilot"

    timestamp = str(int(time.time()))
    install_query = _signed_query(
        {"shop": "demo-store.myshopify.com", "timestamp": timestamp}, secret
    )
    install = client.get(f"/api/shopify/install?{install_query}", follow_redirects=False)
    assert install.status_code == 303
    authorization = install.headers["location"]
    assert authorization.startswith(
        "https://demo-store.myshopify.com/admin/oauth/authorize?"
    )
    assert "scope=read_orders" in authorization

    from app.api import shopify as shopify_api

    monkeypatch.setattr(
        shopify_api,
        "exchange_authorization_code",
        lambda _shop, _code: ShopifyTokenBundle(
            "private-shop-token",
            ["read_orders"],
            datetime.now(UTC) + timedelta(hours=1),
            "private-shop-refresh-token",
            datetime.now(UTC) + timedelta(days=90),
        ),
    )
    callback_values = {
        "code": "one-time-code",
        "shop": "demo-store.myshopify.com",
        "state": state,
        "timestamp": str(int(time.time())),
    }
    callback_query = _signed_query(callback_values, secret)
    callback = client.get(
        f"/api/shopify/callback?{callback_query}", follow_redirects=False
    )
    assert callback.status_code == 303
    assert callback.headers["location"] == "chatpilot://settings?shopify_connection=connected"
    status = client.get("/api/shopify/status")
    assert status.status_code == 200
    assert status.json()["connected"] is True
    assert status.json()["shop"]["domain"] == "demo-store.myshopify.com"
    with TestSession() as db:
        connection = db.scalar(select(ShopifyConnection))
        assert connection is not None
        assert connection.token_encrypted is not None
        assert "private-shop-token" not in connection.token_encrypted
        assert decrypt_shopify_token(connection.token_encrypted) == "private-shop-token"
        raw_token = connection.token_encrypted
    replay = client.get(
        f"/api/shopify/callback?{callback_query}", follow_redirects=False
    )
    assert replay.status_code == 303
    assert "shopify_connection=failed" in replay.headers["location"]
    with TestSession() as db:
        assert db.scalar(select(ShopifyConnection.token_encrypted)) == raw_token

    now = datetime.now(UTC)
    with TestSession() as db:
        db.add(
            ShopifyPendingInstallation(
                claim_hash="a" * 64,
                shop_domain="demo-store.myshopify.com",
                token_encrypted=encrypt_shopify_token("unclaimed-access-token"),
                refresh_token_encrypted=encrypt_shopify_token("unclaimed-refresh-token"),
                token_expires_at=now + timedelta(hours=1),
                refresh_token_expires_at=now + timedelta(days=90),
                scopes=["read_orders"],
                expires_at=now + timedelta(minutes=20),
                created_at=now,
            )
        )
        connection = db.scalar(select(ShopifyConnection))
        owner = db.query(User).filter_by(email="shopify-owner@example.com").one()
        membership = db.query(Membership).filter_by(user_id=owner.id).one()
        assert connection is not None
        db.add(
            ShopifyStaffLink(
                connection_id=connection.id,
                workspace_id=membership.workspace_id,
                user_id=owner.id,
                shopify_user_id="123456",
            )
        )
        db.commit()

    webhook_body = b"{}"
    webhook_signature = base64.b64encode(
        hmac.new(secret.encode(), webhook_body, hashlib.sha256).digest()
    ).decode("ascii")
    webhook_headers = {
        "X-Shopify-Topic": "app/uninstalled",
        "X-Shopify-Shop-Domain": "demo-store.myshopify.com",
        "X-Shopify-Hmac-Sha256": "invalid",
    }
    invalid_webhook = client.post(
        "/api/shopify/webhooks/app/uninstalled",
        content=webhook_body,
        headers=webhook_headers,
    )
    assert invalid_webhook.status_code == 401
    webhook_headers["X-Shopify-Hmac-Sha256"] = webhook_signature
    uninstalled = client.post(
        "/api/shopify/webhooks/app/uninstalled",
        content=webhook_body,
        headers=webhook_headers,
    )
    assert uninstalled.status_code == 200
    with TestSession() as db:
        disconnected = db.scalar(select(ShopifyConnection))
        assert disconnected is not None
        assert disconnected.status == "disconnected"
        assert disconnected.token_encrypted is None
        assert db.query(ShopifyPendingInstallation).count() == 0
        assert db.query(ShopifyStaffLink).count() == 0
    assert client.get("/api/shopify/status").json()["connected"] is False


def test_shopify_owned_install_can_be_claimed_by_workspace_owner(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = _configure_shopify(monkeypatch)
    install_query = _signed_query(
        {"shop": "new-store.myshopify.com", "timestamp": str(int(time.time()))}, secret
    )
    install = client.get(f"/api/shopify/install?{install_query}", follow_redirects=False)
    assert install.status_code == 303
    authorization = urlsplit(install.headers["location"])
    state = parse_qs(authorization.query)["state"][0]
    assert authorization.hostname == "new-store.myshopify.com"
    assert client.cookies.get("chatpilot_shopify_state") == state

    from app.api import shopify as shopify_api

    monkeypatch.setattr(
        shopify_api,
        "exchange_authorization_code",
        lambda _shop, _code: ShopifyTokenBundle(
            "pending-access-token",
            ["read_orders"],
            datetime.now(UTC) + timedelta(hours=1),
            "pending-refresh-token",
            datetime.now(UTC) + timedelta(days=90),
        ),
    )
    callback_query = _signed_query(
        {
            "code": "one-time-code",
            "shop": "new-store.myshopify.com",
            "state": state,
            "timestamp": str(int(time.time())),
        },
        secret,
    )
    callback = client.get(f"/api/shopify/callback?{callback_query}", follow_redirects=False)
    assert callback.status_code == 303
    assert "shopify_connection=workspace_required" in callback.headers["location"]
    with TestSession() as db:
        pending = db.query(ShopifyPendingInstallation).one()
        assert "pending-access-token" not in pending.token_encrypted

    signup = client.post(
        "/api/auth/signup",
        json={
            "email": "new-shop-owner@example.com",
            "password": "correct horse battery staple",
            "name": "New shop owner",
        },
    )
    assert signup.status_code == 201
    claimed = client.post(
        "/api/shopify/pending-install/claim",
        headers={"X-CSRF-Token": client.cookies["chatpilot_csrf"]},
    )
    assert claimed.status_code == 200
    assert claimed.json() == {"connected": True, "shop_domain": "new-store.myshopify.com"}
    with TestSession() as db:
        connection = db.scalar(select(ShopifyConnection))
        assert connection is not None
        assert decrypt_shopify_token(connection.token_encrypted or "") == "pending-access-token"
        assert db.query(ShopifyPendingInstallation).count() == 0


def test_shopify_privacy_webhooks_export_and_redact_workspace_data(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = _configure_shopify(monkeypatch)
    signup = client.post(
        "/api/auth/signup",
        json={
            "email": "privacy-owner@example.com",
            "password": "correct horse battery staple",
            "name": "Privacy owner",
        },
    )
    assert signup.status_code == 201
    with TestSession() as db:
        membership = db.query(Membership).one()
        connection = ShopifyConnection(
            workspace_id=membership.workspace_id,
            shop_domain="demo-store.myshopify.com",
            scopes=["read_orders"],
            status="connected",
        )
        conversation = Conversation(
            id="privacy-conversation",
            workspace_id=membership.workspace_id,
            customer_name="Shopify customer",
            customer_email="buyer@example.com",
            customer_external_id="customer-channel-id",
            subject="Order #1001",
        )
        order_only_conversation = Conversation(
            id="privacy-order-only-conversation",
            workspace_id=membership.workspace_id,
            customer_name="Guest order customer",
            subject="Guest order #1001",
        )
        db.add_all([connection, conversation, order_only_conversation])
        db.flush()
        db.add(
            ShopifyCustomerConversation(
                connection_id=connection.id,
                workspace_id=membership.workspace_id,
                conversation_id=conversation.id,
                shopify_customer_id_hash=shopify_customer_id_digest(
                    "gid://shopify/Customer/123"
                ),
            )
        )
        db.add(
            ShopifyOrderConversation(
                connection_id=connection.id,
                workspace_id=membership.workspace_id,
                conversation_id=order_only_conversation.id,
                order_id="gid://shopify/Order/1001",
            )
        )
        db.add(
            Message(
                conversation_id=conversation.id,
                workspace_id=membership.workspace_id,
                role="customer",
                content="Where is my order?",
            )
        )
        db.commit()

    data_request_body = (
        b'{"shop_id":1,"shop_domain":"demo-store.myshopify.com",'
        b'"orders_requested":[1001],"customer":{"id":123},"data_request":{"id":77}}'
    )
    headers = {
        "Content-Type": "application/json",
        "X-Shopify-Topic": "customers/data_request",
        "X-Shopify-Shop-Domain": "demo-store.myshopify.com",
        "X-Shopify-Hmac-Sha256": base64.b64encode(
            hmac.new(secret.encode(), data_request_body, hashlib.sha256).digest()
        ).decode(),
    }
    received = client.post(
        "/api/shopify/webhooks/privacy", content=data_request_body, headers=headers
    )
    assert received.status_code == 200
    privacy_requests = client.get("/api/shopify/privacy-requests")
    assert privacy_requests.status_code == 200
    request_id = privacy_requests.json()[0]["id"]
    exported = client.get(f"/api/shopify/privacy-requests/{request_id}/export")
    assert exported.status_code == 200
    assert exported.json()["conversations"][0]["messages"][0]["content"] == "Where is my order?"
    assert "privacy-order-only-conversation" in {
        row["conversation"]["id"] for row in exported.json()["conversations"]
    }

    redact_body = (
        b'{"shop_id":1,"shop_domain":"demo-store.myshopify.com",'
        b'"orders_to_redact":[1001],"customer":{"id":123}}'
    )
    headers["X-Shopify-Topic"] = "customers/redact"
    headers["X-Shopify-Hmac-Sha256"] = base64.b64encode(
        hmac.new(secret.encode(), redact_body, hashlib.sha256).digest()
    ).decode()
    redacted = client.post("/api/shopify/webhooks/privacy", content=redact_body, headers=headers)
    assert redacted.status_code == 200
    assert client.get("/api/shopify/privacy-requests").json() == []
    with TestSession() as db:
        redacted_conversation = db.get(Conversation, "privacy-conversation")
        assert redacted_conversation is not None
        assert redacted_conversation.customer_name == "Deleted customer"
        assert redacted_conversation.customer_email is None
        assert db.query(Message).count() == 0
        assert db.query(ShopifyCustomerConversation).count() == 0
        assert db.query(ShopifyOrderConversation).count() == 0
        assert db.query(ShopifyPrivacyRequest).count() == 0
        order_only_redacted = db.get(Conversation, "privacy-order-only-conversation")
        assert order_only_redacted is not None
        assert order_only_redacted.subject == "Deleted conversation"


def test_shop_redact_erases_conversations_with_unverified_order_challenges(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = _configure_shopify(monkeypatch)
    signup = client.post(
        "/api/auth/signup",
        json={
            "email": "shop-redact-owner@example.com",
            "password": "correct horse battery staple",
            "name": "Shop redact owner",
        },
    )
    assert signup.status_code == 201
    with TestSession() as db:
        membership = db.query(Membership).one()
        connection = ShopifyConnection(
            workspace_id=membership.workspace_id,
            shop_domain="redact-store.myshopify.com",
            scopes=["read_orders"],
            status="connected",
        )
        conversation = Conversation(
            id="unverified-shopify-conversation",
            workspace_id=membership.workspace_id,
            customer_name="Order customer",
            customer_email="order-customer@example.com",
            customer_external_id="channel-customer-id",
            subject="Order #1002",
        )
        mapped_conversation = Conversation(
            id="persistently-mapped-shopify-conversation",
            workspace_id=membership.workspace_id,
            customer_name="Guest order customer",
            customer_email="guest@example.com",
            subject="Order #1003",
        )
        db.add_all([connection, conversation, mapped_conversation])
        db.flush()
        db.add_all(
            [
                Message(
                    conversation_id=conversation.id,
                    workspace_id=membership.workspace_id,
                    role="customer",
                    content="My order is late",
                ),
                OrderVerificationChallenge(
                    workspace_id=membership.workspace_id,
                    connection_id=connection.id,
                    conversation_id=conversation.id,
                    channel="email",
                    sender_external_id="channel-customer-id",
                    order_id="gid://shopify/Order/1002",
                    method="email",
                    code_hash="one-way-code-hash",
                    expires_at=datetime.now(UTC) + timedelta(minutes=5),
                ),
                Message(
                    conversation_id=mapped_conversation.id,
                    workspace_id=membership.workspace_id,
                    role="customer",
                    content="Please check my guest order",
                ),
                ShopifyOrderConversation(
                    connection_id=connection.id,
                    workspace_id=membership.workspace_id,
                    conversation_id=mapped_conversation.id,
                    order_id="gid://shopify/Order/1003",
                ),
            ]
        )
        db.commit()

    body = b'{"shop_id":2,"shop_domain":"redact-store.myshopify.com"}'
    headers = {
        "Content-Type": "application/json",
        "X-Shopify-Topic": "shop/redact",
        "X-Shopify-Shop-Domain": "redact-store.myshopify.com",
        "X-Shopify-Hmac-Sha256": base64.b64encode(
            hmac.new(secret.encode(), body, hashlib.sha256).digest()
        ).decode(),
    }
    response = client.post("/api/shopify/webhooks/privacy", content=body, headers=headers)
    assert response.status_code == 200
    with TestSession() as db:
        assert db.query(ShopifyConnection).count() == 0
        assert db.query(OrderVerificationChallenge).count() == 0
        assert db.query(Message).count() == 0
        erased = db.get(Conversation, "unverified-shopify-conversation")
        assert erased is not None
        assert erased.customer_email is None
        assert erased.customer_external_id is None
        assert erased.subject == "Deleted conversation"
        mapped_erased = db.get(Conversation, "persistently-mapped-shopify-conversation")
        assert mapped_erased is not None
        assert mapped_erased.customer_email is None
        assert mapped_erased.subject == "Deleted conversation"
        assert db.query(ShopifyOrderConversation).count() == 0
