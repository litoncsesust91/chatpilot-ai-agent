import hmac

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.db import get_db
from app.services.meta_channels import verify_meta_signature
from app.services.meta_ingestion import process_meta_event

router = APIRouter(tags=["Meta webhooks"])
MAX_WEBHOOK_BYTES = 1_000_000


@router.get("/api/webhooks/meta")
def verify_webhook(
    mode: str = Query(alias="hub.mode"),
    token: str = Query(alias="hub.verify_token"),
    challenge: str = Query(alias="hub.challenge"),
) -> PlainTextResponse:
    expected = settings.meta_webhook_verify_token
    if (
        not expected
        or mode != "subscribe"
        or not hmac.compare_digest(token, expected.get_secret_value())
    ):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "webhook_verification_failed",
                "message": "Webhook verification failed.",
            },
        )
    return PlainTextResponse(challenge)


@router.post("/api/webhooks/meta")
async def receive_webhook(request: Request, db: Session = Depends(get_db)) -> dict[str, int | bool]:
    if not settings.meta_app_secret:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "meta_webhook_not_configured",
                "message": "The Meta webhook is not configured.",
            },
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
    if not verify_meta_signature(bytes(body), request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(
            status_code=400,
            detail={
                "code": "invalid_webhook_signature",
                "message": "Webhook signature is invalid.",
            },
        )
    received, imported = await run_in_threadpool(process_meta_event, db, bytes(body))
    return {"received": True, "events": received, "imported": imported}
