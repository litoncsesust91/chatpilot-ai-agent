import json
import random
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from html import escape
from typing import Any

import httpx
from email_validator import EmailNotValidError, validate_email

from app.config import settings

RESEND_API = "https://api.resend.com"
MAX_RETRIES = 2
REQUEST_TIMEOUT_SECONDS = 10.0
MAX_PROVIDER_RESPONSE_BYTES = 5_000_000


class EmailProviderError(Exception):
    def __init__(self, code: str, retryable: bool) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable


def resend_ready() -> bool:
    configured = bool(
        settings.resend_api_key
        and settings.resend_api_key.get_secret_value().strip()
        and settings.resend_webhook_secret
        and settings.resend_webhook_secret.get_secret_value().strip()
        and (settings.resend_from_address or "").strip()
        and (settings.email_inbound_domain or "").strip()
    )
    if not configured:
        return False
    try:
        validate_email(settings.resend_from_address or "", check_deliverability=False)
        validate_email(
            f"chatpilot@{(settings.email_inbound_domain or '').strip().lstrip('@')}",
            check_deliverability=False,
        )
    except EmailNotValidError:
        return False
    return True


def password_reset_email_ready() -> bool:
    if not settings.resend_api_key or not settings.resend_api_key.get_secret_value().strip():
        return False
    try:
        validate_email(settings.resend_from_address or "", check_deliverability=False)
    except EmailNotValidError:
        return False
    return True


