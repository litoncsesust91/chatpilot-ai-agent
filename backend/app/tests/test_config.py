import tomllib
from pathlib import Path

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


def test_shopify_public_app_cannot_enable_off_platform_payments() -> None:
    with pytest.raises(ValidationError, match="PAYMENTS_ENABLED must be false"):
        Settings.model_validate(
            {
                "secret_key": "test-secret-key-that-is-long-enough-for-local-test",
                "shopify_enabled": True,
                "shopify_public_app": True,
                "shopify_client_id": "shopify-client-id",
                "shopify_client_secret": "shopify-client-secret",
                "shopify_app_url": "https://api.example.test/",
                "app_base_url": "https://api.example.test",
                "shopify_app_install_url": "https://apps.shopify.com/chatpilot",
                "shopify_callback_url": "https://api.example.test/api/shopify/callback",
                "shopify_token_encryption_key": "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA=",
                "payments_enabled": True,
                "stripe_secret_key": "sk_test_chatpilot",
                "stripe_webhook_secret": "whsec_chatpilot",
                "stripe_price_pro_monthly": "price_chatpilot_pro",
            }
        )


def test_public_shopify_app_uses_managed_install_without_legacy_urls() -> None:
    settings = Settings.model_validate(
        {
            "secret_key": "test-secret-key-that-is-long-enough-for-local-test",
            "shopify_enabled": True,
            "shopify_public_app": True,
            "shopify_client_id": "shopify-client-id",
            "shopify_client_secret": "shopify-client-secret",
            "shopify_app_url": "https://app.example.test/",
            "app_base_url": "https://app.example.test",
            "shopify_app_install_url": "",
            "shopify_callback_url": "",
            "shopify_token_encryption_key": "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA=",
            "payments_enabled": False,
        }
    )

    assert settings.shopify_public_app
    assert settings.shopify_app_install_url is None
    assert settings.shopify_callback_url is None


def test_public_shopify_app_rejects_non_https_or_mismatched_app_base_url() -> None:
    base = {
        "secret_key": "test-secret-key-that-is-long-enough-for-local-test",
        "shopify_enabled": True,
        "shopify_public_app": True,
        "shopify_client_id": "shopify-client-id",
        "shopify_client_secret": "shopify-client-secret",
        "shopify_app_url": "https://app.example.test/",
        "shopify_app_install_url": "",
        "shopify_callback_url": "",
        "shopify_token_encryption_key": "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA=",
        "payments_enabled": False,
    }
    for app_base_url in ("http://app.example.test", "https://other.example.test"):
        with pytest.raises(ValidationError, match="APP_BASE_URL"):
            Settings.model_validate({**base, "app_base_url": app_base_url})


def test_public_shopify_app_rejects_app_base_url_with_path_or_trailing_slash() -> None:
    base = {
        "secret_key": "test-secret-key-that-is-long-enough-for-local-test",
        "shopify_enabled": True,
        "shopify_public_app": True,
        "shopify_client_id": "shopify-client-id",
        "shopify_client_secret": "shopify-client-secret",
        "shopify_app_url": "https://app.example.test/",
        "app_base_url": "https://app.example.test/",
        "shopify_app_install_url": "",
        "shopify_callback_url": "",
        "shopify_token_encryption_key": "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA=",
        "payments_enabled": False,
    }
    with pytest.raises(ValidationError, match="APP_BASE_URL"):
        Settings.model_validate(base)


def test_shopify_cli_app_config_declares_managed_install_and_required_webhooks() -> None:
    config_path = Path(__file__).resolve().parents[3] / "shopify.app.toml"
    with config_path.open("rb") as config_file:
        config = tomllib.load(config_file)

    assert config["embedded"] is True
    assert config["access_scopes"]["scopes"] == "read_orders"
    subscriptions = config["webhooks"]["subscriptions"]
    assert any("app/uninstalled" in hook.get("topics", []) for hook in subscriptions)
    compliance = {topic for hook in subscriptions for topic in hook.get("compliance_topics", [])}
    assert compliance == {"customers/data_request", "customers/redact", "shop/redact"}
