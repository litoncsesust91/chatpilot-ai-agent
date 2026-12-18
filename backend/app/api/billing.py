from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import HttpUrl, TypeAdapter
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.dependencies import CurrentWorkspace, get_current_context, require_owner
from app.config import settings
from app.db import get_db
from app.schemas.billing import BillingStatus, CheckoutResponse, PortalResponse
from app.services.billing import checkout_url, portal_url, process_webhook

router = APIRouter(tags=["billing"])
MAX_STRIPE_WEBHOOK_BYTES = 1_000_000
http_url_adapter = TypeAdapter(HttpUrl)


@router.get("/api/billing/status", response_model=BillingStatus)
def billing_status(context: CurrentWorkspace = Depends(get_current_context)) -> BillingStatus:
    period_end = (
        context.workspace.subscription.current_period_end
        if context.workspace.subscription
        else None
    )
    return BillingStatus(
        plan="free" if settings.shopify_public_app else context.plan,
        status=(
            "active"
            if settings.shopify_public_app
            else context.workspace.subscription.status
            if context.workspace.subscription
            else "active"
        ),
        current_period_end=(
            None if settings.shopify_public_app else period_end.isoformat() if period_end else None
        ),
        payments_enabled=settings.payments_enabled and not settings.shopify_public_app,
        shopify_public_app=settings.shopify_public_app,
    )


@router.post("/api/billing/checkout", response_model=CheckoutResponse)
def create_checkout(
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=16, max_length=128),
    context: CurrentWorkspace = Depends(require_owner),
) -> CheckoutResponse:
    return CheckoutResponse(
        url=http_url_adapter.validate_python(
            checkout_url(context.workspace, context.user.email, idempotency_key)
        )
    )


@router.post("/api/billing/portal", response_model=PortalResponse)
def create_portal(context: CurrentWorkspace = Depends(require_owner)) -> PortalResponse:
    return PortalResponse(url=http_url_adapter.validate_python(portal_url(context.workspace)))


@router.post("/api/webhooks/stripe")
async def stripe_webhook(
    request: Request,
    response: Response,
    stripe_signature: str | None = Header(default=None, alias="Stripe-Signature"),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    length = request.headers.get("content-length", "")
    if length.isdigit() and (len(length) > 10 or int(length) > MAX_STRIPE_WEBHOOK_BYTES):
        raise HTTPException(
            status_code=413,
            detail={"code": "webhook_too_large", "message": "The webhook payload is too large."},
        )
    payload = bytearray()
    async for chunk in request.stream():
        payload.extend(chunk)
        if len(payload) > MAX_STRIPE_WEBHOOK_BYTES:
            raise HTTPException(
                status_code=413,
                detail={
                    "code": "webhook_too_large",
                    "message": "The webhook payload is too large.",
                },
            )
    duplicate = await run_in_threadpool(process_webhook, db, bytes(payload), stripe_signature)
    response.status_code = 200
    return {"received": True, "duplicate": duplicate}
