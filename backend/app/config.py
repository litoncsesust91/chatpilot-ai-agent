from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    secret_key: SecretStr = Field(min_length=32)
    database_url: str = "sqlite:///./inboxpilot.db"
    cookie_secure: bool = False
    ai_enabled: bool = False
    openai_base_url: str = "https://api.openai.com/v1"
    openai_api_key: SecretStr | None = None
    ai_model: str = "gpt-4o-mini"
    ai_timeout_seconds: int = Field(default=30, ge=1, le=120)
    ai_run_timeout_seconds: int = Field(default=60, ge=5, le=180)
    ai_max_steps: int = Field(default=3, ge=1, le=5)
    auto_ack_default_enabled: bool = True
    auto_ack_default_delay_seconds: int = Field(default=60, ge=15, le=86_400)
    auto_ack_default_message: str = Field(
        default=(
            "Thanks for reaching out! We’ve received your message and will get back to you "
            "as soon as we can."
        ),
        min_length=1,
        max_length=1000,
    )
    auto_ack_poll_seconds: int = Field(default=5, ge=1, le=60)
    ai_input_cost_per_million: float | None = Field(default=None, ge=0)
    ai_output_cost_per_million: float | None = Field(default=None, ge=0)
    payments_enabled: bool = False
    stripe_secret_key: SecretStr | None = None
    stripe_webhook_secret: SecretStr | None = None
    stripe_price_pro_monthly: str | None = None
    resend_api_key: SecretStr | None = None
    resend_webhook_secret: SecretStr | None = None
    resend_from_address: str | None = None
    email_inbound_domain: str | None = None
    sms_provider: str | None = None
    twilio_account_sid: str | None = None
    twilio_auth_token: SecretStr | None = None
    twilio_from_number: str | None = None
    twilio_messaging_service_sid: str | None = None
    password_reset_enabled: bool = False
    password_reset_token_ttl_minutes: int = Field(default=30, ge=5, le=1440)
    meta_app_id: str | None = None
    meta_app_secret: SecretStr | None = None
    meta_token_encryption_key: SecretStr | None = None
    meta_callback_url: str | None = None
    meta_graph_api_version: str = "v27.0"
    meta_human_agent_enabled: bool = False
    meta_whatsapp_config_id: str | None = None
    meta_webhook_verify_token: SecretStr | None = None
    platform_admin_emails: str = ""
    shopify_enabled: bool = False
    shopify_public_app: bool = False
    shopify_client_id: str | None = None
    shopify_client_secret: SecretStr | None = None
    shopify_app_url: str | None = None
    shopify_app_install_url: str | None = None
    shopify_callback_url: str | None = None
    shopify_api_version: str = "2026-10"
    shopify_token_encryption_key: SecretStr | None = None
    app_base_url: str = "http://localhost:5173"

    @field_validator("app_env")
    @classmethod
    def valid_environment(cls, value: str) -> str:
        if value not in {"development", "test", "production"}:
            raise ValueError("APP_ENV must be development, test, or production")
        return value

    @field_validator("ai_input_cost_per_million", "ai_output_cost_per_million", mode="before")
    @classmethod
    def blank_optional_cost_is_unset(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("auto_ack_default_message")
    @classmethod
    def validate_auto_ack_default_message(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized or len(normalized.encode("utf-8")) > 1000:
            raise ValueError("AUTO_ACK_DEFAULT_MESSAGE must be 1–1,000 UTF-8 bytes")
        return normalized

    @field_validator(
        "openai_api_key",
        "stripe_secret_key",
        "stripe_webhook_secret",
        "resend_api_key",
        "resend_webhook_secret",
        "meta_app_secret",
        "meta_token_encryption_key",
        "meta_webhook_verify_token",
        "shopify_client_secret",
        "shopify_token_encryption_key",
        "twilio_auth_token",
        mode="before",
    )
    @classmethod
    def blank_optional_secret_is_unset(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator(
        "shopify_app_url", "shopify_app_install_url", "shopify_callback_url", mode="before"
    )
    @classmethod
    def blank_optional_shopify_url_is_unset(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @model_validator(mode="after")
    def validate_secrets(self) -> "Settings":
        if self.app_env == "production":
            if self.secret_key.get_secret_value().startswith("replace-"):
                raise ValueError("SECRET_KEY must be replaced in production")
            if not self.cookie_secure:
                raise ValueError("COOKIE_SECURE must be true in production")
        if self.ai_enabled and not self.openai_api_key:
            raise ValueError("OPENAI_API_KEY is required when AI_ENABLED=true")
        if self.shopify_enabled:
            required = [
                self.shopify_client_id,
                self.shopify_client_secret,
                self.shopify_app_url,
                self.shopify_token_encryption_key,
            ]
            if not self.shopify_public_app:
                required.extend([self.shopify_app_install_url, self.shopify_callback_url])
            if not all(required):
                raise ValueError("Shopify credentials and required URLs are missing")
            assert self.shopify_app_url
            app_url = urlsplit(self.shopify_app_url)
            if self.shopify_public_app:
                if (
                    app_url.scheme != "https"
                    or not app_url.hostname
                    or app_url.username
                    or app_url.password
                    or app_url.path not in {"", "/"}
                    or app_url.query
                    or app_url.fragment
                ):
                    raise ValueError(
                        "SHOPIFY_APP_URL must be the HTTPS origin used by the embedded app"
                    )
                base_url = urlsplit(self.app_base_url)
                if (
                    base_url.scheme != "https"
                    or not base_url.hostname
                    or base_url.username
                    or base_url.password
                    or base_url.path
                    or base_url.query
                    or base_url.fragment
                ):
                    raise ValueError("APP_BASE_URL must be the HTTPS origin of the public app")
                try:
                    app_port = app_url.port or 443
                    base_port = base_url.port or 443
                except ValueError as error:
                    raise ValueError("Shopify app URLs must use a valid port") from error
                if (
                    app_url.hostname.casefold() != base_url.hostname.casefold()
                    or app_port != base_port
                ):
                    raise ValueError("APP_BASE_URL and SHOPIFY_APP_URL must use the same origin")
            else:
                assert self.shopify_app_install_url and self.shopify_callback_url
                callback_url = urlsplit(self.shopify_callback_url)
                install_url = urlsplit(self.shopify_app_install_url)
                if (
                    app_url.scheme != "https"
                    or callback_url.scheme != "https"
                    or not app_url.hostname
                    or app_url.hostname != callback_url.hostname
                    or app_url.path != "/api/shopify/install"
                    or callback_url.path != "/api/shopify/callback"
                    or install_url.scheme != "https"
                    or install_url.hostname not in {"apps.shopify.com", "admin.shopify.com"}
                    or install_url.username
                    or install_url.password
                ):
                    raise ValueError(
                        "Shopify URLs must use HTTPS, the app and callback must share a host, "
                        "and the install URL must be a Shopify installation page"
                    )
        if self.sms_provider and self.sms_provider != "twilio":
            raise ValueError("SMS_PROVIDER must be unset or 'twilio'")
        if self.sms_provider == "twilio" and not all(
            [
                self.twilio_account_sid,
                self.twilio_auth_token,
                self.twilio_from_number or self.twilio_messaging_service_sid,
            ]
        ):
            raise ValueError(
                "Twilio account SID, auth token, and a sender number or messaging service "
                "are required"
            )
        if self.payments_enabled and not all(
            [self.stripe_secret_key, self.stripe_webhook_secret, self.stripe_price_pro_monthly]
        ):
            raise ValueError("Stripe keys and price ID are required when PAYMENTS_ENABLED=true")
        if self.shopify_public_app and not self.shopify_enabled:
            raise ValueError("SHOPIFY_ENABLED must be true when SHOPIFY_PUBLIC_APP=true")
        if self.shopify_public_app and self.payments_enabled:
            raise ValueError(
                "PAYMENTS_ENABLED must be false for the Shopify public app; use Shopify App Pricing"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()  # BaseSettings fills required values from settings sources.


settings = get_settings()
