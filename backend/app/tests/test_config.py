import pytest
from pydantic import ValidationError
from pytest import MonkeyPatch

from app.config import Settings


def test_missing_secret_key_fails_configuration_validation(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.delenv("SECRET_KEY", raising=False)

    with pytest.raises(ValidationError, match="secret_key"):
        Settings(_env_file=None)
