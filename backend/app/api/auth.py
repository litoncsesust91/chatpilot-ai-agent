from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.api.dependencies import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    CurrentWorkspace,
    get_current_context,
    require_csrf,
)
from app.db import get_db
from app.schemas.auth import LoginRequest, SignupRequest
from app.services.auth import login, login_mobile, signup, signup_mobile
from app.services.sessions import get_session_user
from app.services.usage import usage_summary

router = APIRouter(prefix="/api/auth", tags=["auth"])
mobile_router = APIRouter(prefix="/api/mobile/auth", tags=["mobile-auth"])


@router.post("/signup", status_code=201)
def signup_route(
    payload: SignupRequest, response: Response, db: Session = Depends(get_db)
) -> dict[str, str]:
    return signup(
        db, str(payload.email), payload.password, payload.name, payload.workspace_name, response
    )


@router.post("/login")
def login_route(
    payload: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)
) -> dict[str, str]:
    return login(db, str(payload.email), payload.password, response, request)


@router.post("/logout", dependencies=[Depends(require_csrf)])
def logout_route(
    request: Request, response: Response, db: Session = Depends(get_db)
) -> dict[str, str]:
    result = get_session_user(db, request.cookies.get(SESSION_COOKIE))
    if result is not None:
        session, _ = result
        session.revoked_at = datetime.now(UTC)
        db.commit()
    from app.config import settings

    response.delete_cookie(
        SESSION_COOKIE, path="/", secure=settings.cookie_secure, httponly=True, samesite="lax"
    )
    response.delete_cookie(CSRF_COOKIE, path="/", secure=settings.cookie_secure, samesite="lax")
    return {"status": "logged_out"}


@router.get("/me")
def me(
    context: CurrentWorkspace = Depends(get_current_context), db: Session = Depends(get_db)
) -> dict[str, object]:
    return {
        "user": {"id": context.user.id, "email": context.user.email, "name": context.user.name},
        "workspace": {
            "id": context.workspace.id,
            "name": context.workspace.name,
            "role": context.membership.role,
            "tone_preset": context.workspace.tone_preset
            if context.plan == "pro"
            else "professional",
        },
        "plan": context.plan,
        "usage": usage_summary(db, context.workspace.id, context.plan),
    }


@mobile_router.post("/signup", status_code=201)
def mobile_signup_route(
    payload: SignupRequest, db: Session = Depends(get_db)
) -> dict[str, object]:
    return signup_mobile(
        db, str(payload.email), payload.password, payload.name, payload.workspace_name
    )


@mobile_router.post("/login")
def mobile_login_route(
    payload: LoginRequest, request: Request, db: Session = Depends(get_db)
) -> dict[str, object]:
    return login_mobile(db, str(payload.email), payload.password, request)


@mobile_router.post("/logout")
def mobile_logout_route(request: Request, db: Session = Depends(get_db)) -> dict[str, str]:
    authorization = request.headers.get("Authorization", "")
    scheme, separator, token = authorization.partition(" ")
    if scheme.casefold() != "bearer" or not separator or not token:
        return {"status": "logged_out"}
    result = get_session_user(db, token)
    if result is not None:
        session, _ = result
        session.revoked_at = datetime.now(UTC)
        db.commit()
    return {"status": "logged_out"}
