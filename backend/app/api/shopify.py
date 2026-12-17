from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentWorkspace, get_current_context, require_owner
from app.config import settings
from app.db import get_db
from app.models.membership import Membership
from app.models.shopify import (
    OrderVerificationChallenge,
    ShopifyConnection,
    ShopifyOAuthState,
)
from app.services.shopify_oauth import (
    SHOPIFY_REQUIRED_SCOPE,
    SHOPIFY_STATE_COOKIE,
    SHOPIFY_STATE_TTL_SECONDS,
    ShopifyOAuthError,
    authorization_url,
    encrypt_shopify_token,
    exchange_authorization_code,
    new_state,
    normalize_shop_domain,
    shopify_ready,
    state_digest,
    verify_shopify_request,
    verify_shopify_webhook_signature,
)

router = APIRouter(prefix="/api/shopify", tags=["Shopify integration"])
MAX_CONNECTION_STARTS_PER_HOUR = 5
MAX_SHOPIFY_WEBHOOK_BYTES = 65_536


class ConnectStartRequest(BaseModel):
    client: Literal["web", "mobile"] = "web"


@router.get("/status")
def connection_status(
    context: CurrentWorkspace = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    connection = db.scalar(
        select(ShopifyConnection).where(
            ShopifyConnection.workspace_id == context.workspace.id,
            ShopifyConnection.status != "disconnected",
        )
    )
    return {
        "configured": shopify_ready(),
        "connected": bool(connection and connection.status == "connected"),
        "shop": (
            {
                "name": connection.shop_name,
                "domain": connection.shop_domain,
                "status": connection.status,
                "connected_at": connection.connected_at.isoformat(),
            }
            if connection
            else None
        ),
        "required_scope": SHOPIFY_REQUIRED_SCOPE,
    }


@router.post("/webhooks/app/uninstalled")
async def shopify_app_uninstalled(
    request: Request, db: Session = Depends(get_db)
) -> dict[str, bool]:
    if not settings.shopify_client_secret:
        raise HTTPException(
            status_code=503,
            detail={"code": "shopify_webhook_not_configured", "message": "Webhook is unavailable."},
        )
    body = await _read_shopify_webhook_body(request)
    if not verify_shopify_webhook_signature(
        body, request.headers.get("X-Shopify-Hmac-Sha256")
    ):
        raise HTTPException(
            status_code=401,
            detail={
                "code": "shopify_webhook_signature_invalid",
                "message": "Webhook signature is invalid.",
            },
        )
    if request.headers.get("X-Shopify-Topic", "").casefold() != "app/uninstalled":
        raise HTTPException(
            status_code=400,
            detail={
                "code": "shopify_webhook_topic_invalid",
                "message": "Webhook topic is invalid.",
            },
        )
    try:
        shop_domain = normalize_shop_domain(
            request.headers.get("X-Shopify-Shop-Domain", "")
        )
    except ShopifyOAuthError as error:
        raise HTTPException(
            status_code=400,
            detail={"code": "shopify_webhook_shop_invalid", "message": "Webhook shop is invalid."},
        ) from error

    connection = db.scalar(
        select(ShopifyConnection).where(ShopifyConnection.shop_domain == shop_domain)
    )
    if connection:
        connection.status = "disconnected"
        connection.token_encrypted = None
        connection.refresh_token_encrypted = None
        connection.token_expires_at = None
        connection.refresh_token_expires_at = None
        connection.token_refresh_started_at = None
        connection.updated_at = datetime.now(UTC)
        db.execute(
            delete(OrderVerificationChallenge).where(
                OrderVerificationChallenge.connection_id == connection.id
            )
        )
        db.execute(
            delete(ShopifyOAuthState).where(
                ShopifyOAuthState.shop_domain == shop_domain,
                ShopifyOAuthState.consumed_at.is_(None),
            )
        )
        db.commit()
    return {"received": True}


@router.post("/connect/start")
def start_connection(
    payload: ConnectStartRequest,
    response: Response,
    context: CurrentWorkspace = Depends(require_owner),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    if not shopify_ready() or not settings.shopify_app_install_url:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "shopify_not_configured",
                "message": "Shopify connection is not configured yet.",
            },
        )
    now = datetime.now(UTC)
    db.execute(
        delete(ShopifyOAuthState).where(
            ShopifyOAuthState.created_at <= now - timedelta(hours=1)
        )
    )
    recent_starts = db.scalar(
        select(func.count(ShopifyOAuthState.state_hash)).where(
            ShopifyOAuthState.workspace_id == context.workspace.id,
            ShopifyOAuthState.user_id == context.user.id,
            ShopifyOAuthState.created_at >= now - timedelta(hours=1),
        )
    )
    if int(recent_starts or 0) >= MAX_CONNECTION_STARTS_PER_HOUR:
        db.rollback()
        raise HTTPException(
            status_code=429,
            detail={
                "code": "shopify_connection_rate_limited",
                "message": "Too many Shopify connection attempts. Try again later.",
            },
            headers={"Retry-After": "3600"},
        )
    db.execute(
        update(ShopifyOAuthState)
        .where(
            ShopifyOAuthState.workspace_id == context.workspace.id,
            ShopifyOAuthState.consumed_at.is_(None),
        )
        .values(consumed_at=now)
    )
    state = new_state()
    db.add(
        ShopifyOAuthState(
            state_hash=state_digest(state),
            workspace_id=context.workspace.id,
            user_id=context.user.id,
            handoff_hash=state_digest(state),
            client=payload.client,
            expires_at=now + timedelta(seconds=SHOPIFY_STATE_TTL_SECONDS),
            created_at=now,
        )
    )
    db.commit()
    if payload.client == "mobile":
        assert settings.shopify_app_url
        origin = urlsplit(settings.shopify_app_url)
        handoff_url = urlunsplit(
            (
                origin.scheme,
                origin.netloc,
                "/api/shopify/connect/handoff",
                urlencode({"state": state}),
                "",
            )
        )
        return {"handoff_url": handoff_url}
    response.set_cookie(
        SHOPIFY_STATE_COOKIE,
        state,
        max_age=SHOPIFY_STATE_TTL_SECONDS,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/api/shopify",
    )
    return {"authorization_url": settings.shopify_app_install_url}


