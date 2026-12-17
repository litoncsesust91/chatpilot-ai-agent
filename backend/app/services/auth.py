import re
import secrets
from datetime import UTC, datetime
from uuid import uuid4

from fastapi import HTTPException, Request, Response
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.models.membership import Membership
from app.models.password_reset import PasswordResetToken
from app.models.subscription import Subscription
from app.models.user import User, UserSession
from app.models.workspace import Workspace
from app.services.passwords import hash_password, verify_password
from app.services.rate_limit import login_limiter
from app.services.sessions import SESSION_TTL, create_session

SESSION_COOKIE = "chatpilot_session"
CSRF_COOKIE = "chatpilot_csrf"
DUMMY_PASSWORD_HASH = hash_password("not-a-real-user-password")


def _set_login_cookies(response: Response, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(SESSION_TTL.total_seconds()),
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        "chatpilot_csrf",
        secrets.token_urlsafe(24),
        max_age=int(SESSION_TTL.total_seconds()),
        httponly=False,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def _slugify(value: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", value.casefold()).strip("-")[:60] or "workspace"
    return f"{base}-{uuid4().hex[:8]}"


def signup(
    db: Session, email: str, password: str, name: str, workspace_name: str, response: Response
) -> dict[str, str]:
    user_data, token = _create_account(db, email, password, name, workspace_name)
    _set_login_cookies(response, token)
    return user_data


def signup_mobile(
    db: Session, email: str, password: str, name: str, workspace_name: str
) -> dict[str, object]:
    user_data, token = _create_account(db, email, password, name, workspace_name)
    return _mobile_session_response(user_data, token)


def _create_account(
    db: Session, email: str, password: str, name: str, workspace_name: str
) -> tuple[dict[str, str], str]:
    normalized_email = email.strip().casefold()
    if db.scalar(select(User.id).where(User.email == normalized_email)):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "email_unavailable",
                "message": "An account with this email already exists.",
            },
        )
    user = User(
        id=str(uuid4()),
        email=normalized_email,
        name=name.strip(),
        password_hash=hash_password(password),
    )
    workspace = Workspace(
        id=str(uuid4()), name=workspace_name.strip(), slug=_slugify(workspace_name)
    )
    db.add_all([user, workspace])
    db.flush()
    db.add_all(
        [
            Membership(id=str(uuid4()), user_id=user.id, workspace_id=workspace.id, role="owner"),
            Subscription(id=str(uuid4()), workspace_id=workspace.id, plan="free", status="active"),
        ]
    )
    _, token = create_session(db, user)
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail={"code": "signup_conflict", "message": "This account could not be created."},
        ) from error
    return {"id": user.id, "email": user.email, "name": user.name}, token


def login(
    db: Session, email: str, password: str, response: Response, request: Request
) -> dict[str, str]:
    user_data, token = _authenticate_and_create_session(db, email, password, request)
    _set_login_cookies(response, token)
    return user_data


def login_mobile(db: Session, email: str, password: str, request: Request) -> dict[str, object]:
    user_data, token = _authenticate_and_create_session(db, email, password, request)
    return _mobile_session_response(user_data, token)


def change_password(
    db: Session, user: User, current_session: UserSession, current_password: str, new_password: str
) -> dict[str, str]:
    if not verify_password(user.password_hash, current_password):
        raise HTTPException(
            status_code=400,
            detail={
                "code": "current_password_invalid",
                "message": "Current password is incorrect.",
            },
        )
    user.password_hash = hash_password(new_password)
    now = datetime.now(UTC)
    db.execute(
        update(UserSession)
        .where(
            UserSession.user_id == user.id,
            UserSession.id != current_session.id,
            UserSession.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
    db.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None))
        .values(used_at=now)
    )
    db.commit()
    return {"message": "Password changed successfully."}


def _authenticate_and_create_session(
    db: Session, email: str, password: str, request: Request
) -> tuple[dict[str, str], str]:
    key = request.client.host if request.client else "unknown"
    if login_limiter.is_limited(key):
        raise HTTPException(
            status_code=429,
            detail={
                "code": "rate_limited",
                "message": "Too many sign-in attempts. Try again later.",
            },
            headers={"Retry-After": "900"},
        )
    normalized_email = email.strip().casefold()
    user = db.scalar(select(User).where(User.email == normalized_email))
    valid = verify_password(user.password_hash if user else DUMMY_PASSWORD_HASH, password)
    if not user or not user.is_active or not valid:
        login_limiter.record_failure(key)
        raise HTTPException(
            status_code=401,
            detail={"code": "invalid_credentials", "message": "Invalid email or password."},
        )
    login_limiter.clear(key)
    _, token = create_session(db, user)
    db.commit()
    return {"id": user.id, "email": user.email, "name": user.name}, token


def _mobile_session_response(user_data: dict[str, str], token: str) -> dict[str, object]:
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": int(SESSION_TTL.total_seconds()),
        "user": user_data,
    }
