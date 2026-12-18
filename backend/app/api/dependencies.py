from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.models.membership import Membership
from app.models.shopify import ShopifyConnection, ShopifyStaffLink
from app.models.subscription import Subscription
from app.models.user import User
from app.models.workspace import Workspace
from app.services.sessions import get_session_user
from app.services.shopify_session import ShopifySessionTokenError, verify_shopify_id_token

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
    shopify_workspace_id: str | None = None
    if result is None:
        if not settings.shopify_public_app or token is None:
            raise HTTPException(
                status_code=401,
                detail={"code": "unauthenticated", "message": "Sign in to continue."},
            )
        try:
            identity = verify_shopify_id_token(token)
        except ShopifySessionTokenError as error:
            raise HTTPException(
                status_code=401,
                detail={
                    "code": "shopify_session_invalid",
                    "message": "Refresh the Shopify session.",
                },
                headers={"X-Shopify-Retry-Invalid-Session-Request": "1"},
            ) from error
        linked = db.execute(
            select(ShopifyStaffLink, User)
            .join(User, User.id == ShopifyStaffLink.user_id)
            .join(ShopifyConnection, ShopifyConnection.id == ShopifyStaffLink.connection_id)
            .where(
                ShopifyConnection.shop_domain == identity.shop_domain,
                ShopifyConnection.status == "connected",
                ShopifyStaffLink.shopify_user_id == identity.shopify_user_id,
                User.is_active.is_(True),
            )
        ).first()
        if linked is None:
            raise HTTPException(
                status_code=401,
                detail={
                    "code": "shopify_account_not_linked",
                    "message": "Link your ChatPilot account to continue.",
                },
            )
        staff_link, user = linked
        shopify_workspace_id = staff_link.workspace_id
    else:
        _, user = result
    membership_row = db.execute(
        select(Membership, Workspace, Subscription)
        .join(Workspace, Workspace.id == Membership.workspace_id)
        .outerjoin(Subscription, Subscription.workspace_id == Workspace.id)
        .where(
            Membership.user_id == user.id,
            *(
                [Membership.workspace_id == shopify_workspace_id]
                if shopify_workspace_id is not None
                else []
            ),
        )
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
    plan = (
        "free"
        if settings.shopify_public_app
        else subscription.plan if subscription and current_subscription else "free"
    )
    return CurrentWorkspace(user=user, workspace=workspace, membership=membership, plan=plan)


def require_owner(context: CurrentWorkspace = Depends(get_current_context)) -> CurrentWorkspace:
    if context.membership.role != "owner":
        raise HTTPException(
            status_code=403,
            detail={"code": "owner_required", "message": "Workspace owner access is required."},
        )
    return context
