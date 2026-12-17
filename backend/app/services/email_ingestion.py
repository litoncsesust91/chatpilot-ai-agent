import base64
import binascii
import hashlib
import hmac
import re
import time
from datetime import UTC, datetime
from email.utils import parseaddr
from html.parser import HTMLParser
from typing import Any

from email_validator import EmailNotValidError, validate_email
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.models.conversation import Conversation, Message
from app.models.email_channel import EmailChannel
from app.models.webhook_event import WebhookEvent
from app.schemas.resend import ResendWebhookEvent
from app.services.auto_acknowledgments import schedule_auto_acknowledgment
from app.services.order_verification import intercept_verification_reply
from app.services.resend_email import EmailProviderError, ResendEmailProvider

MAX_WEBHOOK_BYTES = 1_000_000
MAX_WEBHOOK_AGE_SECONDS = 300
MAX_MESSAGE_CHARS = 20_000


def verify_resend_signature(
    payload: bytes,
    event_id: str | None,
    timestamp: str | None,
    signatures: str | None,
    now: int | None = None,
) -> bool:
    secret = settings.resend_webhook_secret
    if not secret or not event_id or len(event_id) > 100 or not timestamp or not signatures:
        return False
    try:
        sent_at = int(timestamp)
        current_time = int(time.time()) if now is None else now
        if abs(current_time - sent_at) > MAX_WEBHOOK_AGE_SECONDS:
            return False
        encoded_secret = secret.get_secret_value().removeprefix("whsec_")
        secret_bytes = base64.b64decode(encoded_secret, validate=True)
    except (ValueError, binascii.Error):
        return False
    signed_content = event_id.encode() + b"." + timestamp.encode() + b"." + payload
    expected = base64.b64encode(hmac.new(secret_bytes, signed_content, hashlib.sha256).digest())
    for versioned_signature in signatures.split():
        version, separator, signature = versioned_signature.partition(",")
        if version == "v1" and separator and hmac.compare_digest(expected, signature.encode()):
            return True
    return False


def process_resend_event(
    db: Session,
    payload: bytes,
    event_id: str,
    provider: ResendEmailProvider | None = None,
) -> tuple[bool, bool]:
    """Return (duplicate, imported); only commit the event with its imported message."""
    try:
        event = ResendWebhookEvent.model_validate_json(payload)
    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_webhook", "message": "The email event is invalid."},
        ) from error
    if event.type != "email.received":
        return False, False

    event_key = f"resend:{event_id}"
    if db.get(WebhookEvent, event_key):
        db.rollback()
        return True, False
    db.rollback()

    try:
        email = (provider or ResendEmailProvider()).get_received_email(event.data.email_id)
    except EmailProviderError as error:
        if error.code == "email_too_large":
            db.add(
                WebhookEvent(
                    stripe_event_id=event_key,
                    type="email.received.too_large",
                )
            )
            return _commit_event(db, imported=False, event_key=event_key)
        raise HTTPException(
            status_code=503,
            detail={"code": error.code, "message": "The inbound email could not be fetched."},
            headers={"Retry-After": "2"} if error.retryable else None,
        ) from error

    recipients = _email_recipients(email)
    channel = db.scalar(
        select(EmailChannel).where(
            EmailChannel.status == "connected",
            EmailChannel.inbound_address.in_(recipients or [""]),
        )
    )
    processed = WebhookEvent(stripe_event_id=event_key, type="email.received")
    db.add(processed)
    if channel is None:
        return _commit_event(db, imported=False, event_key=event_key)

    sender_name, sender_email = _parse_sender(email.get("from"))
    body = _message_text(email)
    if not sender_email or not body:
        return _commit_event(db, imported=False, event_key=event_key)

    external_id = _external_message_id(email.get("message_id"))
    conversation = _find_open_thread(db, channel.workspace_id, email.get("headers"))
    if conversation is None:
        subject = email.get("subject")
        conversation = Conversation(
            workspace_id=channel.workspace_id,
            customer_name=sender_name or sender_email.split("@", 1)[0],
            customer_email=sender_email,
            subject=(
                subject.strip()[:300]
                if isinstance(subject, str) and subject.strip()
                else "Support request"
            ),
            status="open",
            channel="email",
            unread_count=1,
        )
        db.add(conversation)
        db.flush()
    else:
        conversation.unread_count += 1
    conversation.updated_at = datetime.now(UTC)
    safe_body = body
    if intercept_verification_reply(
        db,
        workspace_id=channel.workspace_id,
        conversation=conversation,
        sender_external_id=sender_email,
        text=body,
    ):
        safe_body = "Customer submitted an order verification code."
    customer_message = Message(
        conversation_id=conversation.id,
        workspace_id=channel.workspace_id,
        role="customer",
        content=safe_body,
        status="sent",
        external_message_id=external_id,
    )
    db.add(customer_message)
    db.flush()
    conversation.last_customer_message_at = datetime.now(UTC)
    schedule_auto_acknowledgment(db, conversation, customer_message)
    channel.last_received_at = datetime.now(UTC)
    return _commit_event(db, imported=True, event_key=event_key)


