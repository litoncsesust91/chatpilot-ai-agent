import base64
import hashlib
import hmac
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from app.config import settings
from app.models.shopify import ShopifyConnection
from app.services.shopify_oauth import (
    ShopifyOAuthError,
    ShopifyTokenBundle,
    _token_bundle,
    decrypt_shopify_token,
    encrypt_shopify_token,
    normalize_shop_domain,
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
    assert client.get("/api/shopify/status").json()["connected"] is False
