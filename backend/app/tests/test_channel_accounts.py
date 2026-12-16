import hashlib
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
from pydantic import SecretStr
from pytest import MonkeyPatch, raises

from app.models.channel_account import ChannelAccount
from app.models.channel_oauth_state import ChannelOAuthState
from app.tests.conftest import TestSession


def signup(client: TestClient, email: str) -> None:
    response = client.post(
        "/api/auth/signup",
        json={"email": email, "password": "correct horse battery staple", "name": "Owner"},
    )
    assert response.status_code == 201


def csrf(client: TestClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies["chatpilot_csrf"]}


def add_account(workspace_id: str, provider: str = "instagram") -> str:
    account_id = str(uuid4())
    with TestSession() as db:
        db.add(
            ChannelAccount(
                id=account_id,
                workspace_id=workspace_id,
                provider=provider,
                external_account_id=f"meta-{account_id}",
                display_name="Northwind Store",
                access_token_encrypted="encrypted-token",
            )
        )
        db.commit()
    return account_id


def test_channel_accounts_are_workspace_scoped_and_never_return_tokens(client: TestClient) -> None:
    signup(client, "channel-owner@example.com")
    workspace_id = client.get("/api/auth/me").json()["workspace"]["id"]
    account_id = add_account(workspace_id)

    response = client.get("/api/channels/accounts")

    assert response.status_code == 200
    assert response.json()["items"][0]["id"] == account_id
    assert "access_token" not in response.text
    assert "encrypted-token" not in response.text

    other = TestClient(client.app)
    signup(other, "other-channel-owner@example.com")
    assert other.get("/api/channels/accounts").json() == {
        "items": [],
        "meta_channels_ready": False,
        "meta_webhook_ready": False,
        "whatsapp_signup_ready": False,
    }
    response = other.delete(f"/api/channels/accounts/{account_id}", headers=csrf(other))
    assert response.status_code == 404


def test_disconnecting_account_clears_stored_token(client: TestClient) -> None:
    signup(client, "disconnect-owner@example.com")
    workspace_id = client.get("/api/auth/me").json()["workspace"]["id"]
    account_id = add_account(workspace_id, "whatsapp")

    response = client.delete(f"/api/channels/accounts/{account_id}", headers=csrf(client))

    assert response.status_code == 200
    assert response.json()["status"] == "disconnected"
    with TestSession() as db:
        account = db.get(ChannelAccount, account_id)
        assert account is not None
        assert account.access_token_encrypted is None


