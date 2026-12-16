from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models.channel_account import ChannelAccount
from app.models.conversation import Conversation, Message
from app.services.meta_channels import (
    MetaProviderError,
    decrypt_access_token,
    send_channel_text,
)

REPLY_WINDOW = timedelta(hours=24)
HUMAN_AGENT_WINDOW = timedelta(days=7)
CLICK_TO_MESSAGE_AD_WINDOW = timedelta(days=7)
MAX_DELIVERY_ATTEMPTS = 8
RETRYABLE_DELIVERY_CODES = {"meta_rate_limited", "meta_connect_failed"}


def deliver_channel_message(db: Session, message_id: str, workspace_id: str) -> Message:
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
    if (
        message.status == "queued"
        and message.delivery_attempts > 0
        and message.delivery_error_code not in RETRYABLE_DELIVERY_CODES
    ):
        started_at = _as_utc(message.delivery_started_at) if message.delivery_started_at else None
        if started_at and datetime.now(UTC) - started_at > timedelta(minutes=2):
            message.status = "failed"
            message.delivery_error_code = "delivery_unknown"
            db.commit()
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "delivery_unknown",
                    "message": "Check the channel inbox before sending this reply again.",
                },
            )
        raise HTTPException(
            status_code=409,
            detail={
                "code": "delivery_in_progress",
                "message": "This reply is still being delivered. Check again shortly.",
            },
        )
    if message.role not in {"agent", "human"} or message.status not in {"draft", "queued"}:
        raise HTTPException(
            status_code=409,
            detail={"code": "invalid_message_state", "message": "This reply cannot be delivered."},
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
    if not conversation.channel_account_id or not conversation.customer_external_id:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "channel_identity_missing",
                "message": "The original channel account or customer identity is unavailable.",
            },
        )
    account = db.scalar(
        select(ChannelAccount)
        .where(
            ChannelAccount.id == conversation.channel_account_id,
            ChannelAccount.workspace_id == workspace_id,
        )
        .with_for_update()
    )
    if account is None or account.status != "connected" or not account.access_token_encrypted:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "channel_account_disconnected",
                "message": "Reconnect this channel account to reply.",
            },
        )
    now = datetime.now(UTC)
    if account.token_expires_at and _as_utc(account.token_expires_at) <= now:
        account.status = "reauth_required"
        account.last_error_code = "token_expired"
        db.commit()
        raise HTTPException(
            status_code=409,
            detail={
                "code": "channel_reauth_required",
                "message": "Reconnect this account before replying.",
            },
        )
    elapsed = (
        now - _as_utc(conversation.last_customer_message_at)
        if conversation.last_customer_message_at
        else None
    )
    ad_window_started_at = conversation.meta_click_to_message_started_at
    ad_window_open = bool(
        account.provider in {"facebook", "instagram"}
        and ad_window_started_at
        and now - _as_utc(ad_window_started_at) <= CLICK_TO_MESSAGE_AD_WINDOW
    )
    standard_window_open = bool(elapsed is not None and elapsed <= REPLY_WINDOW) or ad_window_open
    human_agent_tag = bool(
        settings.meta_human_agent_enabled
        and elapsed
        and not standard_window_open
        and message.role == "human"
        and account.provider in {"facebook", "instagram"}
        and elapsed <= HUMAN_AGENT_WINDOW
    )
    if not standard_window_open and not human_agent_tag:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "reply_window_expired",
                "message": (
                    "This channel's reply window has closed. "
                    "Start a new customer conversation to reply."
                ),
            },
        )
    message_bytes = len(message.content.encode("utf-8"))
    if account.provider == "instagram" and message_bytes > 1000:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "instagram_message_too_long",
                "message": "Instagram replies must be 1,000 UTF-8 bytes or fewer.",
            },
        )
    if account.provider == "whatsapp" and len(message.content) > 4096:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "whatsapp_message_too_long",
                "message": "WhatsApp replies must be 4,096 characters or fewer.",
            },
        )
    if message.delivery_attempts >= MAX_DELIVERY_ATTEMPTS:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "delivery_attempt_limit",
                "message": "Retry limit reached for this reply.",
            },
        )
    try:
        token = decrypt_access_token(account.access_token_encrypted)
    except MetaProviderError as error:
        account.status = "reauth_required"
        account.last_error_code = error.code
        db.commit()
        raise HTTPException(
            status_code=409,
            detail={
                "code": "channel_reauth_required",
                "message": "Reconnect this account before replying.",
            },
        ) from error

    message.status = "queued"
    message.delivery_error_code = None
    message.delivery_started_at = message.delivery_started_at or now
    message.delivery_attempts += 1
    db.flush()
    provider = account.provider
    provider_account_id = account.external_account_id
    customer_id = conversation.customer_external_id
    content = message.content
    db.commit()

    try:
        if human_agent_tag:
            external_id = send_channel_text(
                provider,
                provider_account_id,
                customer_id,
                content,
                token,
                human_agent_tag=True,
            )
        else:
            external_id = send_channel_text(
                provider, provider_account_id, customer_id, content, token
            )
        if not external_id:
            raise MetaProviderError("delivery_unknown")
    except MetaProviderError as error:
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
            ) from error
        if current.status != "sent":
            current.delivery_error_code = error.code
            current.status = "queued" if error.retryable else "failed"
            db.commit()
        db.refresh(current)
        return current

    current_account = db.scalar(
        select(ChannelAccount)
        .where(
            ChannelAccount.id == account.id,
            ChannelAccount.workspace_id == workspace_id,
        )
        .with_for_update()
    )
    current = db.scalar(
        select(Message)
        .where(Message.id == message_id, Message.workspace_id == workspace_id)
        .with_for_update()
    )
    if current is None or current_account is None:
        raise HTTPException(
            status_code=500,
            detail={
                "code": "delivery_record_missing",
                "message": "Delivery status is unavailable.",
            },
        )
    current.status = "sent"
    current.external_message_id = external_id
    current.delivery_error_code = None
    if current_account.provider == "whatsapp":
        from app.services.meta_ingestion import apply_pending_whatsapp_failure

        apply_pending_whatsapp_failure(db, current_account.id, external_id, current)
    db.commit()
    db.refresh(current)
    return current


def deliver_message(db: Session, message_id: str, workspace_id: str) -> Message:
    message = db.scalar(
        select(Message).where(Message.id == message_id, Message.workspace_id == workspace_id)
    )
    if message is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "message_not_found", "message": "Message not found."},
        )
    if message.status == "sent":
        return message
    conversation = db.scalar(
        select(Conversation).where(
            Conversation.id == message.conversation_id,
            Conversation.workspace_id == workspace_id,
        )
    )
    if conversation is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "conversation_not_found", "message": "Conversation not found."},
        )
    if conversation.channel == "email" or conversation.channel == "simulated":
        from app.services.email_delivery import deliver_email_message

        return deliver_email_message(db, message_id, workspace_id)
    return deliver_channel_message(db, message_id, workspace_id)


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
