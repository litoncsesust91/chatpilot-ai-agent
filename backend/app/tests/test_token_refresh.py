from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from pytest import CaptureFixture, MonkeyPatch
from sqlalchemy import select, update

from app.models.channel_account import ChannelAccount
from app.services.meta_channels import MetaProviderError, refresh_instagram_access_token
from app.services.token_refresh import refresh_due_instagram_tokens
from app.tests.conftest import TestSession


def _workspace_id(client: TestClient, email: str) -> str:
    response = client.post(
        "/api/auth/signup",
        json={"email": email, "password": "correct horse battery staple", "name": "Owner"},
    )
    assert response.status_code == 201
    return str(client.get("/api/auth/me").json()["workspace"]["id"])


def _add_instagram_account(workspace_id: str, account_id: str, expires_at: datetime) -> None:
    with TestSession() as db:
        db.add(
            ChannelAccount(
                id=account_id,
                workspace_id=workspace_id,
                provider="instagram",
                external_account_id=f"instagram-{account_id}",
                display_name="Test Instagram",
                status="connected",
                access_token_encrypted="encrypted-old-token",
                token_expires_at=expires_at,
            )
        )
        db.commit()


def test_refresh_instagram_access_token_calls_meta_refresh_endpoint(
    monkeypatch: MonkeyPatch,
) -> None:
    expected_expiry = datetime.now(UTC) + timedelta(seconds=5_000_000)

    def fake_request(
        method: str, url: str, *, params: dict[str, str], **_kwargs: object
    ) -> dict[str, object]:
        assert method == "GET"
        assert url == "https://graph.instagram.com/refresh_access_token"
        assert params == {"grant_type": "ig_refresh_token", "access_token": "old-token"}
        return {"access_token": "refreshed-token", "expires_in": 5_000_000}

    monkeypatch.setattr("app.services.meta_channels._request_json", fake_request)

    token, expires_at = refresh_instagram_access_token("old-token")

    assert token == "refreshed-token"
    assert expected_expiry - timedelta(minutes=10) < expires_at
    assert expires_at < expected_expiry + timedelta(minutes=10)


