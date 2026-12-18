from datetime import UTC, datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.api.dependencies import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    CurrentWorkspace,
    get_current_context,
    request_session_token,
    require_csrf,
)
from app.db import get_db
from app.models.shopify import ShopifyConnection, ShopifyStaffLink
from app.schemas.auth import (
    ChangePasswordRequest,
    LoginRequest,
    PasswordResetCompleteRequest,
    PasswordResetRequest,
    SignupRequest,
)
from app.services.auth import change_password, login, login_mobile, signup, signup_mobile
from app.services.password_reset import (
    complete_password_reset,
    password_reset_config,
    request_password_reset,
)
from app.services.platform_access import is_platform_admin
from app.services.sessions import get_session_user
from app.services.shopify_session import ShopifySessionTokenError, verify_shopify_id_token
from app.services.usage import usage_summary
from app.services.workspace_preferences import auto_ack_preferences

router = APIRouter(prefix="/api/auth", tags=["auth"])
mobile_router = APIRouter(prefix="/api/mobile/auth", tags=["mobile-auth"])


@router.post("/change-password", dependencies=[Depends(require_csrf)])
def change_password_route(
    payload: ChangePasswordRequest,
    request: Request,
    context: CurrentWorkspace = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    result = get_session_user(db, request_session_token(request))
    if result is None or result[1].id != context.user.id:
        raise HTTPException(status_code=401, detail="Sign in to continue.")
    session, _user = result
    return change_password(
        db, context.user, session, payload.current_password, payload.new_password
    )


@router.get("/password-reset/config")
def password_reset_config_route() -> dict[str, int | bool]:
    return password_reset_config()


@router.post("/password-reset/request")
def request_password_reset_route(
    payload: PasswordResetRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    client_ip = request.client.host if request.client else "unknown"
    return request_password_reset(db, str(payload.email), client_ip, background_tasks)


@router.post("/password-reset/complete")
def complete_password_reset_route(
    payload: PasswordResetCompleteRequest, request: Request, db: Session = Depends(get_db)
) -> dict[str, str]:
    client_ip = request.client.host if request.client else "unknown"
    return complete_password_reset(db, payload.token, payload.new_password, client_ip)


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

    is_bearer = request.headers.get("Authorization", "").casefold().startswith("bearer ")
    if settings.shopify_public_app and is_bearer:
        try:
            identity = verify_shopify_id_token(request_session_token(request))
        except ShopifySessionTokenError:
            identity = None
        if identity is not None:
            link_id = db.scalar(
                select(ShopifyStaffLink.id)
                .join(ShopifyConnection, ShopifyConnection.id == ShopifyStaffLink.connection_id)
                .where(
                    ShopifyConnection.shop_domain == identity.shop_domain,
                    ShopifyStaffLink.shopify_user_id == identity.shopify_user_id,
                )
            )
            if link_id is not None:
                db.execute(delete(ShopifyStaffLink).where(ShopifyStaffLink.id == link_id))
                db.commit()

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
        "platform_admin": is_platform_admin(context.user.email),
        "workspace": {
            "id": context.workspace.id,
            "name": context.workspace.name,
            "role": context.membership.role,
            "tone_preset": context.workspace.tone_preset
            if context.plan == "pro"
            else "professional",
            "order_verification_method": context.workspace.order_verification_method,
            **auto_ack_preferences(context.workspace, db),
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