def test_channel_account_list_reports_provider_setup_readiness(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    signup(client, "channel-readiness@example.com")
    monkeypatch.setattr("app.api.channel_accounts.meta_oauth_ready", lambda: False)
    monkeypatch.setattr("app.api.channel_accounts.settings.meta_whatsapp_config_id", "wa-config")
    monkeypatch.setattr("app.api.channel_accounts.settings.meta_webhook_verify_token", None)

    not_ready = client.get("/api/channels/accounts").json()
    assert not_ready["meta_channels_ready"] is False
    assert not_ready["meta_webhook_ready"] is False
    assert not_ready["whatsapp_signup_ready"] is False

    monkeypatch.setattr("app.api.channel_accounts.meta_oauth_ready", lambda: True)
    oauth_only = client.get("/api/channels/accounts").json()
    assert oauth_only["meta_channels_ready"] is False
    assert oauth_only["meta_webhook_ready"] is False
    assert oauth_only["whatsapp_signup_ready"] is False

    monkeypatch.setattr(
        "app.api.channel_accounts.settings.meta_webhook_verify_token", "verify-token"
    )
    facebook_instagram_ready = client.get("/api/channels/accounts").json()
    assert facebook_instagram_ready["meta_channels_ready"] is True
    assert facebook_instagram_ready["meta_webhook_ready"] is True
    assert facebook_instagram_ready["whatsapp_signup_ready"] is True

    monkeypatch.setattr("app.api.channel_accounts.settings.meta_whatsapp_config_id", None)
    without_whatsapp_signup = client.get("/api/channels/accounts").json()
    assert without_whatsapp_signup["meta_channels_ready"] is True
    assert without_whatsapp_signup["whatsapp_signup_ready"] is False


def test_oauth_state_is_stored_as_hash_and_can_only_be_consumed_once(client: TestClient) -> None:
    from datetime import UTC, datetime, timedelta
    from hashlib import sha256
    from secrets import token_urlsafe

    from fastapi import HTTPException
    from pytest import raises

    from app.api.channel_oauth import _consume_state

    signup(client, "oauth-owner@example.com")
    workspace_id = client.get("/api/auth/me").json()["workspace"]["id"]
    user_id = client.get("/api/auth/me").json()["user"]["id"]
    raw_state = token_urlsafe(32)
    with TestSession() as db:
        db.add(
            ChannelOAuthState(
                state_hash=sha256(raw_state.encode()).hexdigest(),
                workspace_id=workspace_id,
                user_id=user_id,
                provider="instagram",
                expires_at=datetime.now(UTC) + timedelta(minutes=10),
            )
        )
        db.commit()
        stored_hash = db.query(ChannelOAuthState).one().state_hash
        assert stored_hash != raw_state
        _consume_state(db, raw_state, "instagram")
        with raises(HTTPException) as error:
            _consume_state(db, raw_state, "instagram")
        assert error.value.status_code == 400


def test_channel_connection_is_not_started_without_meta_configuration(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    from app.config import settings

    signup(client, "no-meta-config@example.com")
    monkeypatch.setattr(settings, "meta_app_id", None)
    monkeypatch.setattr(settings, "meta_app_secret", None)
    monkeypatch.setattr(settings, "meta_callback_url", None)
    monkeypatch.setattr(settings, "meta_token_encryption_key", None)

    response = client.post(
        "/api/channels/oauth/facebook/start",
        headers=csrf(client),
    )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "meta_channels_not_configured"


def test_connect_start_returns_configured_graph_api_version(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    from app.config import settings

    signup(client, "meta-sdk-version-owner@example.com")
    monkeypatch.setattr(settings, "meta_app_id", "meta-app-id")
    monkeypatch.setattr(settings, "meta_callback_url", "https://chatpilot.example/oauth/callback")
    monkeypatch.setattr(settings, "meta_graph_api_version", "v99.0")
    monkeypatch.setattr(settings, "meta_webhook_verify_token", "verify-token")
    monkeypatch.setattr("app.api.channel_oauth.require_meta_channels_ready", lambda: None)
    monkeypatch.setattr(
        "app.api.channel_oauth.oauth_url", lambda _provider, _state: "https://meta.example/auth"
    )

    response = client.post("/api/channels/oauth/facebook/start", headers=csrf(client))

    assert response.status_code == 200
    assert response.json()["graph_api_version"] == "v99.0"


def test_connect_start_requires_webhook_verification_configuration(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    from base64 import urlsafe_b64encode

    from app.config import settings

    signup(client, "meta-webhook-readiness-owner@example.com")
    monkeypatch.setattr(settings, "meta_app_id", "meta-app-id")
    monkeypatch.setattr(settings, "meta_app_secret", SecretStr("meta-app-secret"))
    monkeypatch.setattr(settings, "meta_callback_url", "https://chatpilot.example/oauth/callback")
    key = urlsafe_b64encode(b"0123456789abcdef0123456789abcdef").decode("ascii")
    monkeypatch.setattr(settings, "meta_token_encryption_key", SecretStr(key))
    monkeypatch.setattr(settings, "meta_webhook_verify_token", None)

    response = client.post("/api/channels/oauth/facebook/start", headers=csrf(client))

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "meta_webhook_not_configured"


def test_meta_account_cannot_be_claimed_by_a_second_workspace(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    from app.api.channel_oauth import _save_account
    from app.services.meta_channels import MetaProviderError

    signup(client, "first-meta-account-owner@example.com")
    first_workspace = client.get("/api/auth/me").json()["workspace"]["id"]
    other = TestClient(client.app)
    signup(other, "second-meta-account-owner@example.com")
    second_workspace = other.get("/api/auth/me").json()["workspace"]["id"]
    with TestSession() as db:
        db.add(
            ChannelAccount(
                workspace_id=first_workspace,
                provider="facebook",
                external_account_id="page-shared-across-workspaces",
                display_name="Shared Page",
                access_token_encrypted="encrypted-token",
            )
        )
        db.commit()

        with raises(MetaProviderError) as error:
            _save_account(
                db,
                second_workspace,
                "facebook",
                "page-shared-across-workspaces",
                "Shared Page",
                "provider-token",
                None,
            )

        assert error.value.code == "channel_account_in_use"
        assert db.query(ChannelAccount).count() == 1
        first_account = db.query(ChannelAccount).one()
        first_account.status = "disconnected"
        db.commit()

        monkeypatch.setattr(
            "app.api.channel_oauth.encrypt_access_token", lambda _token: "encrypted-token"
        )
        _save_account(
            db,
            second_workspace,
            "facebook",
            "page-shared-across-workspaces",
            "Shared Page",
            "provider-token",
            None,
        )
        db.commit()
        assert db.query(ChannelAccount).count() == 2


def test_facebook_page_selection_subscribes_only_the_selected_page(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    signup(client, "facebook-page-selection@example.com")
    workspace_id = client.get("/api/auth/me").json()["workspace"]["id"]
    user_id = client.get("/api/auth/me").json()["user"]["id"]
    raw_state = "oauth-state-for-facebook-page-selection-123456"
    with TestSession() as db:
        db.add(
            ChannelOAuthState(
                state_hash=hashlib.sha256(raw_state.encode()).hexdigest(),
                workspace_id=workspace_id,
                user_id=user_id,
                provider="facebook",
                expires_at=datetime.now(UTC) + timedelta(minutes=10),
            )
        )
        db.commit()

    monkeypatch.setattr("app.api.channel_oauth.require_meta_channels_ready", lambda: None)
    monkeypatch.setattr(
        "app.api.channel_oauth.exchange_oauth_code",
        lambda _provider, _code: (
            [
                {"id": "page-a", "name": "Page A", "token": "token-a"},
                {"id": "page-b", "name": "Page B", "token": "token-b"},
            ],
            None,
        ),
    )
    monkeypatch.setattr(
        "app.api.channel_oauth.encrypt_access_token", lambda token: f"encrypted-{token}"
    )
    subscriptions: list[str] = []
    monkeypatch.setattr(
        "app.api.channel_oauth.subscribe_facebook_page",
        lambda page_id, _token: subscriptions.append(page_id),
    )

    callback = client.get(
        "/api/channels/oauth/callback",
        params={"code": "oauth-code", "state": raw_state},
        follow_redirects=False,
    )

    assert callback.status_code == 303
    assert "channel_connection=choose_accounts" in callback.headers["location"]
    assert subscriptions == []
    account_response = client.get("/api/channels/accounts")
    accounts = account_response.json()["items"]
    assert {item["display_name"] for item in accounts} == {"Page A", "Page B"}
    assert {item["status"] for item in accounts} == {"pending_selection"}
    assert "encrypted-token" not in account_response.text
    selected_page = next(item for item in accounts if item["display_name"] == "Page A")
    skipped_page = next(item for item in accounts if item["display_name"] == "Page B")

    monkeypatch.setattr(
        "app.api.channel_accounts.decrypt_access_token",
        lambda value: value.removeprefix("encrypted-"),
    )
    monkeypatch.setattr(
        "app.api.channel_accounts.subscribe_facebook_page",
        lambda page_id, _token: subscriptions.append(page_id),
    )
    monkeypatch.setattr("app.api.channel_accounts.require_meta_channels_ready", lambda: None)
    other = TestClient(client.app)
    signup(other, "not-facebook-page-owner@example.com")
    denied = other.post(
        f"/api/channels/accounts/{selected_page['id']}/connect", headers=csrf(other)
    )
    assert denied.status_code == 404
    assert subscriptions == []
    connected = client.post(
        f"/api/channels/accounts/{selected_page['id']}/connect", headers=csrf(client)
    )
    assert connected.status_code == 200
    assert connected.json()["status"] == "connected"
    assert subscriptions == ["page-a"]

    disconnected = client.delete(
        f"/api/channels/accounts/{skipped_page['id']}", headers=csrf(client)
    )
    assert disconnected.status_code == 200
    assert disconnected.json()["status"] == "disconnected"
    assert subscriptions == ["page-a"]


def test_unselected_facebook_page_token_expires_after_one_day(client: TestClient) -> None:
    from datetime import UTC, datetime, timedelta

    signup(client, "facebook-page-expiry@example.com")
    workspace_id = client.get("/api/auth/me").json()["workspace"]["id"]
    account_id = str(uuid4())
    with TestSession() as db:
        db.add(
            ChannelAccount(
                id=account_id,
                workspace_id=workspace_id,
                provider="facebook",
                external_account_id="page-expired",
                display_name="Old Page selection",
                status="pending_selection",
                access_token_encrypted="encrypted-page-token",
                connected_at=datetime.now(UTC) - timedelta(hours=25),
            )
        )
        db.commit()

    response = client.get("/api/channels/accounts")

    assert response.status_code == 200
    assert response.json() == {
        "items": [],
        "meta_channels_ready": False,
        "meta_webhook_ready": False,
        "whatsapp_signup_ready": False,
    }
    with TestSession() as db:
        account = db.get(ChannelAccount, account_id)
        assert account is not None
        assert account.status == "disconnected"
        assert account.access_token_encrypted is None
        assert account.last_error_code == "page_selection_expired"