def test_refresh_job_rotates_due_token_without_exposing_it(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    now = datetime.now(UTC)
    workspace_id = _workspace_id(client, "token-refresh-success@example.com")
    account_id = "instagram-refresh-success"
    _add_instagram_account(workspace_id, account_id, now + timedelta(days=3))
    monkeypatch.setattr("app.services.token_refresh.decrypt_access_token", lambda _value: "old")
    monkeypatch.setattr(
        "app.services.token_refresh.refresh_instagram_access_token",
        lambda _token: ("refreshed", now + timedelta(days=60)),
    )
    monkeypatch.setattr(
        "app.services.token_refresh.encrypt_access_token", lambda token: f"encrypted:{token}"
    )

    with TestSession() as db:
        result = refresh_due_instagram_tokens(db, now=now)
        account = db.scalar(select(ChannelAccount).where(ChannelAccount.id == account_id))

    assert result == {
        "refreshed": 1,
        "reauth_required": 0,
        "retryable_failures": 0,
        "configuration_errors": 0,
    }
    assert account is not None
    assert account.status == "connected"
    assert account.access_token_encrypted == "encrypted:refreshed"
    assert account.token_expires_at is not None
    stored_expiry = account.token_expires_at.replace(tzinfo=UTC)
    assert stored_expiry == now + timedelta(days=60)
    assert account.token_refresh_started_at is None
    assert account.last_error_code is None


def test_refresh_job_leaves_token_connected_after_temporary_failure(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    now = datetime.now(UTC)
    workspace_id = _workspace_id(client, "token-refresh-retry@example.com")
    account_id = "instagram-refresh-retry"
    _add_instagram_account(workspace_id, account_id, now + timedelta(days=3))
    monkeypatch.setattr("app.services.token_refresh.decrypt_access_token", lambda _value: "old")

    def fail_refresh(_token: str) -> tuple[str, datetime]:
        raise MetaProviderError("meta_timeout", retryable=True)

    monkeypatch.setattr("app.services.token_refresh.refresh_instagram_access_token", fail_refresh)

    with TestSession() as db:
        result = refresh_due_instagram_tokens(db, now=now)
        account = db.scalar(select(ChannelAccount).where(ChannelAccount.id == account_id))

    assert result == {
        "refreshed": 0,
        "reauth_required": 0,
        "retryable_failures": 1,
        "configuration_errors": 0,
    }
    assert account is not None
    assert account.status == "connected"
    assert account.last_error_code == "token_refresh_failed"
    assert account.token_refresh_started_at is None


def test_refresh_job_skips_account_with_live_refresh_lease(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    now = datetime.now(UTC)
    workspace_id = _workspace_id(client, "token-refresh-lease@example.com")
    account_id = "instagram-refresh-lease"
    _add_instagram_account(workspace_id, account_id, now + timedelta(days=3))
    with TestSession() as db:
        db.execute(
            update(ChannelAccount)
            .where(ChannelAccount.id == account_id)
            .values(token_refresh_started_at=now)
        )
        db.commit()
    monkeypatch.setattr(
        "app.services.token_refresh.refresh_instagram_access_token",
        lambda _token: (_ for _ in ()).throw(AssertionError("live lease must prevent refresh")),
    )

    with TestSession() as db:
        result = refresh_due_instagram_tokens(db, now=now)
        account = db.scalar(select(ChannelAccount).where(ChannelAccount.id == account_id))

    assert result == {
        "refreshed": 0,
        "reauth_required": 0,
        "retryable_failures": 0,
        "configuration_errors": 0,
    }
    assert account is not None
    assert account.token_refresh_started_at is not None
    assert account.token_refresh_started_at.replace(tzinfo=UTC) == now


def test_refresh_job_does_not_replace_token_after_disconnect_race(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    now = datetime.now(UTC)
    workspace_id = _workspace_id(client, "token-refresh-disconnect@example.com")
    account_id = "instagram-refresh-disconnect"
    _add_instagram_account(workspace_id, account_id, now + timedelta(days=3))
    monkeypatch.setattr("app.services.token_refresh.decrypt_access_token", lambda _value: "old")

    def disconnect_then_refresh(_token: str) -> tuple[str, datetime]:
        with TestSession() as concurrent_db:
            concurrent_db.execute(
                update(ChannelAccount)
                .where(ChannelAccount.id == account_id)
                .values(
                    status="disconnected",
                    access_token_encrypted=None,
                    token_refresh_started_at=None,
                )
            )
            concurrent_db.commit()
        return "refreshed", now + timedelta(days=60)

    monkeypatch.setattr(
        "app.services.token_refresh.refresh_instagram_access_token", disconnect_then_refresh
    )
    monkeypatch.setattr(
        "app.services.token_refresh.encrypt_access_token", lambda token: f"encrypted:{token}"
    )

    with TestSession() as db:
        result = refresh_due_instagram_tokens(db, now=now)
        account = db.scalar(select(ChannelAccount).where(ChannelAccount.id == account_id))

    assert result == {
        "refreshed": 0,
        "reauth_required": 0,
        "retryable_failures": 0,
        "configuration_errors": 0,
    }
    assert account is not None
    assert account.status == "disconnected"
    assert account.access_token_encrypted is None


def test_refresh_job_requires_reconnect_for_expired_token(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    now = datetime.now(UTC)
    workspace_id = _workspace_id(client, "token-refresh-expired@example.com")
    account_id = "instagram-refresh-expired"
    _add_instagram_account(workspace_id, account_id, now - timedelta(seconds=1))
    monkeypatch.setattr(
        "app.services.token_refresh.refresh_instagram_access_token",
        lambda _token: (_ for _ in ()).throw(AssertionError("expired tokens cannot refresh")),
    )

    with TestSession() as db:
        result = refresh_due_instagram_tokens(db, now=now)
        account = db.scalar(select(ChannelAccount).where(ChannelAccount.id == account_id))

    assert result == {
        "refreshed": 0,
        "reauth_required": 1,
        "retryable_failures": 0,
        "configuration_errors": 0,
    }
    assert account is not None
    assert account.status == "reauth_required"
    assert account.last_error_code == "token_expired"
    assert account.token_refresh_started_at is None


def test_refresh_job_does_not_require_reconnect_for_missing_encryption_key(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    now = datetime.now(UTC)
    workspace_id = _workspace_id(client, "token-refresh-config@example.com")
    account_id = "instagram-refresh-config"
    _add_instagram_account(workspace_id, account_id, now + timedelta(days=3))
    monkeypatch.setattr(
        "app.services.token_refresh.decrypt_access_token",
        lambda _value: (_ for _ in ()).throw(MetaProviderError("token_encryption_not_configured")),
    )

    with TestSession() as db:
        result = refresh_due_instagram_tokens(db, now=now)
        account = db.scalar(select(ChannelAccount).where(ChannelAccount.id == account_id))

    assert result == {
        "refreshed": 0,
        "reauth_required": 0,
        "retryable_failures": 0,
        "configuration_errors": 1,
    }
    assert account is not None
    assert account.status == "connected"
    assert account.last_error_code == "token_encryption_not_ready"
    assert account.token_refresh_started_at is None


def test_refresh_task_redacts_database_error_output(
    monkeypatch: MonkeyPatch, capsys: CaptureFixture[str]
) -> None:
    class FailedSession:
        def __enter__(self) -> "FailedSession":
            raise RuntimeError("postgresql://chatpilot:secret-value@db.example/chatpilot")

        def __exit__(self, *_args: object) -> None:
            return None

    monkeypatch.setattr("app.tasks.refresh_instagram_tokens.SessionLocal", FailedSession)

    from app.tasks.refresh_instagram_tokens import main

    assert main() == 1
    captured = capsys.readouterr()
    assert "task failed" in captured.out
    assert "secret-value" not in captured.out
    assert "secret-value" not in captured.err
