import base64
import hashlib
import hmac
import json
import time
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from app.config import settings
from app.models.membership import Membership
from app.models.shopify import ShopifyConnection, ShopifyStaffLink
from app.models.user import User
from app.models.workspace import Workspace
from app.services.passwords import hash_password
from app.services.shopify_oauth import ShopifyTokenBundle
from app.services.shopify_session import (
    ShopifySessionTokenError,
    verify_shopify_id_token,
)
from app.tests.conftest import TestSession


def _sign_token(claims: dict[str, object], secret: str) -> str:
    header = _base64_json({"alg": "HS256", "typ": "JWT"})
    payload = _base64_json(claims)
    body = f"{header}.{payload}"
    signature = (
        base64.urlsafe_b64encode(hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest())
        .rstrip(b"=")
        .decode()
    )
    return f"{body}.{signature}"


def _base64_json(value: dict[str, object]) -> str:
    return (
        base64.urlsafe_b64encode(json.dumps(value, separators=(",", ":")).encode())
        .rstrip(b"=")
        .decode()
    )


def _claims(**overrides: object) -> dict[str, object]:
    now = int(time.time())
    return {
        "aud": "shopify-client-id",
        "dest": "https://demo-store.myshopify.com",
        "exp": now + 60,
        "iss": "https://demo-store.myshopify.com/admin",
        "nbf": now - 1,
        "sub": "123456",
        **overrides,
    }


