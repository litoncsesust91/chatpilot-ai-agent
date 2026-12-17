import logging
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.auto_acknowledgment import AutoAcknowledgment
from app.models.conversation import Conversation, Message
from app.models.workspace import Workspace
from app.services.channel_delivery import deliver_message
from app.services.platform_settings import platform_auto_ack_defaults

logger = logging.getLogger(__name__)
PROCESSING_LEASE = timedelta(minutes=5)
DELIVERY_RETRY_DELAY = timedelta(seconds=30)


def schedule_auto_acknowledgment(
    db: Session, conversation: Conversation, customer_message: Message
) -> AutoAcknowledgment | None:
    workspace = db.get(Workspace, conversation.workspace_id)
    if workspace is None:
        return None
    defaults = platform_auto_ack_defaults(db)
    enabled = (
        workspace.auto_ack_enabled
        if workspace.auto_ack_enabled is not None
        else defaults["auto_ack_enabled"]
    )
    if not enabled:
        return None
    delay = (
        workspace.auto_ack_delay_seconds
        if workspace.auto_ack_delay_seconds is not None
        else defaults["auto_ack_delay_seconds"]
    )
    message = workspace.auto_ack_message or defaults["auto_ack_message"]
    due_at = datetime.now(UTC) + timedelta(seconds=delay)
    job = AutoAcknowledgment(
        workspace_id=conversation.workspace_id,
        conversation_id=conversation.id,
        customer_message_id=customer_message.id,
        message_content=message,
        due_at=due_at,
    )
    db.add(job)
    return job


def claim_due_auto_acknowledgment(db: Session) -> str | None:
    now = datetime.now(UTC)
    job = db.scalar(
        select(AutoAcknowledgment)
        .where(
            or_(
                (AutoAcknowledgment.status == "pending")
                & (AutoAcknowledgment.due_at <= now),
                (AutoAcknowledgment.status == "processing")
                & (AutoAcknowledgment.locked_at <= now - PROCESSING_LEASE),
            )
        )
        .order_by(AutoAcknowledgment.due_at, AutoAcknowledgment.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if job is None:
        db.rollback()
        return None
    job.status = "processing"
    job.locked_at = now
    db.commit()
    return job.id


def process_auto_acknowledgment(db: Session, job_id: str) -> None:
    job = db.scalar(
        select(AutoAcknowledgment)
        .where(AutoAcknowledgment.id == job_id)
        .with_for_update()
    )
    if job is None or job.status != "processing":
        db.rollback()
        return
    workspace = db.get(Workspace, job.workspace_id)
    defaults = platform_auto_ack_defaults(db)
    enabled = (
        workspace.auto_ack_enabled
        if workspace is not None and workspace.auto_ack_enabled is not None
        else defaults["auto_ack_enabled"]
    )
    if not enabled:
        job.status = "skipped"
        job.locked_at = None
        db.commit()
        return
    conversation = db.scalar(
        select(Conversation)
        .where(
            Conversation.id == job.conversation_id,
            Conversation.workspace_id == job.workspace_id,
        )
        .with_for_update()
    )
    customer_message = db.get(Message, job.customer_message_id)
    if conversation is None or conversation.status != "open" or customer_message is None:
        job.status = "skipped"
        job.locked_at = None
        db.commit()
        return

    response = db.get(Message, job.response_message_id) if job.response_message_id else None
    if job.response_message_id and response is None:
        job.status = "failed"
        job.locked_at = None
        db.commit()
        return
    if response is not None and response.status == "sent":
        job.status = "sent"
        job.locked_at = None
        db.commit()
        return

    latest_customer_id = db.scalar(
        select(Message.id)
        .where(
            Message.conversation_id == conversation.id,
            Message.workspace_id == job.workspace_id,
            Message.role == "customer",
        )
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(1)
    )
    other_reply = db.scalar(
        select(Message.id)
        .where(
            Message.conversation_id == conversation.id,
            Message.workspace_id == job.workspace_id,
            Message.role.in_(("agent", "human")),
            Message.status.in_(("sent", "queued")),
            Message.created_at > customer_message.created_at,
            Message.id != (response.id if response is not None else ""),
        )
        .limit(1)
    )
    if latest_customer_id != customer_message.id or other_reply is not None:
        if response is not None and response.status != "sent":
            response.status = "failed"
            response.delivery_error_code = "auto_ack_superseded"
        job.status = "skipped"
        job.locked_at = None
        db.commit()
        return

    if response is None:
        response = Message(
            conversation_id=conversation.id,
            workspace_id=job.workspace_id,
            role="agent",
            content=job.message_content,
            status="sent" if conversation.channel == "simulated" else "queued",
            idempotency_key=f"auto-ack:{job.id}",
            is_automatic_ack=True,
        )
        db.add(response)
        db.flush()
        job.response_message_id = response.id
        db.commit()

    if response.status == "sent":
        _finish_job(db, job_id, "sent")
        return
    try:
        delivered = deliver_message(db, response.id, job.workspace_id)
    except HTTPException as error:
        detail = error.detail
        delivery_code = (
            detail.get("code")
            if isinstance(detail, dict) and isinstance(detail.get("code"), str)
            else "auto_ack_delivery_unavailable"
        )
        logger.info(
            "Automatic acknowledgment could not be delivered",
            extra={"job_id": job_id, "status_code": error.status_code},
        )
        _mark_delivery_failed(db, job_id, response.id, delivery_code)
        return
    except Exception as error:
        logger.error(
            "Automatic acknowledgment delivery failed",
            extra={"job_id": job_id, "error_type": type(error).__name__},
        )
        _mark_delivery_failed(db, job_id, response.id, "auto_ack_delivery_error")
        return

    if delivered.status == "sent":
        _finish_job(db, job_id, "sent")
    elif delivered.status == "queued":
        pending = db.get(AutoAcknowledgment, job_id)
        if pending is not None:
            pending.status = "pending"
            pending.due_at = datetime.now(UTC) + DELIVERY_RETRY_DELAY
            pending.locked_at = None
            db.commit()
    else:
        _finish_job(db, job_id, "failed")


def _finish_job(db: Session, job_id: str, status: str) -> None:
    job = db.get(AutoAcknowledgment, job_id)
    if job is not None:
        job.status = status
        job.locked_at = None
        db.commit()


def _mark_delivery_failed(
    db: Session, job_id: str, message_id: str, error_code: str
) -> None:
    message = db.get(Message, message_id)
    if message is not None and message.status != "sent":
        message.status = "failed"
        message.delivery_error_code = message.delivery_error_code or error_code
    job = db.get(AutoAcknowledgment, job_id)
    if job is not None:
        job.status = "failed"
        job.locked_at = None
    db.commit()
