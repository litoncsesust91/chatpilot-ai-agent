import hashlib
import hmac
import json
import time
from types import SimpleNamespace
from typing import Any

from fastapi.testclient import TestClient
from pytest import MonkeyPatch

from app.config import settings

WEBHOOK_SECRET = "whsec_chatpilot_test_secret"


def signup(client: TestClient) -> tuple[str, dict[str, str]]:
    response = client.post(
        "/api/auth/signup",
        json={
            "email": "billing@example.com",
            "password": "correct horse battery staple",
            "name": "Billing Owner",
        },
    )
    assert response.status_code == 201
    workspace_id = client.get("/api/auth/me").json()["workspace"]["id"]
    return workspace_id, {"X-CSRF-Token": client.cookies["chatpilot_csrf"]}


def signed_event(event: dict[str, object]) -> tuple[bytes, str]:
    timestamp = int(time.time())
    body = json.dumps(event, separators=(",", ":")).encode()
    digest = hmac.new(
        WEBHOOK_SECRET.encode(), str(timestamp).encode() + b"." + body, hashlib.sha256
    ).hexdigest()
    return body, f"t={timestamp},v1={digest}"


def subscription_event(
    workspace_id: str,
    event_id: str,
    event_created: int,
    status: str = "active",
    period_end: int | None = None,
) -> dict[str, object]:
    now = int(time.time())
    return {
        "id": event_id,
        "object": "event",
        "type": "customer.subscription.updated",
        "created": event_created,
        "data": {
            "object": {
                "id": "sub_chatpilot_1",
                "customer": "cus_chatpilot_1",
                "status": status,
                "metadata": {"workspace_id": workspace_id},
                "current_period_start": now - 100,
                "current_period_end": period_end if period_end is not None else now + 10_000,
                "items": {"data": [{"price": {"id": "price_chatpilot_pro"}}]},
            }
        },
    }


def configure_payments(monkeypatch: MonkeyPatch) -> None:
    from pydantic import SecretStr

    monkeypatch.setattr(settings, "payments_enabled", True)
    monkeypatch.setattr(settings, "stripe_secret_key", SecretStr("sk_test_chatpilot"))
    monkeypatch.setattr(settings, "stripe_webhook_secret", SecretStr(WEBHOOK_SECRET))
    monkeypatch.setattr(settings, "stripe_price_pro_monthly", "price_chatpilot_pro")


