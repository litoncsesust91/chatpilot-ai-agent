import os
from collections.abc import Iterator

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("SECRET_KEY", "test-secret-key-that-is-long-enough-for-local-test")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app import models as _models  # noqa: F401
from app.config import settings
from app.db import Base, get_db
from app.main import app as application

test_engine = create_engine(
    "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
)
TestSession = sessionmaker(bind=test_engine, autoflush=False, expire_on_commit=False)


@pytest.fixture(autouse=True)
def clear_external_meta_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests independent from credentials in a developer's local .env."""
    for name in (
        "meta_app_id",
        "meta_app_secret",
        "meta_token_encryption_key",
        "meta_callback_url",
        "meta_webhook_verify_token",
        "meta_whatsapp_config_id",
    ):
        monkeypatch.setattr(settings, name, None)


@pytest.fixture
def client() -> Iterator[TestClient]:
    Base.metadata.create_all(test_engine)

    def override_get_db() -> Iterator[Session]:
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    application.dependency_overrides[get_db] = override_get_db
    with TestClient(application) as test_client:
        yield test_client
    application.dependency_overrides.clear()
    Base.metadata.drop_all(test_engine)
