import json
from pathlib import Path

from fastapi.testclient import TestClient
from pytest import MonkeyPatch
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.config import settings
from app.main import app, create_app
from app.request_logging import log_request


def test_health_endpoint() -> None:
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_public_policy_and_support_pages_are_served() -> None:
    client = TestClient(app)
    for path, title in (
        ("/privacy", "Privacy Policy"),
        ("/data-deletion", "Data Deletion Instructions"),
        ("/terms", "Terms of Service"),
        ("/support", "Support"),
    ):
        response = client.get(path)
        assert response.status_code == 200
        assert title in response.text


def test_frontend_injects_escaped_shopify_client_id_without_exposing_secret(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text(
        '<meta name="shopify-api-key" content="__SHOPIFY_API_KEY__">', encoding="utf-8"
    )
    monkeypatch.setattr(settings, "shopify_client_id", 'public-id-"<value>')
    monkeypatch.setattr(settings, "shopify_client_secret", "must-not-be-rendered")

    response = TestClient(create_app(static_directory=tmp_path)).get("/")

    assert response.status_code == 200
    assert 'content="public-id-&quot;&lt;value&gt;"' in response.text
    assert "must-not-be-rendered" not in response.text
    assert response.headers["cache-control"] == "no-store"


def test_ready_endpoint_checks_database_connectivity() -> None:
    response = TestClient(app).get("/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


def test_ready_hides_database_connection_details(
    monkeypatch: MonkeyPatch,
) -> None:
    def fail_execute(
        _session: Session, statement: object, *args: object, **kwargs: object
    ) -> None:
        del statement, args, kwargs
        raise OperationalError("SELECT 1", {}, RuntimeError("database-password-marker"))

    monkeypatch.setattr(Session, "execute", fail_execute)
    response = TestClient(app).get("/ready")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "database_unavailable"
    assert "database-password-marker" not in response.text


def test_request_log_is_structured_and_omits_sensitive_fields(monkeypatch: MonkeyPatch) -> None:
    records: list[str] = []
    monkeypatch.setattr("app.request_logging._logger.info", records.append)
    log_request("request_123", "POST", "/api/auth/login", 200, 0.0)
    event = json.loads(records[0])
    assert event["request_id"] == "request_123"
    assert event["status_code"] == 200
    assert "body" not in event
    assert "email" not in event
