import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.user import User, UserSession

SESSION_TTL = timedelta(days=14)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(db: Session, user: User) -> tuple[UserSession, str]:
    raw_token = secrets.token_urlsafe(32)
    session = UserSession(
        id=str(uuid4()),
        user_id=user.id,
        token_hash=_digest(raw_token),
        expires_at=datetime.now(UTC) + SESSION_TTL,
    )
    db.add(session)
    db.flush()
    return session, raw_token


def get_session_user(db: Session, raw_token: str | None) -> tuple[UserSession, User] | None:
    if not raw_token or len(raw_token) > 128:
        return None
    row = db.execute(
        select(UserSession, User)
        .join(User, User.id == UserSession.user_id)
        .where(
            UserSession.token_hash == _digest(raw_token),
            UserSession.revoked_at.is_(None),
            User.is_active.is_(True),
        )
    ).one_or_none()
    if row is None:
        return None
    session, user = row
    expiry = session.expires_at
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=UTC)
    if expiry <= datetime.now(UTC):
        session.revoked_at = datetime.now(UTC)
        db.commit()
        return None
    return session, user
