from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.db import get_db
from app.services.email_ingestion import (
    MAX_WEBHOOK_BYTES,
    process_resend_event,
    verify_resend_signature,
)

router = APIRouter(tags=["email webhooks"])


@router.post("/api/webhooks/resend")
async def resend_webhook(request: Request, db: Session = Depends(get_db)) -> dict[str, bool]:
    if (
        not settings.resend_webhook_secret
        or not settings.resend_webhook_secret.get_secret_value().strip()
    ):
        raise HTTPException(
            status_code=503,
            detail={"code": "email_webhook_not_configured", "message": "Webhook is unavailable."},
        )
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > MAX_WEBHOOK_BYTES:
        raise HTTPException(
            status_code=413,
            detail={"code": "webhook_too_large", "message": "The webhook payload is too large."},
        )
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_WEBHOOK_BYTES:
            raise HTTPException(
                status_code=413,
                detail={
                    "code": "webhook_too_large",
                    "message": "The webhook payload is too large.",
                },
            )
    event_id = request.headers.get("svix-id")
    timestamp = request.headers.get("svix-timestamp")
    signature = request.headers.get("svix-signature")
    if not verify_resend_signature(bytes(body), event_id, timestamp, signature):
        raise HTTPException(
            status_code=400,
            detail={
                "code": "invalid_webhook_signature",
                "message": "Webhook signature is invalid.",
            },
        )
    if not event_id:
        raise HTTPException(status_code=400, detail="Missing webhook event ID")
    duplicate, imported = await run_in_threadpool(
        process_resend_event, db, bytes(body), event_id
    )
    return {"received": True, "duplicate": duplicate, "imported": imported}
