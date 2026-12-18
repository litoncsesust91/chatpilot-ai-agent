import hashlib
import hmac
import re
import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import case, delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.models.conversation import Conversation
from app.models.shopify import (
    OrderVerificationChallenge,
    ShopifyConnection,
    ShopifyCustomerConversation,
    ShopifyOrderConversation,
)
from app.models.workspace import Workspace
from app.services.resend_email import EmailProviderError
from app.services.shopify_admin import (
    ShopifyQueryError,
    find_order_candidate,
    read_order_status,
)
from app.services.shopify_oauth import ShopifyOAuthError, shopify_customer_id_digest
from app.services.usage_billing import record_message_usage
from app.services.verification_delivery import (
    CodeDeliveryError,
    CodeDeliveryResult,
    send_verification_code,
    verification_delivery_ready,
)

CODE_REPLY = re.compile(r"^\s*(?:(?:verification\s+)?code\s*[:\-]?\s*)?(\d{6})\s*$", re.I)
SIX_DIGIT_VALUE = re.compile(r"\b\d{6}\b")
CHALLENGE_TTL = timedelta(minutes=10)
SEND_WINDOW = timedelta(hours=1)
MAX_SENDS_PER_SENDER_PER_HOUR = 3
MAX_CODE_ATTEMPTS = 5
GENERIC_VERIFICATION_REPLY = (
    "To protect order information, verification is required first. If an order matches, "
    "a code will be sent to the contact saved on it. Reply with that code here to continue."
)


