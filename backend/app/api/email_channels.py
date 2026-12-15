from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentWorkspace, get_current_context, require_owner
from app.config import settings
from app.db import get_db
from app.models.email_channel import EmailChannel
from app.schemas.email_channel import EmailChannelStatus
from app.services.resend_email import resend_ready

router = APIRouter(prefix="/api/channels/email", tags=["channels"])


@router.get("", response_model=EmailChannelStatus)
def read_email_channel(
    context: CurrentWorkspace = Depends(get_current_context), db: Session = Depends(get_db)
) -> EmailChannelStatus:
    channel = db.scalar(
        select(EmailChannel).where(EmailChannel.workspace_id == context.workspace.id)
    )
    return EmailChannelStatus(
        connected=bool(channel and channel.status == "connected"),
        inbound_address=(
            channel.inbound_address if channel and channel.status == "connected" else None
        ),
        provider_ready=resend_ready(),
        last_received_at=channel.last_received_at.isoformat()
        if channel and channel.last_received_at
        else None,
    )


@router.post("/connect", response_model=EmailChannelStatus)
def connect_email_channel(
    context: CurrentWorkspace = Depends(require_owner), db: Session = Depends(get_db)
) -> EmailChannelStatus:
    if not resend_ready():
        raise HTTPException(
            status_code=503,
            detail={
                "code": "email_provider_not_configured",
                "message": "Email channel setup is unavailable until Resend is configured.",
            },
        )
    domain = (settings.email_inbound_domain or "").strip().lower().lstrip("@")
    if not domain or any(character.isspace() for character in domain):
        raise HTTPException(
            status_code=503,
            detail={
                "code": "email_domain_not_configured",
                "message": "The inbound email domain is not configured.",
            },
        )
    address = f"cp-{context.workspace.id.replace('-', '')[:20]}@{domain}"
    channel = db.scalar(
        select(EmailChannel).where(EmailChannel.workspace_id == context.workspace.id)
    )
    if channel:
        channel.status = "connected"
        channel.connected_at = datetime.now(UTC)
    else:
        channel = EmailChannel(
            workspace_id=context.workspace.id,
            inbound_address=address,
            status="connected",
        )
        db.add(channel)
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        channel = db.scalar(
            select(EmailChannel).where(EmailChannel.workspace_id == context.workspace.id)
        )
        if channel is None:
            raise HTTPException(
                status_code=409,
                detail={"code": "email_channel_conflict", "message": "Try connecting again."},
            ) from error
    return EmailChannelStatus(
        connected=channel.status == "connected",
        inbound_address=channel.inbound_address,
        provider_ready=True,
        last_received_at=channel.last_received_at.isoformat() if channel.last_received_at else None,
    )


@router.delete("", response_model=EmailChannelStatus)
def disconnect_email_channel(
    context: CurrentWorkspace = Depends(require_owner), db: Session = Depends(get_db)
) -> EmailChannelStatus:
    channel = db.scalar(
        select(EmailChannel).where(EmailChannel.workspace_id == context.workspace.id)
    )
    if channel:
        channel.status = "disconnected"
        db.commit()
    return EmailChannelStatus(
        connected=False,
        inbound_address=None,
        provider_ready=resend_ready(),
        last_received_at=channel.last_received_at.isoformat()
        if channel and channel.last_received_at
        else None,
    )
