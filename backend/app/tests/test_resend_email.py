from contextlib import AbstractContextManager, nullcontext
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from pytest import MonkeyPatch

from app.config import settings
from app.services.resend_email import EmailProviderError, ResendEmailProvider


def configure_resend(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "resend_api_key", SecretStr("re_chatpilot_test_key"))
    monkeypatch.setattr(settings, "resend_from_address", "support@chatpilot.example")


def test_send_retries_concurrent_idempotent_request_with_same_key(
    monkeypatch: MonkeyPatch,
) -> None:
    configure_resend(monkeypatch)
    calls: list[dict[str, Any]] = []
    responses = [
        httpx.Response(
            409,
            json={"name": "concurrent_idempotent_requests"},
            headers={"Retry-After": "0"},
        ),
        httpx.Response(200, json={"id": "123e4567-e89b-12d3-a456-426614174000"}),
        httpx.Response(200, json={"message_id": "<chatpilot@example.com>"}),
    ]

    def fake_request(
        method: str, url: str, **kwargs: Any
    ) -> AbstractContextManager[httpx.Response]:
        calls.append({"method": method, "url": url, **kwargs})
        return nullcontext(responses.pop(0))

    monkeypatch.setattr("app.services.resend_email.httpx.stream", fake_request)
    monkeypatch.setattr("app.services.resend_email.time.sleep", lambda _seconds: None)
    message_id = ResendEmailProvider().send_reply(
        "customer@example.com",
        "support@inbound.example.com",
        "Order status",
        "We are checking that for you.",
        "<incoming@example.com>",
        "chatpilot-reply-stable-key",
    )

    assert message_id == "<chatpilot@example.com>"
    assert calls[0]["headers"]["Idempotency-Key"] == calls[1]["headers"]["Idempotency-Key"]
    assert calls[1]["json"]["headers"]["In-Reply-To"] == "<incoming@example.com>"
    assert calls[1]["json"]["reply_to"] == ["support@inbound.example.com"]
    assert calls[2]["url"].endswith("/emails/123e4567-e89b-12d3-a456-426614174000")


def test_permanent_provider_rejection_is_not_retried(monkeypatch: MonkeyPatch) -> None:
    configure_resend(monkeypatch)
    calls = 0

    def fake_request(
        _method: str, _url: str, **_kwargs: Any
    ) -> AbstractContextManager[httpx.Response]:
        nonlocal calls
        calls += 1
        return nullcontext(httpx.Response(422, json={"name": "invalid_email"}))

    monkeypatch.setattr("app.services.resend_email.httpx.stream", fake_request)
    with pytest.raises(EmailProviderError) as error:
        ResendEmailProvider().send_reply(
            "customer@example.com",
            "support@inbound.example.com",
            "Question",
            "Reply",
            None,
            "stable-key",
        )
    assert error.value.retryable is False
    assert calls == 1


def test_received_email_id_is_validated_before_provider_request(monkeypatch: MonkeyPatch) -> None:
    configure_resend(monkeypatch)
    monkeypatch.setattr(
        "app.services.resend_email.httpx.stream",
        lambda *_args, **_kwargs: pytest.fail("Invalid path input must not reach the provider."),
    )
    with pytest.raises(EmailProviderError) as error:
        ResendEmailProvider().get_received_email("../unexpected-path")
    assert error.value.code == "invalid_email_id"


def test_received_email_response_has_a_size_limit(monkeypatch: MonkeyPatch) -> None:
    configure_resend(monkeypatch)
    monkeypatch.setattr("app.services.resend_email.MAX_PROVIDER_RESPONSE_BYTES", 32)
    monkeypatch.setattr(
        "app.services.resend_email.httpx.stream",
        lambda *_args, **_kwargs: nullcontext(
            httpx.Response(200, json={"text": "x" * 100}, headers={"Content-Length": "111"})
        ),
    )
    with pytest.raises(EmailProviderError) as error:
        ResendEmailProvider().get_received_email("123e4567-e89b-12d3-a456-426614174000")
    assert error.value.code == "email_too_large"
    assert error.value.retryable is False