def lookup_order_for_conversation(
    db: Session,
    *,
    workspace_id: str,
    conversation: Conversation,
    order_reference: str,
    deliver: Callable[[str, str, str, str], CodeDeliveryResult] = send_verification_code,
) -> dict[str, object]:
    """Start verification or return an allowlisted status for a verified sender."""
    now = datetime.now(UTC)
    sender_value = _conversation_sender(conversation)
    if not sender_value:
        return {"status": "unavailable"}
    sender_hash = _sender_hash(
        conversation.channel, conversation.channel_account_id, sender_value
    )
    cleanup_expired_order_verification_challenges(db, workspace_id=workspace_id, now=now)
    db.commit()
    pending = db.scalar(
        select(OrderVerificationChallenge.id).where(
            OrderVerificationChallenge.workspace_id == workspace_id,
            OrderVerificationChallenge.sender_external_id == sender_hash,
            OrderVerificationChallenge.status == "pending",
            OrderVerificationChallenge.expires_at > now,
        )
    )
    if pending:
        return {"status": "verification_required"}
    try:
        candidate = find_order_candidate(db, workspace_id, order_reference)
    except (ShopifyQueryError, ShopifyOAuthError):
        return {"status": "unavailable"}
    if candidate is None:
        return {"status": "verification_required"}

    connection = db.scalar(
        select(ShopifyConnection).where(
            ShopifyConnection.workspace_id == workspace_id,
            ShopifyConnection.status == "connected",
        )
    )
    if connection is None:
        return {"status": "unavailable"}
    _record_shopify_order_conversation(
        db,
        connection_id=connection.id,
        workspace_id=workspace_id,
        conversation_id=conversation.id,
        order_id=candidate.id,
    )
    _record_shopify_customer_conversation(
        db,
        connection_id=connection.id,
        workspace_id=workspace_id,
        conversation_id=conversation.id,
        customer_id=candidate.customer_id,
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return {"status": "unavailable"}

    verified_challenge = db.scalar(
        select(OrderVerificationChallenge).where(
            OrderVerificationChallenge.workspace_id == workspace_id,
            OrderVerificationChallenge.conversation_id == conversation.id,
            OrderVerificationChallenge.sender_external_id == sender_hash,
            OrderVerificationChallenge.order_id == candidate.id,
            OrderVerificationChallenge.status == "verified",
            OrderVerificationChallenge.expires_at > now,
        )
    )
    if verified_challenge:
        _record_shopify_customer_conversation(
            db,
            connection_id=verified_challenge.connection_id,
            workspace_id=workspace_id,
            conversation_id=conversation.id,
            customer_id=candidate.customer_id,
        )
        try:
            facts, retrieved_at = read_order_status(db, workspace_id, candidate.id)
        except (ShopifyQueryError, ShopifyOAuthError):
            return {"status": "unavailable"}
        citation_id = f"shopify-order-{uuid4().hex}"
        return {
            "status": "available",
            "reference_id": citation_id,
            "retrieved_at": retrieved_at.isoformat(),
            "facts": facts,
        }

    method = db.scalar(
        select(Workspace.order_verification_method).where(Workspace.id == workspace_id)
    )
    if method not in {"phone", "email"}:
        return {"status": "unavailable"}
    destination = candidate.phone if method == "phone" else candidate.email
    if not destination or not verification_delivery_ready(method, destination):
        return {"status": "unavailable"}

    recent_sends = db.scalar(
        select(func.count(OrderVerificationChallenge.id)).where(
            OrderVerificationChallenge.workspace_id == workspace_id,
            OrderVerificationChallenge.sender_external_id == sender_hash,
            OrderVerificationChallenge.created_at >= now - SEND_WINDOW,
        )
    )
    if int(recent_sends or 0) >= MAX_SENDS_PER_SENDER_PER_HOUR:
        return {"status": "verification_required"}

    code = f"{secrets.randbelow(1_000_000):06d}"
    challenge_id = str(uuid4())
    code_hash = _code_hash(challenge_id, code)
    challenge = OrderVerificationChallenge(
        id=challenge_id,
        workspace_id=workspace_id,
        connection_id=connection.id,
        conversation_id=conversation.id,
        channel=conversation.channel,
        channel_account_id=conversation.channel_account_id,
        sender_external_id=sender_hash,
        order_id=candidate.id,
        shopify_customer_id_hash=(
            shopify_customer_id_digest(candidate.customer_id) if candidate.customer_id else None
        ),
        method=method,
        code_hash=code_hash,
        status="pending",
        attempt_count=0,
        expires_at=now + CHALLENGE_TTL,
        created_at=now,
    )
    provider = "resend" if method == "email" else (settings.sms_provider or "unconfigured")
    channel = "email" if method == "email" else "sms"
    purpose = "email_otp" if method == "email" else "phone_otp"
    event_key = f"order-verification:{challenge_id}"
    db.add(challenge)
    record_message_usage(
        db,
        workspace_id=workspace_id,
        event_key=event_key,
        channel=channel,
        purpose=purpose,
        provider=provider,
        outcome="unknown",
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return {"status": "verification_required"}

    try:
        delivery = deliver(method, destination, code, event_key)
    except (CodeDeliveryError, EmailProviderError) as error:
        outcome = error.outcome if isinstance(error, CodeDeliveryError) else (
            "unknown" if error.retryable else "failed"
        )
        if outcome == "failed":
            current = db.get(OrderVerificationChallenge, challenge_id)
            if current:
                current.status = "failed"
        record_message_usage(
            db,
            workspace_id=workspace_id,
            event_key=event_key,
            channel=channel,
            purpose=purpose,
            provider=provider,
            outcome=outcome,
        )
        db.commit()
        return {"status": "unavailable"}
    except Exception:
        # Do not retry an unclassified provider call; it might already have sent the code.
        record_message_usage(
            db,
            workspace_id=workspace_id,
            event_key=event_key,
            channel=channel,
            purpose=purpose,
            provider=provider,
            outcome="unknown",
        )
        db.commit()
        return {"status": "unavailable"}

    record_message_usage(
        db,
        workspace_id=workspace_id,
        event_key=event_key,
        channel=channel,
        purpose=purpose,
        provider=delivery.provider,
        outcome="accepted",
        provider_message_id=delivery.provider_message_id,
    )
    db.commit()
    return {"status": "verification_required"}


def intercept_verification_reply(
    db: Session,
    *,
    workspace_id: str,
    conversation: Conversation,
    sender_external_id: str,
    text: str,
) -> bool:
    """Validate a code before storage; callers replace any code text with a placeholder."""
    match = CODE_REPLY.fullmatch(text)
    if SIX_DIGIT_VALUE.search(text) is None:
        return False
    sender_hash = _sender_hash(
        conversation.channel, conversation.channel_account_id, sender_external_id
    )
    now = datetime.now(UTC)
    cleanup_expired_order_verification_challenges(
        db,
        workspace_id=workspace_id,
        sender_hash=sender_hash,
        now=now,
        commit=False,
    )
    challenge = db.scalar(
        select(OrderVerificationChallenge)
        .where(
            OrderVerificationChallenge.workspace_id == workspace_id,
            OrderVerificationChallenge.conversation_id == conversation.id,
            OrderVerificationChallenge.channel == conversation.channel,
            OrderVerificationChallenge.channel_account_id == conversation.channel_account_id,
            OrderVerificationChallenge.sender_external_id == sender_hash,
            OrderVerificationChallenge.status.in_({"pending", "verified", "failed", "expired"}),
            OrderVerificationChallenge.created_at >= now - SEND_WINDOW,
        )
        .order_by(OrderVerificationChallenge.created_at.desc())
        .limit(1)
        .with_for_update()
    )
    if challenge is None:
        return False
    if match is None or challenge.status != "pending":
        return True
    expires_at = _as_utc(challenge.expires_at)
    if expires_at <= now:
        challenge.status = "expired"
        challenge.order_id = ""
        return True
    challenge.attempt_count += 1
    submitted_hash = _code_hash(challenge.id, match.group(1))
    if hmac.compare_digest(submitted_hash, challenge.code_hash):
        challenge.status = "verified"
        challenge.used_at = now
        _record_shopify_customer_conversation(
            db,
            connection_id=challenge.connection_id,
            workspace_id=workspace_id,
            conversation_id=conversation.id,
            customer_id_hash=challenge.shopify_customer_id_hash,
        )
    elif challenge.attempt_count >= MAX_CODE_ATTEMPTS:
        challenge.status = "failed"
    return True


def cleanup_expired_order_verification_challenges(
    db: Session,
    *,
    workspace_id: str | None = None,
    sender_hash: str | None = None,
    now: datetime | None = None,
    commit: bool = True,
) -> None:
    """Drop Shopify order IDs at challenge expiry and delete old sender-hash tombstones."""
    current = now or datetime.now(UTC)
    scope = []
    if workspace_id is not None:
        scope.append(OrderVerificationChallenge.workspace_id == workspace_id)
    if sender_hash is not None:
        scope.append(OrderVerificationChallenge.sender_external_id == sender_hash)
    db.execute(
        update(OrderVerificationChallenge)
        .where(
            *scope,
            OrderVerificationChallenge.expires_at <= current,
            OrderVerificationChallenge.order_id != "",
        )
        .values(
            status=case(
                (OrderVerificationChallenge.status == "pending", "expired"),
                else_=OrderVerificationChallenge.status,
            ),
            order_id="",
        )
        .execution_options(synchronize_session=False)
    )
    db.execute(
        delete(OrderVerificationChallenge).where(
            *scope,
            OrderVerificationChallenge.created_at < current - SEND_WINDOW,
        ).execution_options(synchronize_session=False)
    )
    if commit:
        db.commit()


def _record_shopify_customer_conversation(
    db: Session,
    *,
    connection_id: str,
    workspace_id: str,
    conversation_id: str,
    customer_id: str | None = None,
    customer_id_hash: str | None = None,
) -> None:
    if customer_id_hash is None and customer_id:
        customer_id_hash = shopify_customer_id_digest(customer_id)
    if not customer_id_hash:
        return
    exists = db.scalar(
        select(ShopifyCustomerConversation.id).where(
            ShopifyCustomerConversation.connection_id == connection_id,
            ShopifyCustomerConversation.shopify_customer_id_hash == customer_id_hash,
            ShopifyCustomerConversation.conversation_id == conversation_id,
        )
    )
    if exists is None:
        db.add(
            ShopifyCustomerConversation(
                connection_id=connection_id,
                workspace_id=workspace_id,
                conversation_id=conversation_id,
                shopify_customer_id_hash=customer_id_hash,
            )
        )


def _record_shopify_order_conversation(
    db: Session,
    *,
    connection_id: str,
    workspace_id: str,
    conversation_id: str,
    order_id: str,
) -> None:
    exists = db.scalar(
        select(ShopifyOrderConversation.id).where(
            ShopifyOrderConversation.connection_id == connection_id,
            ShopifyOrderConversation.order_id == order_id,
            ShopifyOrderConversation.conversation_id == conversation_id,
        )
    )
    if exists is None:
        db.add(
            ShopifyOrderConversation(
                connection_id=connection_id,
                workspace_id=workspace_id,
                conversation_id=conversation_id,
                order_id=order_id,
            )
        )


def _conversation_sender(conversation: Conversation) -> str | None:
    if conversation.channel == "email":
        return conversation.customer_email
    return conversation.customer_external_id


def _sender_hash(channel: str, account_id: str | None, sender: str) -> str:
    canonical = "\x1f".join(
        (channel.casefold(), account_id or "", sender.strip().casefold())
    )
    return hmac.new(
        settings.secret_key.get_secret_value().encode("utf-8"),
        canonical.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _code_hash(challenge_id: str, code: str) -> str:
    return hmac.new(
        settings.secret_key.get_secret_value().encode("utf-8"),
        f"order-otp:{challenge_id}:{code}".encode(),
        hashlib.sha256,
    ).hexdigest()


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
