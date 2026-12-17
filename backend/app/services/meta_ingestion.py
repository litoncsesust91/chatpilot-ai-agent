import json
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.channel_account import ChannelAccount
from app.models.channel_delivery_failure import ChannelDeliveryFailure
from app.models.channel_webhook_event import ChannelWebhookEvent
from app.models.conversation import Conversation, Message
from app.services.auto_acknowledgments import schedule_auto_acknowledgment
from app.services.order_verification import intercept_verification_reply

MAX_MESSAGE_CHARS = 20_000
DELIVERY_FAILURE_TTL = timedelta(minutes=10)
ATTACHMENT_LABELS = {
    "audio": "audio",
    "document": "document",
    "file": "file",
    "image": "image",
    "ig_post": "Instagram post",
    "location": "location",
    "share": "shared post",
    "sticker": "sticker",
    "video": "video",
}


def process_meta_event(db: Session, payload: bytes) -> tuple[int, int]:
    """Import supported inbound messages and delivery updates."""
    try:
        body = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return 0, 0
    if not isinstance(body, dict):
        return 0, 0
    provider = _provider(body.get("object"))
    if provider is None:
        return 0, 0
    received = 0
    imported = 0
    if provider == "whatsapp":
        db.execute(
            delete(ChannelDeliveryFailure).where(
                ChannelDeliveryFailure.received_at < datetime.now(UTC) - DELIVERY_FAILURE_TTL
            )
        )
    for entry in _items(body.get("entry")):
        if provider == "whatsapp":
            events = _whatsapp_events(entry)
        else:
            events = _social_message_events(entry, provider)
        for event in events:
            received += 1
            if _import_message(db, provider, event):
                imported += 1
        if provider == "whatsapp":
            for failure in _whatsapp_failures(entry):
                received += 1
                if _record_whatsapp_failure(db, failure):
                    imported += 1
    db.commit()
    return received, imported


def _provider(value: object) -> str | None:
    if value == "page":
        return "facebook"
    if value == "instagram":
        return "instagram"
    if value == "whatsapp_business_account":
        return "whatsapp"
    return None


def _items(value: object) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _social_message_events(entry: dict[str, Any], provider: str) -> list[dict[str, Any]]:
    account_id = entry.get("id")
    if not isinstance(account_id, str):
        return []
    events: list[dict[str, Any]] = []
    for item in _items(entry.get("messaging")):
        message = item.get("message")
        message_referral = message.get("referral") if isinstance(message, dict) else None
        postback = item.get("postback")
        sender = item.get("sender")
        if not isinstance(sender, dict):
            continue
        customer_id = sender.get("id")
        if not isinstance(customer_id, str):
            continue
        if isinstance(message, dict) and not message.get("is_echo"):
            message_id = message.get("mid")
            if not isinstance(message_id, str):
                continue
            text = message.get("text")
            attachments = _items(message.get("attachments"))
            text = _with_attachment_notice(text if isinstance(text, str) else "", attachments)
            if not text:
                continue
        elif isinstance(postback, dict):
            message_id = postback.get("mid")
            selection = postback.get("title") or postback.get("payload")
            if not isinstance(message_id, str) or not isinstance(selection, str) or not selection:
                continue
            text = f"Customer selected: {selection[:1000]}"
        else:
            continue
        events.append(
            {
                "account_id": account_id,
                "customer_id": customer_id,
                "message_id": message_id,
                "customer_name": _customer_display_name(sender, customer_id, provider),
                "text": text,
                "timestamp": _timestamp(item.get("timestamp"), milliseconds=True),
                "click_to_message_ad": str(
                    _is_click_to_message_ad(message_referral or item.get("referral"))
                ),
            }
        )
    return events


def _customer_display_name(sender: dict[str, Any], customer_id: str, provider: str) -> str:
    fields = ("username", "name") if provider == "instagram" else ("name", "username")
    for field in fields:
        value = sender.get(field)
        if isinstance(value, str) and value.strip():
            return value.strip()[:160]
    return customer_id


def _is_click_to_message_ad(referral: object) -> bool:
    if not isinstance(referral, dict):
        return False
    ad_id = referral.get("ad_id")
    return referral.get("source") == "ADS" and isinstance(ad_id, str) and bool(ad_id.strip())


def _with_attachment_notice(text: str, attachments: list[dict[str, Any]]) -> str:
    message_text = text.strip()
    if not attachments:
        return message_text
    kinds = ", ".join(_attachment_labels(attachments))
    count = len(attachments)
    noun = "attachment" if count == 1 else "attachments"
    notice = f"Customer also sent {count} {noun} ({kinds}). ChatPilot cannot display media yet."
    return f"{message_text}\n\n{notice}" if message_text else notice


