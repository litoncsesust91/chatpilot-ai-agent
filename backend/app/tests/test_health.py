import json

from fastapi.testclient import TestClient
from pytest import MonkeyPatch

from app.main import app
from app.request_logging import log_request


def test_health_endpoint() -> None:
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_endpoint_checks_database_connectivity() -> None:
    response = TestClient(app).get("/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


def test_request_log_is_structured_and_omits_sensitive_fields(monkeypatch: MonkeyPatch) -> None:
    records: list[str] = []
    monkeypatch.setattr("app.request_logging._logger.info", records.append)
    log_request("request_123", "POST", "/api/auth/login", 200, 0.0)
    event = json.loads(records[0])
    assert event["request_id"] == "request_123"
    assert event["status_code"] == 200
    assert "body" not in event
    assert "email" not in event
