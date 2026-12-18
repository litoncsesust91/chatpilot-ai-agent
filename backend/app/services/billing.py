from datetime import UTC, datetime
from typing import Any, cast

import stripe
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.models.subscription import Subscription
from app.models.webhook_event import WebhookEvent
from app.models.workspace import Workspace


def create_stripe_client() -> stripe.StripeClient:
    if settings.stripe_secret_key is None:
        raise HTTPException(
            status_code=503,
            detail={"code": "payments_not_configured", "message": "Payments are not configured."},
        )
    return stripe.StripeClient(settings.stripe_secret_key.get_secret_value(), max_network_retries=2)


def ensure_payments_enabled() -> None:
    if settings.shopify_public_app:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "shopify_app_pricing_required",
                "message": "Stripe billing is unavailable for the Shopify App Store version.",
            },
        )
    if not settings.payments_enabled:
        raise HTTPException(
            status_code=503,
            detail={"code": "payments_disabled", "message": "Billing is currently unavailable."},
        )


def checkout_url(workspace: Workspace, email: str, idempotency_key: str) -> str:
    ensure_payments_enabled()
    if not settings.stripe_price_pro_monthly:
        raise HTTPException(
            status_code=503,
            detail={"code": "price_not_configured", "message": "The Pro plan is not configured."},
        )
    subscription = workspace.subscription
    params: dict[str, Any] = {
        "mode": "subscription",
        "line_items": [{"price": settings.stripe_price_pro_monthly, "quantity": 1}],
        "success_url": (
            f"{settings.app_base_url.rstrip('/')}/settings?billing=success"
            "&session_id={CHECKOUT_SESSION_ID}"
        ),
        "cancel_url": f"{settings.app_base_url.rstrip('/')}/settings?billing=cancelled",
        "client_reference_id": workspace.id,
        "metadata": {"workspace_id": workspace.id},
        "subscription_data": {"metadata": {"workspace_id": workspace.id}},
    }
    if subscription and subscription.stripe_customer_id:
        params["customer"] = subscription.stripe_customer_id
    else:
        params["customer_email"] = email
    try:
        session = create_stripe_client().v1.checkout.sessions.create(
            cast(Any, params), options={"idempotency_key": idempotency_key}
        )
    except stripe.StripeError as error:
        raise HTTPException(
            status_code=502,
            detail={
                "code": "checkout_unavailable",
                "message": "Checkout could not be started. Try again.",
            },
        ) from error
    if not session.url:
        raise HTTPException(
            status_code=502,
            detail={
                "code": "checkout_unavailable",
                "message": "Checkout did not return a destination.",
            },
        )
    return session.url


def portal_url(workspace: Workspace) -> str:
    ensure_payments_enabled()
    subscription = workspace.subscription
    if not subscription or not subscription.stripe_customer_id:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "customer_not_linked",
                "message": "Complete a subscription checkout before opening billing settings.",
            },
        )
    try:
        session = create_stripe_client().v1.billing_portal.sessions.create(
            {
                "customer": subscription.stripe_customer_id,
                "return_url": f"{settings.app_base_url.rstrip('/')}/settings",
            }
        )
    except stripe.StripeError as error:
        raise HTTPException(
            status_code=502,
            detail={
                "code": "portal_unavailable",
                "message": "Billing settings could not be opened. Try again.",
            },
        ) from error
    if not session.url:
        raise HTTPException(
            status_code=502,
            detail={
                "code": "portal_unavailable",
                "message": "Billing settings did not return a destination.",
            },
        )
    return session.url


def process_webhook(db: Session, payload: bytes, signature: str | None) -> bool:
    ensure_payments_enabled()
    if not signature or settings.stripe_webhook_secret is None:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "invalid_webhook",
                "message": "Webhook signature is missing or invalid.",
            },
        )
    try:
        event = cast(Any, stripe.Webhook).construct_event(
            payload, signature, settings.stripe_webhook_secret.get_secret_value()
        )
    except (ValueError, stripe.SignatureVerificationError) as error:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "invalid_webhook",
                "message": "Webhook signature is missing or invalid.",
            },
        ) from error

    event_id = str(event["id"])
    event_type = str(event["type"])
    if db.get(WebhookEvent, event_id) is not None:
        return True
    db.add(WebhookEvent(stripe_event_id=event_id, type=event_type))
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        return True

    obj = event["data"]["object"]
    if event_type == "checkout.session.completed":
        _link_checkout_customer(db, obj)
    elif event_type in {
        "customer.subscription.created",
        "customer.subscription.updated",
        "customer.subscription.deleted",
    }:
        _apply_subscription_event(db, obj, int(event.get("created", 0)))
    db.commit()
    return False


def _link_checkout_customer(db: Session, checkout: Any) -> None:
    workspace_id = _metadata_value(checkout, "workspace_id") or checkout.get("client_reference_id")
    if not workspace_id:
        return
    subscription = db.scalar(
        select(Subscription).where(Subscription.workspace_id == str(workspace_id))
    )
    if subscription is None:
        return
    customer_id = _stripe_id(checkout.get("customer"))
    subscription_id = _stripe_id(checkout.get("subscription"))
    if customer_id:
        subscription.stripe_customer_id = customer_id
    if subscription_id:
        subscription.stripe_subscription_id = subscription_id


def _apply_subscription_event(db: Session, obj: Any, event_created: int) -> None:
    subscription_id = _stripe_id(obj.get("id"))
    workspace_id = _metadata_value(obj, "workspace_id")
    query = select(Subscription)
    if workspace_id:
        query = query.where(Subscription.workspace_id == str(workspace_id))
    elif subscription_id:
        query = query.where(Subscription.stripe_subscription_id == subscription_id)
    else:
        return
    record = db.scalar(query.with_for_update())
    if record is None or event_created < record.stripe_event_created:
        return

    item_data = obj.get("items", {}).get("data", [])
    price_ids = {_stripe_id(item.get("price")) for item in item_data}
    price_ids.discard(None)
    record.plan = "pro" if settings.stripe_price_pro_monthly in price_ids else "free"
    record.status = str(obj.get("status", "incomplete"))
    record.stripe_event_created = event_created
    record.stripe_customer_id = _stripe_id(obj.get("customer")) or record.stripe_customer_id
    record.stripe_subscription_id = subscription_id or record.stripe_subscription_id
    record.current_period_start = _stripe_time(obj.get("current_period_start"))
    record.current_period_end = _stripe_time(obj.get("current_period_end"))


def _metadata_value(obj: Any, key: str) -> str | None:
    metadata = obj.get("metadata") or {}
    value = metadata.get(key)
    return str(value) if value else None


def _stripe_id(value: Any) -> str | None:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        identifier = value.get("id")
        return str(identifier) if identifier else None
    identifier = getattr(value, "id", None)
    if identifier:
        return str(identifier)
    return None


def _stripe_time(value: Any) -> datetime | None:
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=UTC)
    return None
