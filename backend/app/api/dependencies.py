from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models.membership import Membership
from app.models.subscription import Subscription
from app.models.user import User
from app.models.workspace import Workspace
from app.services.sessions import get_session_user

SESSION_COOKIE = "chatpilot_session"
CSRF_COOKIE = "chatpilot_csrf"


@dataclass(frozen=True)
class CurrentWorkspace:
    user: User
    workspace: Workspace
    membership: Membership
    plan: str


def require_csrf(request: Request) -> None:
    authorization = request.headers.get("Authorization", "")
    scheme = authorization.partition(" ")[0]
    if scheme.casefold() == "bearer" and not request.cookies.get(SESSION_COOKIE):
        return
    cookie_token = request.cookies.get(CSRF_COOKIE)
    header_token = request.headers.get("X-CSRF-Token")
    if not cookie_token or not header_token or not secrets_compare(cookie_token, header_token):
        raise HTTPException(
            status_code=403,
            detail={"code": "csrf_failed", "message": "Request verification failed."},
        )


def secrets_compare(left: str, right: str) -> bool:
    import hmac

    return hmac.compare_digest(left, right)


def request_session_token(request: Request) -> str | None:
    authorization = request.headers.get("Authorization")
    if authorization is None:
        return request.cookies.get(SESSION_COOKIE)
    scheme, separator, token = authorization.partition(" ")
    if scheme.casefold() != "bearer" or not separator or not token:
        return None
    return token


def get_current_context(request: Request, db: Session = Depends(get_db)) -> CurrentWorkspace:
    token = request_session_token(request)
    result = get_session_user(db, token)
    if result is None:
        raise HTTPException(
            status_code=401, detail={"code": "unauthenticated", "message": "Sign in to continue."}
        )
    _, user = result
    membership_row = db.execute(
        select(Membership, Workspace, Subscription)
        .join(Workspace, Workspace.id == Membership.workspace_id)
        .outerjoin(Subscription, Subscription.workspace_id == Workspace.id)
        .where(Membership.user_id == user.id)
        .order_by((Membership.role == "owner").desc())
    ).first()
    if membership_row is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "workspace_not_found", "message": "Workspace not found."},
        )
    membership, workspace, subscription = membership_row
    current_time = datetime.now(UTC)
    period_end = subscription.current_period_end if subscription else None
    if period_end and period_end.tzinfo is None:
        period_end = period_end.replace(tzinfo=UTC)
    current_subscription = bool(
        subscription
        and (
            subscription.status in {"active", "trialing"}
            or (subscription.status == "canceled" and period_end and period_end > current_time)
        )
    )
    plan = subscription.plan if subscription and current_subscription else "free"
    return CurrentWorkspace(user=user, workspace=workspace, membership=membership, plan=plan)


def require_owner(context: CurrentWorkspace = Depends(get_current_context)) -> CurrentWorkspace:
    if context.membership.role != "owner":
        raise HTTPException(
            status_code=403,
            detail={"code": "owner_required", "message": "Workspace owner access is required."},
        )
    return context
