from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.auto_acknowledgment import AutoAcknowledgment
from app.models.conversation import Conversation, Message
from app.models.email_channel import EmailChannel
from app.services.resend_email import EmailProviderError, ResendEmailProvider, resend_ready
from app.services.usage_billing import record_message_usage

IDEMPOTENCY_WINDOW = timedelta(hours=23)
MAX_DELIVERY_ATTEMPTS = 8


def deliver_email_message(
    db: Session,
    message_id: str,
    workspace_id: str,
    provider: ResendEmailProvider | None = None,
) -> Message:
    message = db.scalar(
        select(Message)
        .where(Message.id == message_id, Message.workspace_id == workspace_id)
        .with_for_update()
    )
    if message is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "message_not_found", "message": "Message not found."},
        )
    if message.status == "sent":
        return message
    if message.role not in {"agent", "human"} or message.status not in {"draft", "queued"}:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "invalid_message_state",
                "message": "Only an unsent reply can be delivered.",
            },
        )
    conversation = db.scalar(
        select(Conversation)
        .where(
            Conversation.id == message.conversation_id,
            Conversation.workspace_id == workspace_id,
        )
        .with_for_update()
    )
    if conversation is None or conversation.status != "open":
        raise HTTPException(
            status_code=409,
            detail={"code": "conversation_closed", "message": "This conversation is closed."},
        )
    if conversation.channel == "simulated":
        message.status = "sent"
        db.commit()
        db.refresh(message)
        return message
    if conversation.channel != "email":
        raise HTTPException(
            status_code=503,
            detail={
                "code": "channel_delivery_unavailable",
                "message": "Reply delivery is not connected for this channel yet.",
            },
        )
    if not conversation.customer_email or not resend_ready():
        raise HTTPException(
            status_code=503,
            detail={
                "code": "email_delivery_unavailable",
                "message": "Email delivery is not configured for this conversation.",
            },
        )
    channel = db.scalar(
        select(EmailChannel).where(
            EmailChannel.workspace_id == workspace_id, EmailChannel.status == "connected"
        )
    )
    if channel is None:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "email_channel_disconnected",
                "message": "Reconnect the email inbox to reply.",
            },
        )

    now = datetime.now(UTC)
    if message.delivery_started_at:
        started = _as_utc(message.delivery_started_at)
        if now - started > IDEMPOTENCY_WINDOW:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "delivery_retry_window_expired",
                    "message": (
                        "This email cannot be retried safely. "
                        "Check delivery status before sending again."
                    ),
                },
            )
    if message.delivery_attempts >= MAX_DELIVERY_ATTEMPTS:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "delivery_attempt_limit",
                "message": "Automatic retries stopped. Check the email provider before retrying.",
            },
        )
    message.status = "queued"
    message.delivery_error_code = None
    message.delivery_started_at = message.delivery_started_at or now
    message.delivery_attempts += 1
    db.flush()
    reply_to = _latest_external_message(db, conversation.id, workspace_id, message.id)
    idempotency_key = f"chatpilot-reply-{message.id}"
    subject = conversation.subject
    recipient = conversation.customer_email
    content = message.content
    is_auto_ack = db.scalar(
        select(AutoAcknowledgment.id).where(
            AutoAcknowledgment.workspace_id == workspace_id,
            AutoAcknowledgment.response_message_id == message.id,
        )
    )
    usage_purpose = "auto_acknowledgment" if is_auto_ack else "customer_reply"
    usage_key = f"email-send:{message.id}"
    record_message_usage(
        db,
        workspace_id=workspace_id,
        event_key=usage_key,
        channel="email",
        purpose=usage_purpose,
        provider="resend",
        outcome="unknown",
    )
    db.commit()

    try:
        email_provider = provider or ResendEmailProvider()
        external_message_id = email_provider.send_reply(
            recipient,
            channel.inbound_address,
            subject,
            content,
            reply_to,
            idempotency_key,
        )
    except EmailProviderError as error:
        current = db.scalar(
            select(Message)
            .where(Message.id == message_id, Message.workspace_id == workspace_id)
            .with_for_update()
        )
        if current and current.status != "sent":
            current.delivery_error_code = error.code
            if not error.retryable:
                current.status = "failed"
            record_message_usage(
                db,
                workspace_id=workspace_id,
                event_key=usage_key,
                channel="email",
                purpose=usage_purpose,
                provider="resend",
                outcome="unknown" if error.retryable else "failed",
            )
            db.commit()
        if current is None:
            raise HTTPException(
                status_code=500,
                detail={
                    "code": "delivery_record_missing",
                    "message": "Delivery status is unavailable.",
                },
            ) from error
        db.refresh(current)
        return current

    current = db.scalar(
        select(Message)
        .where(Message.id == message_id, Message.workspace_id == workspace_id)
        .with_for_update()
    )
    if current is None:
        raise HTTPException(
            status_code=500,
            detail={
                "code": "delivery_record_missing",
                "message": "Delivery status is unavailable.",
            },
        )
    current.status = "sent"
    current.delivery_error_code = None
    current.external_message_id = external_message_id or current.external_message_id
    current.delivery_error_code = None
    record_message_usage(
        db,
        workspace_id=workspace_id,
        event_key=usage_key,
        channel="email",
        purpose=usage_purpose,
        provider="resend",
        outcome="accepted",
        provider_message_id=external_message_id,
    )
    db.commit()
    db.refresh(current)
    return current


def _latest_external_message(
    db: Session, conversation_id: str, workspace_id: str, current_message_id: str
) -> str | None:
    return db.scalar(
        select(Message.external_message_id)
        .where(
            Message.conversation_id == conversation_id,
            Message.workspace_id == workspace_id,
            Message.id != current_message_id,
            Message.external_message_id.is_not(None),
        )
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(1)
    )


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
