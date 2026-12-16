import pytest
from pydantic import ValidationError
from pytest import MonkeyPatch

from app.config import Settings


def test_missing_secret_key_fails_configuration_validation(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.delenv("SECRET_KEY", raising=False)

    with pytest.raises(ValidationError, match="secret_key"):
        Settings(_env_file=None)


def test_blank_optional_ai_cost_settings_are_treated_as_unset() -> None:
    settings = Settings.model_validate(
        {
            "secret_key": "test-secret-key-that-is-long-enough-for-local-test",
            "ai_input_cost_per_million": "",
            "ai_output_cost_per_million": "   ",
        }
    )

    assert settings.ai_input_cost_per_million is None
    assert settings.ai_output_cost_per_million is None


def test_blank_optional_secrets_are_treated_as_unset() -> None:
    settings = Settings.model_validate(
        {
            "secret_key": "test-secret-key-that-is-long-enough-for-local-test",
            "meta_app_secret": "   ",
            "meta_token_encryption_key": "",
            "meta_webhook_verify_token": "",
        }
    )

    assert settings.meta_app_secret is None
    assert settings.meta_token_encryption_key is None
    assert settings.meta_webhook_verify_token is None
