from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.models.usage_billing import UsageRateCard
from app.models.user import User
from app.schemas.platform_settings import PlatformAutoAckSettingsUpdate
from app.schemas.usage_billing import UsageRateCardCreate
from app.services.platform_access import require_platform_admin
from app.services.platform_settings import (
    AutoAckDefaults,
    platform_auto_ack_defaults,
    save_platform_auto_ack_defaults,
)
from app.services.shopify_oauth import SHOPIFY_REQUIRED_SCOPE, shopify_ready
from app.services.usage_billing import (
    create_rate_card,
    platform_workspace_rows,
    rate_card_payload,
)

router = APIRouter(prefix="/api/platform", tags=["platform administration"])


@router.get("/settings/automatic-acknowledgment")
def read_auto_ack_settings(
    context: User = Depends(require_platform_admin), db: Session = Depends(get_db)
) -> AutoAckDefaults:
    del context
    return platform_auto_ack_defaults(db)


@router.put("/settings/automatic-acknowledgment")
def update_auto_ack_settings(
    payload: PlatformAutoAckSettingsUpdate,
    context: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> AutoAckDefaults:
    return save_platform_auto_ack_defaults(
        db,
        user_id=context.id,
        auto_ack_enabled=payload.auto_ack_enabled,
        auto_ack_delay_seconds=payload.auto_ack_delay_seconds,
        auto_ack_message=payload.auto_ack_message,
    )


@router.get("/integrations")
def platform_integrations(
    context: User = Depends(require_platform_admin),
) -> dict[str, object]:
    del context
    requirements = [
        {"name": "Shopify app enabled", "configured": settings.shopify_enabled},
        {"name": "Shopify client ID", "configured": bool(settings.shopify_client_id)},
        {"name": "Shopify client secret", "configured": bool(settings.shopify_client_secret)},
        {"name": "Shopify app URL", "configured": bool(settings.shopify_app_url)},
        {"name": "Shopify install URL", "configured": bool(settings.shopify_app_install_url)},
        {"name": "Shopify callback URL", "configured": bool(settings.shopify_callback_url)},
        {
            "name": "Shopify token encryption key",
            "configured": bool(settings.shopify_token_encryption_key),
        },
    ]
    return {
        "shopify": {
            "ready": shopify_ready(),
            "api_version": settings.shopify_api_version,
            "required_scope": SHOPIFY_REQUIRED_SCOPE,
            "requirements": requirements,
            "protected_data_note": (
                "Request protected customer data access in Shopify’s Dev Dashboard. "
                "Phone or email verification also requires the corresponding protected field."
            ),
        }
    }


@router.get("/session")
def platform_session(context: User = Depends(require_platform_admin)) -> dict[str, object]:
    return {
        "user": {"id": context.id, "email": context.email, "name": context.name},
        "platform_admin": True,
    }


@router.get("/control-room")
def control_room(
    period: str | None = Query(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    search: str | None = Query(default=None, max_length=120),
    channel: Literal["sms", "email"] | None = None,
    purpose: str | None = Query(default=None, max_length=40),
    provider: str | None = Query(default=None, max_length=40),
    outcome: Literal["accepted", "delivered", "failed", "undelivered", "unknown"] | None = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    context: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    del context
    try:
        return platform_workspace_rows(
            db,
            period=period,
            search=search,
            channel=channel,
            purpose=purpose,
            provider=provider,
            outcome=outcome,
            offset=offset,
            limit=limit,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_period", "message": "Choose a valid month."},
        ) from error


@router.get("/billing/rate-cards")
def list_rate_cards(
    context: User = Depends(require_platform_admin), db: Session = Depends(get_db)
) -> dict[str, object]:
    del context
    cards = db.scalars(select(UsageRateCard).order_by(UsageRateCard.version.desc()).limit(50)).all()
    return {"rate_cards": [rate_card_payload(db, card) for card in cards]}


@router.post("/billing/rate-cards", status_code=201)
def add_rate_card(
    payload: UsageRateCardCreate,
    context: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    try:
        card = create_rate_card(
            db,
            creator_user_id=context.id,
            effective_month=payload.effective_month,
            currency=payload.currency,
            rates=[rate.model_dump() for rate in payload.rates],
        )
    except ValueError as error:
        raise HTTPException(
            status_code=409,
            detail={"code": "rate_card_conflict", "message": str(error)},
        ) from error
    return rate_card_payload(db, card)