def _commit_event(db: Session, imported: bool, event_key: str) -> tuple[bool, bool]:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if db.get(WebhookEvent, event_key) is not None:
            return True, False
        raise
    return False, imported


def _email_recipients(email: dict[str, Any]) -> list[str]:
    values = email.get("received_for") or email.get("to") or []
    if not isinstance(values, list):
        return []
    recipients: list[str] = []
    for value in values[:20]:
        if isinstance(value, str):
            try:
                recipients.append(validate_email(value, check_deliverability=False).normalized)
            except EmailNotValidError:
                continue
    return recipients


def _parse_sender(value: object) -> tuple[str, str | None]:
    if not isinstance(value, str):
        return "", None
    name, address = parseaddr(value)
    try:
        normalized = validate_email(address, check_deliverability=False).normalized
    except EmailNotValidError:
        return name[:160], None
    return name[:160], normalized


def _message_text(email: dict[str, Any]) -> str:
    plain_text = email.get("text")
    if isinstance(plain_text, str) and plain_text.strip():
        return plain_text.strip()[:MAX_MESSAGE_CHARS]
    html = email.get("html")
    if isinstance(html, str):
        parser = _PlainTextParser()
        parser.feed(html)
        return parser.text()[:MAX_MESSAGE_CHARS]
    return ""


def _external_message_id(value: object) -> str | None:
    if not isinstance(value, str) or len(value) > 998 or "\r" in value or "\n" in value:
        return None
    value = value.strip()
    return value or None


def _find_open_thread(db: Session, workspace_id: str, headers: object) -> Conversation | None:
    if not isinstance(headers, dict):
        return None
    references: set[str] = set()
    for key, value in headers.items():
        if isinstance(key, str) and key.casefold() in {"in-reply-to", "references"}:
            if isinstance(value, str):
                references.update(re.findall(r"<[^<>\s]{1,996}>", value))
    if not references:
        return None
    return db.scalar(
        select(Conversation)
        .join(Message, Message.conversation_id == Conversation.id)
        .where(
            Conversation.workspace_id == workspace_id,
            Conversation.status == "open",
            Message.workspace_id == workspace_id,
            Message.external_message_id.in_(references),
        )
        .order_by(Conversation.created_at.desc())
        .with_for_update()
        .limit(1)
    )


class _PlainTextParser(HTMLParser):
    _BLOCK_TAGS = {"address", "article", "br", "div", "li", "p", "section", "tr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._ignored_tag: str | None = None

    def handle_starttag(self, tag: str, _attrs: list[tuple[str, str | None]]) -> None:
        if tag.casefold() in {"script", "style"}:
            self._ignored_tag = tag.casefold()
            return
        if self._ignored_tag:
            return
        if tag.casefold() in self._BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if self._ignored_tag == tag.casefold():
            self._ignored_tag = None
        elif not self._ignored_tag and tag.casefold() in self._BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._ignored_tag:
            self._parts.append(data)

    def text(self) -> str:
        return "\n".join(line.strip() for line in "".join(self._parts).splitlines() if line.strip())