class ResendEmailProvider:
    """Small HTTP adapter for Resend's received and sent email APIs."""

    def get_received_email(self, email_id: str) -> dict[str, Any]:
        if not _is_safe_email_id(email_id):
            raise EmailProviderError("invalid_email_id", retryable=False)
        return self._request("GET", f"/emails/receiving/{email_id}")

    def send_password_reset(self, to_address: str, reset_url: str, idempotency_key: str) -> None:
        escaped_url = escape(reset_url, quote=True)
        self._request(
            "POST",
            "/emails",
            {
                "from": settings.resend_from_address,
                "to": [to_address],
                "subject": "Reset your ChatPilot password",
                "text": (
                    "We received a request to reset your ChatPilot password. "
                    f"Use this one-time link to choose a new password: {reset_url}\n\n"
                    "If you did not request this, you can ignore this email."
                ),
                "html": (
                    '<p>We received a request to reset your ChatPilot password.</p>'
                    f'<p><a href="{escaped_url}">Choose a new password</a></p>'
                    "<p>If you did not request this, you can ignore this email.</p>"
                ),
            },
            idempotency_key=idempotency_key,
        )

    def send_order_verification_code(
        self, to_address: str, code: str, idempotency_key: str
    ) -> str | None:
        result = self._request(
            "POST",
            "/emails",
            {
                "from": settings.resend_from_address,
                "to": [to_address],
                "subject": "Your order verification code",
                "text": (
                    f"Your one-time order verification code is {code}. It expires in 10 minutes. "
                    "Reply with the code in your existing support conversation. "
                    "Do not share this code with anyone."
                ),
            },
            idempotency_key=idempotency_key,
        )
        provider_id = result.get("id")
        return (
            provider_id
            if isinstance(provider_id, str) and _is_safe_email_id(provider_id)
            else None
        )

    def send_reply(
        self,
        to_address: str,
        reply_to_address: str,
        subject: str,
        content: str,
        in_reply_to: str | None,
        idempotency_key: str,
    ) -> str | None:
        headers: dict[str, str] = {}
        if in_reply_to and _is_safe_message_id(in_reply_to):
            headers = {"In-Reply-To": in_reply_to, "References": in_reply_to}
        payload: dict[str, Any] = {
            "from": settings.resend_from_address,
            "to": [to_address],
            "reply_to": [reply_to_address],
            "subject": _reply_subject(subject),
            "text": content,
        }
        if headers:
            payload["headers"] = headers
        result = self._request("POST", "/emails", payload, idempotency_key=idempotency_key)
        provider_id = result.get("id")
        if not isinstance(provider_id, str) or not _is_safe_email_id(provider_id):
            raise EmailProviderError("invalid_provider_response", retryable=True)
        try:
            sent = self._request("GET", f"/emails/{provider_id}")
        except EmailProviderError as error:
            raise EmailProviderError("email_status_pending", retryable=True) from error
        message_id = sent.get("message_id")
        return message_id if isinstance(message_id, str) else None

    def _request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        if not settings.resend_api_key or not settings.resend_api_key.get_secret_value().strip():
            raise EmailProviderError("email_provider_not_configured", retryable=False)
        headers = {"Authorization": f"Bearer {settings.resend_api_key.get_secret_value()}"}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        for attempt in range(MAX_RETRIES + 1):
            try:
                with httpx.stream(
                    method,
                    f"{RESEND_API}{path}",
                    headers=headers,
                    json=payload,
                    timeout=REQUEST_TIMEOUT_SECONDS,
                ) as response:
                    response_body = bytearray()
                    content_length = response.headers.get("Content-Length", "")
                    if content_length.isdigit() and (
                        len(content_length) > 10
                        or int(content_length) > MAX_PROVIDER_RESPONSE_BYTES
                    ):
                        error_code = (
                            "email_too_large"
                            if path.startswith("/emails/receiving/")
                            else "provider_response_too_large"
                        )
                        raise EmailProviderError(error_code, retryable=False)
                    for chunk in response.iter_bytes(chunk_size=65_536):
                        response_body.extend(chunk)
                        if len(response_body) > MAX_PROVIDER_RESPONSE_BYTES:
                            error_code = (
                                "email_too_large"
                                if path.startswith("/emails/receiving/")
                                else "provider_response_too_large"
                            )
                            raise EmailProviderError(error_code, retryable=False)
                    status_code = response.status_code
                    response_headers = response.headers
            except (httpx.TimeoutException, httpx.NetworkError) as error:
                if attempt == MAX_RETRIES:
                    raise EmailProviderError("email_provider_unavailable", True) from error
                _backoff(attempt)
                continue
            if 200 <= status_code < 300:
                try:
                    result = json.loads(response_body)
                except ValueError as error:
                    raise EmailProviderError("invalid_provider_response", True) from error
                if not isinstance(result, dict):
                    raise EmailProviderError("invalid_provider_response", True)
                return result
            retryable = (
                status_code in {408, 425, 429}
                or status_code >= 500
                or (
                    status_code == 409
                    and _provider_error_code(bytes(response_body))
                    == "concurrent_idempotent_requests"
                )
            )
            if not retryable or attempt == MAX_RETRIES:
                raise EmailProviderError(
                    "email_provider_unavailable" if retryable else "email_provider_rejected",
                    retryable,
                )
            _backoff(attempt, response_headers.get("Retry-After"))
        raise EmailProviderError("email_provider_unavailable", True)


def _backoff(attempt: int, retry_after: str | None = None) -> None:
    try:
        server_delay = max(0.0, float(retry_after or 0))
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(retry_after or "")
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=UTC)
            server_delay = max(0.0, (retry_at - datetime.now(UTC)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            server_delay = 0.0
    time.sleep(min(60.0, max(server_delay, (2**attempt) * 0.25 + random.random() * 0.2)))


def _provider_error_code(response_body: bytes) -> str | None:
    try:
        result = json.loads(response_body)
    except ValueError:
        return None
    if not isinstance(result, dict):
        return None
    for key in ("name", "code"):
        value = result.get(key)
        if isinstance(value, str):
            return value
    nested = result.get("error")
    if isinstance(nested, dict):
        value = nested.get("name") or nested.get("code")
        return value if isinstance(value, str) else None
    return None


def _is_safe_email_id(value: str) -> bool:
    return (
        bool(value)
        and len(value) <= 120
        and all(character.isalnum() or character in "-_" for character in value)
    )


def _is_safe_message_id(value: str) -> bool:
    return len(value) <= 998 and "\r" not in value and "\n" not in value


def _reply_subject(subject: str) -> str:
    stripped = subject.strip()
    return stripped if stripped[:3].casefold() == "re:" else f"Re: {stripped}"