def test_shopify_id_token_checks_signature_and_required_claims(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "shopify-session-secret"
    monkeypatch.setattr(settings, "shopify_client_id", "shopify-client-id")
    monkeypatch.setattr(settings, "shopify_client_secret", SecretStr(secret))
    token = _sign_token(_claims(aud="shopify-client-id"), secret)

    identity = verify_shopify_id_token(token)

    assert identity.shop_domain == "demo-store.myshopify.com"
    assert identity.shopify_user_id == "123456"
    parts = token.split(".")
    parts[2] = ("A" if parts[2][0] != "A" else "B") + parts[2][1:]
    with pytest.raises(ShopifySessionTokenError):
        verify_shopify_id_token(".".join(parts))


@pytest.mark.parametrize(
    "claims",
    [
        {"aud": "another-app"},
        {"dest": "https://demo-store.myshopify.com.attacker.example"},
        {"iss": "https://another-store.myshopify.com/admin"},
        {"exp": int(time.time()) - 1},
        {"nbf": int(time.time()) + 60},
        {"sub": "not-a-shopify-user-id"},
    ],
)
def test_shopify_id_token_rejects_invalid_claims(
    monkeypatch: pytest.MonkeyPatch, claims: dict[str, object]
) -> None:
    secret = "shopify-session-secret"
    monkeypatch.setattr(settings, "shopify_client_id", "shopify-client-id")
    monkeypatch.setattr(settings, "shopify_client_secret", SecretStr(secret))
    token = _sign_token(_claims(**claims), secret)

    with pytest.raises(ShopifySessionTokenError):
        verify_shopify_id_token(token)


def test_embedded_link_preserves_chatpilot_member_role_and_workspace(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "shopify-session-secret"
    monkeypatch.setattr(settings, "shopify_public_app", True)
    monkeypatch.setattr(settings, "shopify_enabled", True)
    monkeypatch.setattr(settings, "shopify_client_id", "shopify-client-id")
    monkeypatch.setattr(settings, "shopify_client_secret", SecretStr(secret))
    signup = client.post(
        "/api/auth/signup",
        json={
            "email": "embedded-owner@example.com",
            "password": "correct horse battery staple",
            "name": "Workspace Owner",
        },
    )
    assert signup.status_code == 201
    with TestSession() as db:
        owner = db.query(User).one()
        owner_membership = db.query(Membership).filter_by(user_id=owner.id).one()
        member = User(
            id="embedded-member-user",
            email="embedded-member@example.com",
            name="Workspace Member",
            password_hash=hash_password("member password is long enough"),
        )
        db.add(member)
        db.flush()
        db.add(
            Membership(
                id="embedded-member-membership",
                user_id=member.id,
                workspace_id=owner_membership.workspace_id,
                role="member",
            )
        )
        db.add(
            ShopifyConnection(
                workspace_id=owner_membership.workspace_id,
                shop_domain="demo-store.myshopify.com",
                scopes=["read_orders"],
                status="connected",
            )
        )
        db.commit()

    token = _sign_token(_claims(aud="shopify-client-id"), secret)
    client.cookies.clear()
    linked = client.post(
        "/api/shopify/embedded/link",
        headers={"Authorization": f"Bearer {token}"},
        json={"email": "embedded-member@example.com", "password": "member password is long enough"},
    )
    assert linked.status_code == 200
    profile = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert profile.status_code == 200
    assert profile.json()["workspace"]["role"] == "member"
    assert profile.json()["workspace"]["id"] == owner_membership.workspace_id
    assert (
        client.get(
            "/api/shopify/privacy-requests", headers={"Authorization": f"Bearer {token}"}
        ).status_code
        == 403
    )
    with TestSession() as db:
        link = db.scalar(select(ShopifyStaffLink))
        assert link is not None
        assert link.user_id == member.id

    signed_out = client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token}"})
    assert signed_out.status_code == 200
    profile_after_signout = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert profile_after_signout.status_code == 401
    with TestSession() as db:
        assert db.scalar(select(ShopifyStaffLink)) is None


def test_embedded_link_rejects_members_outside_the_connected_workspace(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "shopify-session-secret"
    monkeypatch.setattr(settings, "shopify_public_app", True)
    monkeypatch.setattr(settings, "shopify_enabled", True)
    monkeypatch.setattr(settings, "shopify_client_id", "shopify-client-id")
    monkeypatch.setattr(settings, "shopify_client_secret", SecretStr(secret))
    signup = client.post(
        "/api/auth/signup",
        json={
            "email": "other-workspace@example.com",
            "password": "correct horse battery staple",
            "name": "Other owner",
        },
    )
    assert signup.status_code == 201
    client.cookies.clear()
    with TestSession() as db:
        membership = db.query(Membership).one()
        db.add(
            ShopifyConnection(
                workspace_id=membership.workspace_id,
                shop_domain="demo-store.myshopify.com",
                scopes=["read_orders"],
                status="connected",
            )
        )
        db.commit()
    token = _sign_token(_claims(aud="shopify-client-id"), secret)

    response = client.post(
        "/api/shopify/embedded/link",
        headers={"Authorization": f"Bearer {token}"},
        json={"email": "unknown@example.com", "password": "not the password"},
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"


def test_embedded_install_creates_workspace_connection_with_exchanged_token(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "shopify-session-secret"
    monkeypatch.setattr(settings, "shopify_public_app", True)
    monkeypatch.setattr(settings, "shopify_enabled", True)
    monkeypatch.setattr(settings, "shopify_client_id", "shopify-client-id")
    monkeypatch.setattr(settings, "shopify_client_secret", SecretStr(secret))
    monkeypatch.setattr(
        settings,
        "shopify_token_encryption_key",
        SecretStr("AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="),
    )
    exchanges: list[tuple[str, str]] = []

    def exchange(shop: str, id_token: str) -> ShopifyTokenBundle:
        exchanges.append((shop, id_token))
        now = datetime.now(UTC)
        return ShopifyTokenBundle(
            access_token="offline-access-token",
            scopes=["read_orders"],
            expires_at=now + timedelta(hours=1),
            refresh_token="rotating-refresh-token",
            refresh_token_expires_at=now + timedelta(days=90),
        )

    monkeypatch.setattr("app.api.shopify.exchange_shopify_id_token", exchange)
    signup = client.post(
        "/api/auth/signup",
        json={
            "email": "first-install@example.com",
            "password": "correct horse battery staple",
            "name": "Store Owner",
            "workspace_name": "First install workspace",
        },
    )
    assert signup.status_code == 201
    client.cookies.clear()
    token = _sign_token(_claims(aud="shopify-client-id"), secret)
    with TestSession() as db:
        owner = db.query(User).filter_by(email="first-install@example.com").one()
        second_workspace = Workspace(
            id="embedded-second-workspace", name="Second workspace", slug="second-workspace"
        )
        db.add(second_workspace)
        db.flush()
        db.add(
            Membership(
                id="embedded-second-membership",
                user_id=owner.id,
                workspace_id=second_workspace.id,
                role="owner",
            )
        )
        db.commit()

    choices = client.post(
        "/api/shopify/embedded/link",
        headers={"Authorization": f"Bearer {token}"},
        json={"email": "first-install@example.com", "password": "correct horse battery staple"},
    )
    assert choices.status_code == 200
    assert choices.json()["linked"] is False
    assert len(choices.json()["workspaces"]) == 2
    assert exchanges == []
    response = client.post(
        "/api/shopify/embedded/link",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "email": "first-install@example.com",
            "password": "correct horse battery staple",
            "workspace_id": "embedded-second-workspace",
        },
    )

    assert response.status_code == 200
    assert response.json()["linked"] is True
    assert exchanges == [("demo-store.myshopify.com", token)]
    with TestSession() as db:
        connection = db.query(ShopifyConnection).one()
        staff_link = db.query(ShopifyStaffLink).one()
        assert connection.status == "connected"
        assert connection.workspace_id == "embedded-second-workspace"
        assert connection.scopes == ["read_orders"]
        assert connection.token_encrypted != "offline-access-token"
        assert connection.refresh_token_encrypted is not None
        assert staff_link.workspace_id == connection.workspace_id
    profile = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert profile.status_code == 200