@router.get("/connect/handoff")
def mobile_handoff(
    state: str = Query(min_length=40, max_length=128), db: Session = Depends(get_db)
) -> RedirectResponse:
    state_hash = state_digest(state)
    now = datetime.now(UTC)
    result = db.execute(
        update(ShopifyOAuthState)
        .where(
            ShopifyOAuthState.state_hash == state_hash,
            ShopifyOAuthState.client == "mobile",
            ShopifyOAuthState.handoff_used_at.is_(None),
            ShopifyOAuthState.consumed_at.is_(None),
            ShopifyOAuthState.expires_at > now,
        )
        .values(handoff_used_at=now)
    )
    if getattr(result, "rowcount", 0) != 1 or not settings.shopify_app_install_url:
        db.rollback()
        return _frontend_redirect("failed", "mobile")
    db.commit()
    response = RedirectResponse(settings.shopify_app_install_url, status_code=303)
    response.set_cookie(
        SHOPIFY_STATE_COOKIE,
        state,
        max_age=SHOPIFY_STATE_TTL_SECONDS,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/api/shopify",
    )
    return response


@router.get("/install")
def begin_shopify_oauth(
    request: Request,
    shop: str = Query(min_length=1, max_length=255),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    state = request.cookies.get(SHOPIFY_STATE_COOKIE)
    try:
        normalized_shop = normalize_shop_domain(shop)
    except ShopifyOAuthError:
        return _frontend_redirect("failed", "web")
    if (
        not shopify_ready()
        or not state
        or not verify_shopify_request(list(request.query_params.multi_items()))
    ):
        return _frontend_redirect("failed", "web")
    now = datetime.now(UTC)
    state_hash = state_digest(state)
    oauth_state = db.scalar(
        select(ShopifyOAuthState).where(
            ShopifyOAuthState.state_hash == state_hash,
            ShopifyOAuthState.consumed_at.is_(None),
            ShopifyOAuthState.expires_at > now,
        )
    )
    if oauth_state is None or not _initiating_owner_exists(db, oauth_state):
        return _frontend_redirect("failed", "web")
    conflicting_connection = db.scalar(
        select(ShopifyConnection.id).where(
            ShopifyConnection.shop_domain == normalized_shop,
            ShopifyConnection.workspace_id != oauth_state.workspace_id,
            ShopifyConnection.status != "disconnected",
        )
    )
    current_connection = db.scalar(
        select(ShopifyConnection).where(
            ShopifyConnection.workspace_id == oauth_state.workspace_id,
            ShopifyConnection.status != "disconnected",
        )
    )
    allow_reauthorization = bool(
        current_connection
        and current_connection.status == "reauth_required"
        and current_connection.shop_domain == normalized_shop
    )
    if conflicting_connection or (current_connection and not allow_reauthorization):
        return _frontend_redirect("store_in_use", oauth_state.client)
    oauth_state.shop_domain = normalized_shop
    db.commit()
    try:
        target = authorization_url(normalized_shop, state)
    except ShopifyOAuthError:
        return _frontend_redirect("failed", oauth_state.client)
    return RedirectResponse(target, status_code=303)


@router.get("/callback")
def finish_shopify_oauth(
    request: Request,
    state: str = Query(min_length=40, max_length=128),
    shop: str = Query(min_length=1, max_length=255),
    code: str | None = Query(default=None, max_length=4096),
    error: str | None = Query(default=None, max_length=100),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    try:
        normalized_shop = normalize_shop_domain(shop)
    except ShopifyOAuthError:
        return _frontend_redirect("failed", "web")
    cookie_state = request.cookies.get(SHOPIFY_STATE_COOKIE)
    if (
        not cookie_state
        or not hmac_compare(state, cookie_state)
        or not verify_shopify_request(list(request.query_params.multi_items()))
    ):
        return _frontend_redirect("failed", "web")
    state_hash = state_digest(state)
    now = datetime.now(UTC)
    oauth_state = db.scalar(
        select(ShopifyOAuthState).where(
            ShopifyOAuthState.state_hash == state_hash,
            ShopifyOAuthState.shop_domain == normalized_shop,
            ShopifyOAuthState.consumed_at.is_(None),
            ShopifyOAuthState.expires_at > now,
        )
    )
    if oauth_state is None or not _initiating_owner_exists(db, oauth_state):
        return _frontend_redirect("failed", "web")
    client = oauth_state.client
    consumed = db.execute(
        update(ShopifyOAuthState)
        .where(
            ShopifyOAuthState.state_hash == state_hash,
            ShopifyOAuthState.consumed_at.is_(None),
            ShopifyOAuthState.expires_at > now,
        )
        .values(consumed_at=now)
        .execution_options(synchronize_session=False)
    )
    if getattr(consumed, "rowcount", 0) != 1:
        db.rollback()
        return _frontend_redirect("failed", client)
    workspace_id = oauth_state.workspace_id
    expected_shop = oauth_state.shop_domain
    db.commit()
    if error or not code or expected_shop != normalized_shop:
        return _frontend_redirect("failed", client)
    try:
        token_bundle = exchange_authorization_code(normalized_shop, code)
        encrypted_token = encrypt_shopify_token(token_bundle.access_token)
    except ShopifyOAuthError as provider_error:
        del provider_error
        return _frontend_redirect("failed", client)
    if SHOPIFY_REQUIRED_SCOPE not in token_bundle.scopes:
        return _frontend_redirect("failed", client)
    connection = db.scalar(
        select(ShopifyConnection).where(ShopifyConnection.workspace_id == workspace_id)
    )
    if connection is None:
        connection = ShopifyConnection(
            workspace_id=workspace_id,
            shop_domain=normalized_shop,
            shop_name=normalized_shop.removesuffix(".myshopify.com"),
            token_encrypted=encrypted_token,
            refresh_token_encrypted=(
                encrypt_shopify_token(token_bundle.refresh_token)
                if token_bundle.refresh_token
                else None
            ),
            token_expires_at=token_bundle.expires_at,
            refresh_token_expires_at=token_bundle.refresh_token_expires_at,
            scopes=token_bundle.scopes,
            status="connected",
            connected_at=now,
            updated_at=now,
        )
        db.add(connection)
    else:
        connection.shop_domain = normalized_shop
        connection.shop_name = normalized_shop.removesuffix(".myshopify.com")
        connection.token_encrypted = encrypted_token
        connection.refresh_token_encrypted = (
            encrypt_shopify_token(token_bundle.refresh_token)
            if token_bundle.refresh_token
            else None
        )
        connection.token_expires_at = token_bundle.expires_at
        connection.refresh_token_expires_at = token_bundle.refresh_token_expires_at
        connection.token_refresh_started_at = None
        connection.scopes = token_bundle.scopes
        connection.status = "connected"
        connection.connected_at = now
        connection.updated_at = now
        connection.last_error_code = None
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return _frontend_redirect("store_in_use", client)
    return _frontend_redirect("connected", client)


@router.delete("/connection", status_code=204)
def disconnect_shopify(
    context: CurrentWorkspace = Depends(require_owner), db: Session = Depends(get_db)
) -> Response:
    connection = db.scalar(
        select(ShopifyConnection).where(
            ShopifyConnection.workspace_id == context.workspace.id,
        )
    )
    if connection:
        connection.status = "disconnected"
        connection.token_encrypted = None
        connection.refresh_token_encrypted = None
        connection.token_expires_at = None
        connection.refresh_token_expires_at = None
        connection.token_refresh_started_at = None
        connection.updated_at = datetime.now(UTC)
        db.execute(
            delete(OrderVerificationChallenge).where(
                OrderVerificationChallenge.connection_id == connection.id
            )
        )
        db.execute(
            delete(ShopifyOAuthState).where(
                ShopifyOAuthState.workspace_id == context.workspace.id,
                ShopifyOAuthState.consumed_at.is_(None),
            )
        )
        db.commit()
    return Response(status_code=204)


async def _read_shopify_webhook_body(request: Request) -> bytes:
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_SHOPIFY_WEBHOOK_BYTES:
            raise HTTPException(
                status_code=413,
                detail={
                    "code": "shopify_webhook_too_large",
                    "message": "Webhook payload is too large.",
                },
            )
    return bytes(body)


def _initiating_owner_exists(db: Session, state: ShopifyOAuthState) -> bool:
    return (
        db.scalar(
            select(Membership.id).where(
                Membership.workspace_id == state.workspace_id,
                Membership.user_id == state.user_id,
                Membership.role == "owner",
            )
        )
        is not None
    )


def _frontend_redirect(result: str, client: str) -> RedirectResponse:
    if client == "mobile":
        return RedirectResponse(
            f"chatpilot://settings?shopify_connection={result}", status_code=303
        )
    parts = urlsplit(settings.app_base_url)
    query = urlencode({"shopify_connection": result})
    return RedirectResponse(
        urlunsplit((parts.scheme, parts.netloc, parts.path or "/", query, "")), status_code=303
    )


def hmac_compare(left: str, right: str) -> bool:
    import hmac

    return hmac.compare_digest(left, right)