def _whatsapp_attachment_notice(message: dict[str, Any], message_type: object) -> str:
    kind = message_type if isinstance(message_type, str) else "file"
    label = ATTACHMENT_LABELS.get(kind, "file")
    notice = f"Customer sent a {label} message. ChatPilot cannot display media yet."
    attachment = message.get(kind) if kind in {"image", "video", "document"} else None
    if not isinstance(attachment, dict):
        return notice
    details: list[str] = []
    caption = attachment.get("caption")
    filename = attachment.get("filename")
    if isinstance(caption, str) and caption.strip():
        details.append(f"Caption: {caption.strip()[:1000]}")
    if isinstance(filename, str) and filename.strip():
        details.append(f"File name: {filename.strip()[:200]}")
    return f"{notice} {' '.join(details)}" if details else notice


def _attachment_labels(attachments: list[dict[str, Any]]) -> list[str]:
    labels: list[str] = []
    for attachment in attachments:
        kind = attachment.get("type")
        label = ATTACHMENT_LABELS.get(kind) if isinstance(kind, str) else None
        safe_label = label or "file"
        if safe_label not in labels:
            labels.append(safe_label)
        if len(labels) == 3:
            break
    return labels


def _whatsapp_interactive_text(message: dict[str, Any]) -> str:
    interactive = message.get("interactive")
    if isinstance(interactive, dict):
        for reply_type in ("button_reply", "list_reply"):
            reply = interactive.get(reply_type)
            if isinstance(reply, dict):
                title = reply.get("title")
                if isinstance(title, str) and title.strip():
                    return f"Customer selected: {title.strip()[:1000]}"
    return "Customer sent an interactive reply. ChatPilot cannot display its details yet."


def _whatsapp_events(entry: dict[str, Any]) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for change in _items(entry.get("changes")):
        value = change.get("value")
        if not isinstance(value, dict):
            continue
        metadata = value.get("metadata")
        if not isinstance(metadata, dict) or not isinstance(metadata.get("phone_number_id"), str):
            continue
        account_id = metadata["phone_number_id"]
        contacts = _items(value.get("contacts"))
        names = {
            contact.get("wa_id"): contact.get("profile", {}).get("name")
            for contact in contacts
            if isinstance(contact.get("profile"), dict)
        }
        for message in _items(value.get("messages")):
            customer_id = message.get("from")
            message_id = message.get("id")
            if not isinstance(customer_id, str) or not isinstance(message_id, str):
                continue
            message_type = message.get("type")
            if message_type == "text":
                text_obj = message.get("text")
                text = text_obj.get("body") if isinstance(text_obj, dict) else None
            elif message_type == "interactive":
                text = _whatsapp_interactive_text(message)
            else:
                text = _whatsapp_attachment_notice(message, message_type)
            if not isinstance(text, str) or not text.strip():
                continue
            customer_name = names.get(customer_id)
            events.append(
                {
                    "account_id": account_id,
                    "customer_id": customer_id,
                    "message_id": message_id,
                    "customer_name": customer_name
                    if isinstance(customer_name, str)
                    else customer_id,
                    "text": text,
                    "timestamp": _timestamp(message.get("timestamp"), milliseconds=False),
                }
            )
    return events


def _whatsapp_failures(entry: dict[str, Any]) -> list[dict[str, str]]:
    events: list[dict[str, str]] = []
    for change in _items(entry.get("changes")):
        value = change.get("value")
        if not isinstance(value, dict):
            continue
        metadata = value.get("metadata")
        if not isinstance(metadata, dict):
            continue
        account_id = metadata.get("phone_number_id")
        if not isinstance(account_id, str):
            continue
        for status in _items(value.get("statuses")):
            external_message_id = status.get("id")
            if status.get("status") != "failed" or not isinstance(external_message_id, str):
                continue
            events.append(
                {
                    "account_id": account_id,
                    "external_message_id": external_message_id[:998],
                    "error_code": "whatsapp_delivery_failed",
                }
            )
    return events


def _record_whatsapp_failure(db: Session, event: dict[str, str]) -> bool:
    accounts = db.scalars(
        select(ChannelAccount)
        .where(
            ChannelAccount.provider == "whatsapp",
            ChannelAccount.external_account_id == event["account_id"],
        )
        .order_by(ChannelAccount.id)
        .with_for_update()
    ).all()
    if not accounts:
        return False
    account_ids = [account.id for account in accounts]
    messages = db.scalars(
        select(Message)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(
            Conversation.channel_account_id.in_(account_ids),
            Message.external_message_id == event["external_message_id"],
            Message.role.in_(("agent", "human")),
        )
        .with_for_update()
    ).all()
    if len(messages) == 1:
        message = messages[0]
        if message.status in {"sent", "queued"}:
            message.status = "failed"
            message.delivery_error_code = event["error_code"]
            return True
        return False
    if messages:
        return False
    active_accounts = [account for account in accounts if account.status != "disconnected"]
    if len(active_accounts) != 1:
        return False
    account = active_accounts[0]

    failure = db.scalar(
        select(ChannelDeliveryFailure).where(
            ChannelDeliveryFailure.channel_account_id == account.id,
            ChannelDeliveryFailure.external_message_id == event["external_message_id"],
        )
    )
    if failure is not None:
        return False
    try:
        with db.begin_nested():
            db.add(
                ChannelDeliveryFailure(
                    channel_account_id=account.id,
                    external_message_id=event["external_message_id"][:998],
                    error_code=event["error_code"],
                )
            )
            db.flush()
        return True
    except IntegrityError:
        return False


