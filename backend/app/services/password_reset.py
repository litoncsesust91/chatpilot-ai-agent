import hashlib
import logging
import secrets
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from fastapi import BackgroundTasks, HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.config import settings
from app.models.password_reset import PasswordResetToken
from app.models.user import User, UserSession
from app.services.passwords import hash_password
from app.services.rate_limit import AttemptLimiter
from app.services.resend_email import (
    EmailProviderError,
    ResendEmailProvider,
    password_reset_email_ready,
)

logger = logging.getLogger(__name__)
reset_request_limiter = AttemptLimiter(limit=5, window_seconds=900)
reset_complete_limiter = AttemptLimiter(limit=10, window_seconds=900)
RESET_MESSAGE = "If an account exists for that email, a password reset link will be sent."
INVALID_TOKEN_MESSAGE = "This reset link is invalid or has expired. Request a new one."


def password_reset_config() -> dict[str, int | bool]:
    enabled = settings.password_reset_enabled and password_reset_email_ready()
    return {
        "enabled": enabled,
        "expires_in_minutes": settings.password_reset_token_ttl_minutes,
    }


def request_password_reset(
    db: Session, email: str, client_ip: str, background_tasks: BackgroundTasks
) -> dict[str, str]:
    if not password_reset_config()["enabled"]:
        raise HTTPException(status_code=404, detail="Password recovery is unavailable.")
    if reset_request_limiter.is_limited(client_ip):
        return {"message": RESET_MESSAGE}
    reset_request_limiter.record_failure(client_ip)

    normalized_email = email.strip().casefold()
    user = db.scalar(select(User).where(User.email == normalized_email, User.is_active.is_(True)))
    if user is None:
        return {"message": RESET_MESSAGE}

    raw_token = secrets.token_urlsafe(32)
    token_hash = _digest(raw_token)
    now = datetime.now(UTC)
    db.execute(delete(PasswordResetToken).where(PasswordResetToken.user_id == user.id))
    db.add(
        PasswordResetToken(
            token_hash=token_hash,
            user_id=user.id,
            expires_at=now + timedelta(minutes=settings.password_reset_token_ttl_minutes),
        )
    )
    db.commit()

    query = urlencode({"token": raw_token})
    reset_url = f"{settings.app_base_url.rstrip('/')}/reset-password?{query}"
    background_tasks.add_task(_send_reset_email, user.email, reset_url, token_hash)
    return {"message": RESET_MESSAGE}


def _send_reset_email(to_address: str, reset_url: str, token_hash: str) -> None:
    try:
        ResendEmailProvider().send_password_reset(
            to_address, reset_url, idempotency_key=f"password-reset-{token_hash}"
        )
    except EmailProviderError as error:
        logger.warning("Password reset email delivery failed: %s", error.code)


def complete_password_reset(
    db: Session, token: str, new_password: str, client_ip: str
) -> dict[str, str]:
    if not settings.password_reset_enabled:
        raise HTTPException(status_code=404, detail="Password recovery is unavailable.")
    if reset_complete_limiter.is_limited(client_ip):
        raise HTTPException(status_code=429, detail=INVALID_TOKEN_MESSAGE)

    token_hash = _digest(token)
    now = datetime.now(UTC)
    reset = db.scalar(select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash))
    expiry = reset.expires_at if reset else now
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=UTC)
    if reset is None or reset.used_at is not None or expiry <= now:
        reset_complete_limiter.record_failure(client_ip)
        raise HTTPException(status_code=400, detail=INVALID_TOKEN_MESSAGE)

    claimed = db.execute(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.token_hash == token_hash,
            PasswordResetToken.used_at.is_(None),
            PasswordResetToken.expires_at > now,
        )
        .values(used_at=now)
    )
    if getattr(claimed, "rowcount", 0) != 1:
        db.rollback()
        reset_complete_limiter.record_failure(client_ip)
        raise HTTPException(status_code=400, detail=INVALID_TOKEN_MESSAGE)

    db.execute(
        update(User)
        .where(User.id == reset.user_id, User.is_active.is_(True))
        .values(password_hash=hash_password(new_password))
    )
    db.execute(
        update(UserSession)
        .where(UserSession.user_id == reset.user_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    db.execute(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.user_id == reset.user_id,
            PasswordResetToken.used_at.is_(None),
        )
        .values(used_at=now)
    )
    db.commit()
    reset_complete_limiter.clear(client_ip)
    return {"message": "Your password has been reset. Sign in with your new password."}


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
