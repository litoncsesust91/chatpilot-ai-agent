from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.api.dependencies import request_session_token
from app.config import settings
from app.db import get_db
from app.models.user import User
from app.services.sessions import get_session_user


def platform_admin_emails() -> set[str]:
    return {
        address.strip().casefold()
        for address in settings.platform_admin_emails.split(",")
        if address.strip()
    }


def is_platform_admin(email: str) -> bool:
    return email.strip().casefold() in platform_admin_emails()


def require_platform_admin(
    request: Request, db: Session = Depends(get_db)
) -> User:
    result = get_session_user(db, request_session_token(request))
    if result is None:
        raise HTTPException(
            status_code=401,
            detail={"code": "unauthenticated", "message": "Sign in to continue."},
        )
    _session, user = result
    if not is_platform_admin(user.email):
        raise HTTPException(
            status_code=403,
            detail={"code": "platform_admin_required", "message": "Access is not available."},
        )
    return user