def test_signed_webhook_grants_and_revokes_entitlements_idempotently(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    configure_payments(monkeypatch)
    workspace_id, _ = signup(client)
    timestamp = int(time.time())
    body, signature = signed_event(subscription_event(workspace_id, "evt_active", timestamp))
    response = client.post(
        "/api/webhooks/stripe", content=body, headers={"Stripe-Signature": signature}
    )
    assert response.status_code == 200
    assert response.json()["duplicate"] is False
    assert client.get("/api/billing/status").json()["plan"] == "pro"

    repeated = client.post(
        "/api/webhooks/stripe", content=body, headers={"Stripe-Signature": signature}
    )
    assert repeated.status_code == 200
    assert repeated.json()["duplicate"] is True

    stale_body, stale_signature = signed_event(
        subscription_event(workspace_id, "evt_stale", timestamp - 1, status="past_due")
    )
    assert (
        client.post(
            "/api/webhooks/stripe",
            content=stale_body,
            headers={"Stripe-Signature": stale_signature},
        ).status_code
        == 200
    )
    assert client.get("/api/billing/status").json()["plan"] == "pro"

    future_end = int(time.time()) + 5_000
    cancel_body, cancel_signature = signed_event(
        subscription_event(
            workspace_id,
            "evt_cancel_period_end",
            timestamp + 2,
            status="canceled",
            period_end=future_end,
        )
    )
    assert (
        client.post(
            "/api/webhooks/stripe",
            content=cancel_body,
            headers={"Stripe-Signature": cancel_signature},
        ).status_code
        == 200
    )
    assert client.get("/api/billing/status").json()["plan"] == "pro"

    expired_body, expired_signature = signed_event(
        subscription_event(
            workspace_id,
            "evt_expired",
            timestamp + 3,
            status="canceled",
            period_end=int(time.time()) - 10,
        )
    )
    assert (
        client.post(
            "/api/webhooks/stripe",
            content=expired_body,
            headers={"Stripe-Signature": expired_signature},
        ).status_code
        == 200
    )
    assert client.get("/api/billing/status").json()["plan"] == "free"


def test_invalid_webhook_signature_is_rejected(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    configure_payments(monkeypatch)
    response = client.post(
        "/api/webhooks/stripe", content=b"{}", headers={"Stripe-Signature": "t=1,v1=bad"}
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_webhook"


def test_checkout_redirect_does_not_change_entitlements(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    configure_payments(monkeypatch)
    _, csrf = signup(client)

    class FakeCreate:
        def __init__(self) -> None:
            self.params: dict[str, Any] = {}
            self.options: dict[str, Any] = {}

        def create(self, params: dict[str, Any], options: dict[str, Any]) -> SimpleNamespace:
            self.params = params
            self.options = options
            return SimpleNamespace(url="https://checkout.stripe.com/test-session")

    checkout_create = FakeCreate()
    client_stub = SimpleNamespace(
        v1=SimpleNamespace(checkout=SimpleNamespace(sessions=checkout_create))
    )
    monkeypatch.setattr("app.services.billing.create_stripe_client", lambda: client_stub)

    response = client.post(
        "/api/billing/checkout",
        headers={**csrf, "Idempotency-Key": "checkout-idempotency-001"},
    )
    assert response.status_code == 200
    assert response.json()["url"] == "https://checkout.stripe.com/test-session"
    assert checkout_create.options["idempotency_key"] == "checkout-idempotency-001"
    assert "workspace_id" in checkout_create.params["metadata"]
    assert client.get("/api/billing/status").json()["plan"] == "free"


def test_shopify_public_free_launch_overrides_stale_stripe_entitlements(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    configure_payments(monkeypatch)
    workspace_id, csrf = signup(client)
    timestamp = int(time.time())
    body, signature = signed_event(subscription_event(workspace_id, "evt_prior_pro", timestamp))
    activated = client.post(
        "/api/webhooks/stripe", content=body, headers={"Stripe-Signature": signature}
    )
    assert activated.status_code == 200
    assert client.get("/api/billing/status").json()["plan"] == "pro"

    monkeypatch.setattr(settings, "shopify_enabled", True)
    monkeypatch.setattr(settings, "shopify_public_app", True)
    status = client.get("/api/billing/status")
    assert status.status_code == 200
    assert status.json() == {
        "plan": "free",
        "status": "active",
        "current_period_end": None,
        "payments_enabled": False,
        "shopify_public_app": True,
    }
    assert client.get("/api/auth/me").json()["plan"] == "free"

    blocked = client.post(
        "/api/billing/checkout",
        headers={**csrf, "Idempotency-Key": "public-free-checkout-001"},
    )
    assert blocked.status_code == 503
    assert blocked.json()["error"]["code"] == "shopify_app_pricing_required"
    portal = client.post("/api/billing/portal", headers=csrf)
    assert portal.status_code == 503
    assert portal.json()["error"]["code"] == "shopify_app_pricing_required"

    new_body, new_signature = signed_event(
        subscription_event(workspace_id, "evt_public_stripe_rejected", timestamp + 1)
    )
    stripe_event = client.post(
        "/api/webhooks/stripe",
        content=new_body,
        headers={"Stripe-Signature": new_signature},
    )
    assert stripe_event.status_code == 503
    assert stripe_event.json()["error"]["code"] == "shopify_app_pricing_required"


def test_stripe_webhook_rejects_oversized_payload_before_parsing(client: TestClient) -> None:
    from app.api.billing import MAX_STRIPE_WEBHOOK_BYTES

    response = client.post(
        "/api/webhooks/stripe", content=b"x" * (MAX_STRIPE_WEBHOOK_BYTES + 1)
    )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "webhook_too_large"


def test_payments_disabled_returns_no_checkout_url(
    client: TestClient, monkeypatch: MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "payments_enabled", False)
    _, csrf = signup(client)
    response = client.post(
        "/api/billing/checkout",
        headers={**csrf, "Idempotency-Key": "checkout-disabled-001"},
    )
    assert response.status_code == 503