def apply_pending_whatsapp_failure(
    db: Session, account_id: str, external_message_id: str, message: Message
) -> None:
    failure = db.scalar(
        select(ChannelDeliveryFailure)
        .where(
            ChannelDeliveryFailure.channel_account_id == account_id,
            ChannelDeliveryFailure.external_message_id == external_message_id,
        )
        .with_for_update()
    )
    if failure is None:
        return
    if message.status in {"sent", "queued"}:
        message.status = "failed"
        message.delivery_error_code = failure.error_code
    db.delete(failure)


def _import_message(db: Session, provider: str, event: dict[str, str]) -> bool:
    account = db.scalar(
        select(ChannelAccount).where(
            ChannelAccount.provider == provider,
            ChannelAccount.external_account_id == event["account_id"],
            ChannelAccount.status == "connected",
        )
    )
    if account is None:
        return False
    if db.scalar(
        select(ChannelWebhookEvent.id).where(
            ChannelWebhookEvent.channel_account_id == account.id,
            ChannelWebhookEvent.external_message_id == event["message_id"],
        )
    ):
        return False
    try:
        with db.begin_nested():
            db.add(
                ChannelWebhookEvent(
                    channel_account_id=account.id,
                    external_message_id=event["message_id"][:998],
                )
            )
            db.flush()
            conversation = db.scalar(
                select(Conversation)
                .where(
                    Conversation.workspace_id == account.workspace_id,
                    Conversation.channel_account_id == account.id,
                    Conversation.customer_external_id == event["customer_id"],
                    Conversation.status == "open",
                )
                .order_by(Conversation.updated_at.desc())
                .limit(1)
                .with_for_update()
            )
            now = datetime.now(UTC)
            message_at = _parse_timestamp(event.get("timestamp")) or now
            click_to_message_ad = event.get("click_to_message_ad") == "True"
            if conversation is None:
                conversation = Conversation(
                    workspace_id=account.workspace_id,
                    channel=provider,
                    channel_account_id=account.id,
                    customer_external_id=event["customer_id"][:200],
                    customer_name=event["customer_name"][:160],
                    subject="Customer message",
                    status="open",
                    last_customer_message_at=message_at,
                    meta_click_to_message_started_at=(message_at if click_to_message_ad else None),
                    unread_count=1,
                )
                db.add(conversation)
                db.flush()
            else:
                incoming_name = event["customer_name"][:160]
                # Providers may omit profile data on later events. Keep a name we
                # already know instead of replacing it with the external ID.
                if incoming_name != event["customer_id"] or not conversation.customer_name:
                    conversation.customer_name = incoming_name
                conversation.unread_count += 1
                conversation.updated_at = now
                latest_customer_message = conversation.last_customer_message_at
                if latest_customer_message is None or _as_utc(latest_customer_message) < message_at:
                    conversation.last_customer_message_at = message_at
                if click_to_message_ad:
                    ad_window_started = conversation.meta_click_to_message_started_at
                    if ad_window_started is None or _as_utc(ad_window_started) < message_at:
                        conversation.meta_click_to_message_started_at = message_at
            safe_text = event["text"][:MAX_MESSAGE_CHARS]
            if intercept_verification_reply(
                db,
                workspace_id=account.workspace_id,
                conversation=conversation,
                sender_external_id=event["customer_id"],
                text=safe_text,
            ):
                safe_text = "Customer submitted an order verification code."
            customer_message = Message(
                conversation_id=conversation.id,
                workspace_id=account.workspace_id,
                role="customer",
                content=safe_text,
                status="sent",
                external_message_id=event["message_id"][:998],
            )
            db.add(customer_message)
            db.flush()
            schedule_auto_acknowledgment(db, conversation, customer_message)
            account.last_received_at = now
        return True
    except IntegrityError:
        return False


def _timestamp(value: object, *, milliseconds: bool) -> str:
    try:
        numeric = float(value) if isinstance(value, (int, float, str)) else 0
        if numeric <= 0:
            return ""
        seconds = numeric / 1000 if milliseconds else numeric
        return datetime.fromtimestamp(seconds, UTC).isoformat()
    except (OverflowError, OSError, ValueError):
        return ""


def _parse_timestamp(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
