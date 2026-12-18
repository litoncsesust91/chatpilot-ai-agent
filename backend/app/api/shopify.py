import json
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import delete, false, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies import (
    CurrentWorkspace,
    get_current_context,
    request_session_token,
    require_owner,
)
from app.config import settings
from app.db import get_db
from app.models.conversation import Conversation, Message
from app.models.membership import Membership
from app.models.shopify import (
    OrderVerificationChallenge,
    ShopifyConnection,
    ShopifyCustomerConversation,
    ShopifyOAuthState,
    ShopifyOrderConversation,
    ShopifyPendingInstallation,
    ShopifyPrivacyRequest,
    ShopifyStaffLink,
)
from app.models.user import User
from app.models.workspace import Workspace
from app.services.auth import DUMMY_PASSWORD_HASH
from app.services.passwords import verify_password
from app.services.rate_limit import login_limiter
from app.services.shopify_oauth import (
    SHOPIFY_REQUIRED_SCOPE,
    SHOPIFY_STATE_COOKIE,
    SHOPIFY_STATE_TTL_SECONDS,
    ShopifyOAuthError,
    authorization_url,
    decrypt_shopify_token,
    encrypt_shopify_token,
    exchange_authorization_code,
    exchange_shopify_id_token,
    new_state,
    normalize_shop_domain,
    shopify_customer_id_digest,
    shopify_ready,
    state_digest,
    verify_shopify_request,
    verify_shopify_webhook_signature,
)
from app.services.shopify_session import (
    ShopifySessionTokenError,
    verify_shopify_id_token,
)

router = APIRouter(prefix="/api/shopify", tags=["Shopify integration"])
MAX_CONNECTION_STARTS_PER_HOUR = 5
MAX_SHOPIFY_WEBHOOK_BYTES = 65_536
MAX_PRIVACY_EXPORT_BYTES = 3_000_000
SHOPIFY_PENDING_INSTALL_COOKIE = "chatpilot_shopify_pending_install"
SHOPIFY_PENDING_INSTALL_TTL_SECONDS = 1800


class ConnectStartRequest(BaseModel):
    client: Literal["web", "mobile"] = "web"


class EmbeddedLinkRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    workspace_id: str | None = Field(default=None, max_length=36)


@router.post("/embedded/link")
def link_embedded_shopify_account(
    payload: EmbeddedLinkRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    if not settings.shopify_public_app:
        raise HTTPException(status_code=404, detail="Shopify embedded sign-in is unavailable.")
    try:
        id_token = request_session_token(request)
        identity = verify_shopify_id_token(id_token)
    except ShopifySessionTokenError as error:
        raise HTTPException(
            status_code=401,
            detail={"code": "shopify_session_invalid", "message": "Refresh the Shopify session."},
            headers={"X-Shopify-Retry-Invalid-Session-Request": "1"},
        ) from error

    client_ip = request.client.host if request.client else "unknown"
    if login_limiter.is_limited(client_ip):
        raise HTTPException(
            status_code=429,
            detail={
                "code": "rate_limited",
                "message": "Too many sign-in attempts. Try again later.",
            },
            headers={"Retry-After": "900"},
        )
    email = str(payload.email).strip().casefold()
    user = db.scalar(select(User).where(User.email == email, User.is_active.is_(True)))
    password_valid = verify_password(
        user.password_hash if user else DUMMY_PASSWORD_HASH, payload.password
    )
    if user is None or not password_valid:
        login_limiter.record_failure(client_ip)
        raise HTTPException(
            status_code=401,
            detail={"code": "invalid_credentials", "message": "Invalid email or password."},
        )
    connection = db.scalar(
        select(ShopifyConnection).where(
            ShopifyConnection.shop_domain == identity.shop_domain,
            ShopifyConnection.status != "disconnected",
        )
    )
    memberships_query = (
        select(Membership, Workspace)
        .join(Workspace, Workspace.id == Membership.workspace_id)
        .where(Membership.user_id == user.id)
    )
    if connection is not None:
        memberships_query = memberships_query.where(
            Membership.workspace_id == connection.workspace_id
        )
    else:
        memberships_query = memberships_query.where(Membership.role == "owner")
    memberships = db.execute(memberships_query.order_by(Workspace.name)).all()
    if not memberships:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "shopify_workspace_access_required",
                "message": (
                    "Sign in with a workspace owner account to connect this store, or ask "
                    "the owner to invite your ChatPilot account."
                ),
            },
        )
    if payload.workspace_id is None and len(memberships) > 1:
        login_limiter.clear(client_ip)
        return {
            "linked": False,
            "workspaces": [
                {"id": membership.workspace_id, "name": workspace.name}
                for membership, workspace in memberships
            ],
        }
    selected_workspace_id = payload.workspace_id or memberships[0][0].workspace_id
    membership = next(
        (item for item in memberships if item[0].workspace_id == selected_workspace_id), None
    )
    if membership is None:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "shopify_workspace_access_required",
                "message": "Choose a workspace you own that can connect this store.",
            },
        )
    membership_row, _workspace = membership
    if connection is None and membership_row.role != "owner":
        raise HTTPException(
            status_code=403,
            detail={
                "code": "shopify_workspace_owner_required",
                "message": "Only a workspace owner can connect a new Shopify store.",
            },
        )
    connection = db.scalar(
        select(ShopifyConnection).where(
            ShopifyConnection.workspace_id == selected_workspace_id,
            ShopifyConnection.shop_domain == identity.shop_domain,
        )
    )
    existing_link = (
        db.scalar(
            select(ShopifyStaffLink).where(
                ShopifyStaffLink.connection_id == connection.id,
                ShopifyStaffLink.shopify_user_id == identity.shopify_user_id,
            )
        )
        if connection is not None
        else None
    )
    if existing_link is not None and existing_link.user_id != user.id:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "shopify_staff_already_linked",
                "message": "This Shopify account is already linked to another ChatPilot user.",
            },
        )
    active_connection = db.scalar(
        select(ShopifyConnection).where(
            ShopifyConnection.workspace_id == selected_workspace_id,
            ShopifyConnection.status != "disconnected",
        )
    )
    if active_connection and active_connection.shop_domain != identity.shop_domain:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "shopify_workspace_store_conflict",
                "message": "This workspace already has a different Shopify store connected.",
            },
        )
    if connection is None or connection.status != "connected":
        # End the read transaction before Shopify's network request.
        db.rollback()
        try:
            if id_token is None:
                raise ShopifyOAuthError("shopify_session_invalid")
            token_bundle = exchange_shopify_id_token(identity.shop_domain, id_token)
        except ShopifyOAuthError as error:
            if error.code == "shopify_id_token_invalid":
                raise HTTPException(
                    status_code=401,
                    detail={
                        "code": "shopify_session_invalid",
                        "message": "Refresh the Shopify session and retry.",
                    },
                    headers={"X-Shopify-Retry-Invalid-Session-Request": "1"},
                ) from error
            raise HTTPException(
                status_code=502,
                detail={
                    "code": "shopify_token_exchange_failed",
                    "message": "Shopify could not authorize this store. Reload the app and retry.",
                },
            ) from error
        now = datetime.now(UTC)
        if connection is None:
            connection = ShopifyConnection(
                workspace_id=selected_workspace_id,
                shop_domain=identity.shop_domain,
                shop_name=identity.shop_domain.removesuffix(".myshopify.com"),
                scopes=token_bundle.scopes,
                connected_at=now,
            )
            db.add(connection)
        connection.token_encrypted = encrypt_shopify_token(token_bundle.access_token)
        connection.refresh_token_encrypted = (
            encrypt_shopify_token(token_bundle.refresh_token)
            if token_bundle.refresh_token
            else None
        )
        connection.token_expires_at = token_bundle.expires_at
        connection.refresh_token_expires_at = token_bundle.refresh_token_expires_at
        connection.scopes = token_bundle.scopes
        connection.status = "connected"
        connection.connected_at = now
        connection.updated_at = now
        connection.last_error_code = None
        connection.token_refresh_started_at = None
        db.flush()
    if existing_link is None:
        db.add(
            ShopifyStaffLink(
                connection_id=connection.id,
                workspace_id=selected_workspace_id,
                user_id=user.id,
                shopify_user_id=identity.shopify_user_id,
            )
        )
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail={
                "code": "shopify_store_or_staff_conflict",
                "message": (
                    "This store or Shopify staff account is already connected to another "
                    "workspace or ChatPilot account."
                ),
            },
        ) from error
    login_limiter.clear(client_ip)
    return {"linked": True}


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
        "public_app": settings.shopify_public_app,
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

    connections = db.scalars(
        select(ShopifyConnection).where(ShopifyConnection.shop_domain == shop_domain)
    ).all()
    for connection in connections:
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
            delete(ShopifyStaffLink).where(ShopifyStaffLink.connection_id == connection.id)
        )
    db.execute(
        delete(ShopifyOAuthState).where(
            ShopifyOAuthState.shop_domain == shop_domain,
            ShopifyOAuthState.consumed_at.is_(None),
        )
    )
    db.execute(
        delete(ShopifyPendingInstallation).where(
            ShopifyPendingInstallation.shop_domain == shop_domain
        )
    )
    db.commit()
    return {"received": True}


@router.post("/webhooks/privacy")
async def shopify_privacy_webhook(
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
    if not request.headers.get("content-type", "").casefold().startswith("application/json"):
        raise HTTPException(
            status_code=400,
            detail={"code": "shopify_webhook_content_type_invalid", "message": "Expected JSON."},
        )
    try:
        payload = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise HTTPException(
            status_code=400,
            detail={"code": "shopify_webhook_payload_invalid", "message": "Invalid JSON."},
        ) from error
    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=400,
            detail={"code": "shopify_webhook_payload_invalid", "message": "Invalid JSON."},
        )
    topic = request.headers.get("X-Shopify-Topic", "").casefold()
    if topic not in {"customers/data_request", "customers/redact", "shop/redact"}:
        raise HTTPException(
            status_code=400,
            detail={"code": "shopify_webhook_topic_invalid", "message": "Invalid topic."},
        )
    try:
        shop_domain = normalize_shop_domain(request.headers.get("X-Shopify-Shop-Domain", ""))
    except ShopifyOAuthError as error:
        raise HTTPException(
            status_code=400,
            detail={"code": "shopify_webhook_shop_invalid", "message": "Invalid shop."},
        ) from error

    connections = db.scalars(
        select(ShopifyConnection).where(ShopifyConnection.shop_domain == shop_domain)
    ).all()
    if topic == "customers/data_request":
        for connection in connections:
            _record_shopify_privacy_request(db, connection, payload, request)
        db.commit()
        return {"received": True}

    for connection in connections:
        if topic == "customers/redact":
            _redact_shopify_customer(db, connection, payload)
        else:
            conversation_ids = list(
                db.scalars(
                    select(ShopifyCustomerConversation.conversation_id).where(
                        ShopifyCustomerConversation.connection_id == connection.id
                    )
                ).all()
            )
            order_conversation_ids = db.scalars(
                select(ShopifyOrderConversation.conversation_id).where(
                    ShopifyOrderConversation.connection_id == connection.id
                )
            ).all()
            challenge_conversation_ids = db.scalars(
                select(OrderVerificationChallenge.conversation_id).where(
                    OrderVerificationChallenge.connection_id == connection.id
                )
            ).all()
            _erase_conversations(
                db,
                connection.workspace_id,
                list(
                    set(conversation_ids).union(
                        order_conversation_ids, challenge_conversation_ids
                    )
                ),
            )
            db.execute(
                delete(OrderVerificationChallenge).where(
                    OrderVerificationChallenge.connection_id == connection.id
                )
            )
            db.execute(
                delete(ShopifyCustomerConversation).where(
                    ShopifyCustomerConversation.connection_id == connection.id
                )
            )
            db.execute(
                delete(ShopifyOrderConversation).where(
                    ShopifyOrderConversation.connection_id == connection.id
                )
            )
            db.execute(
                delete(ShopifyPrivacyRequest).where(
                    ShopifyPrivacyRequest.connection_id == connection.id
                )
            )
            db.execute(
                delete(ShopifyPendingInstallation).where(
                    ShopifyPendingInstallation.shop_domain == shop_domain
                )
            )
            db.execute(
                delete(ShopifyOAuthState).where(
                    ShopifyOAuthState.shop_domain == shop_domain
                )
            )
            db.delete(connection)
    if not connections:
        db.execute(
            delete(ShopifyOAuthState).where(ShopifyOAuthState.shop_domain == shop_domain)
        )
        if topic == "shop/redact":
            db.execute(
                delete(ShopifyPendingInstallation).where(
                    ShopifyPendingInstallation.shop_domain == shop_domain
                )
            )
    db.commit()
    return {"received": True}


@router.get("/privacy-requests")
def list_shopify_privacy_requests(
    context: CurrentWorkspace = Depends(require_owner), db: Session = Depends(get_db)
) -> list[dict[str, object]]:
    requests = db.scalars(
        select(ShopifyPrivacyRequest)
        .where(
            ShopifyPrivacyRequest.workspace_id == context.workspace.id,
            ShopifyPrivacyRequest.status == "pending",
        )
        .order_by(ShopifyPrivacyRequest.received_at)
    ).all()
    return [
        {
            "id": item.id,
            "shopify_request_id": item.shopify_request_id,
            "received_at": item.received_at.isoformat(),
        }
        for item in requests
    ]


@router.get("/privacy-requests/{request_id}/export")
def export_shopify_privacy_request(
    request_id: str,
    context: CurrentWorkspace = Depends(require_owner),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    item = db.scalar(
        select(ShopifyPrivacyRequest).where(
            ShopifyPrivacyRequest.id == request_id,
            ShopifyPrivacyRequest.workspace_id == context.workspace.id,
        )
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Privacy request not found.")
    if item.status != "pending":
        raise HTTPException(status_code=409, detail="Privacy request is already complete.")
    customer_id = decrypt_shopify_token(item.customer_id_encrypted)
    order_ids = json.loads(decrypt_shopify_token(item.order_ids_encrypted))
    conversation_ids: set[str] = set()
    if customer_id.startswith("gid://shopify/Customer/"):
        customer_hash = shopify_customer_id_digest(customer_id)
        conversation_ids.update(
            db.scalars(
                select(ShopifyCustomerConversation.conversation_id).where(
                    ShopifyCustomerConversation.connection_id == item.connection_id,
                    ShopifyCustomerConversation.shopify_customer_id_hash == customer_hash,
                )
            ).all()
        )
    elif customer_id.startswith("email:"):
        conversation_ids.update(
            db.scalars(
                select(Conversation.id).where(
                    Conversation.workspace_id == item.workspace_id,
                    func.lower(Conversation.customer_email) == customer_id.removeprefix("email:"),
                )
            ).all()
        )
    order_gids = [f"gid://shopify/Order/{order_id}" for order_id in order_ids]
    if order_gids:
        conversation_ids.update(
            db.scalars(
                select(ShopifyOrderConversation.conversation_id).where(
                    ShopifyOrderConversation.connection_id == item.connection_id,
                    ShopifyOrderConversation.order_id.in_(order_gids),
                )
            ).all()
        )
        conversation_ids.update(
            db.scalars(
                select(OrderVerificationChallenge.conversation_id).where(
                    OrderVerificationChallenge.connection_id == item.connection_id,
                    OrderVerificationChallenge.order_id.in_(order_gids),
                )
            ).all()
        )
    conversations = db.scalars(
        select(Conversation).where(
            Conversation.workspace_id == item.workspace_id,
            Conversation.id.in_(conversation_ids) if conversation_ids else false(),
        )
    ).all()
    export_rows: list[dict[str, object]] = []
    for conversation in conversations:
        messages = db.scalars(
            select(Message)
            .where(
                Message.workspace_id == item.workspace_id,
                Message.conversation_id == conversation.id,
            )
            .order_by(Message.created_at)
        ).all()
        export_rows.append(
            {
                "conversation": {
                    "id": conversation.id,
                    "customer_name": conversation.customer_name,
                    "customer_email": conversation.customer_email,
                    "customer_external_id": conversation.customer_external_id,
                    "channel": conversation.channel,
                    "subject": conversation.subject,
                    "created_at": conversation.created_at.isoformat(),
                },
                "messages": [
                    {
                        "role": message.role,
                        "content": message.content,
                        "created_at": message.created_at.isoformat(),
                    }
                    for message in messages
                ],
            }
        )
    result: dict[str, object] = {
        "customer_reference": customer_id,
        "orders_requested": order_ids,
        "conversations": export_rows,
    }
    if len(json.dumps(result, ensure_ascii=False).encode("utf-8")) > MAX_PRIVACY_EXPORT_BYTES:
        raise HTTPException(
            status_code=413,
            detail={
                "code": "privacy_export_too_large",
                "message": "This export requires administrator assistance.",
            },
        )
    return result


@router.post("/privacy-requests/{request_id}/complete", status_code=204)
def complete_shopify_privacy_request(
    request_id: str,
    context: CurrentWorkspace = Depends(require_owner),
    db: Session = Depends(get_db),
) -> Response:
    item = db.scalar(
        select(ShopifyPrivacyRequest).where(
            ShopifyPrivacyRequest.id == request_id,
            ShopifyPrivacyRequest.workspace_id == context.workspace.id,
        )
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Privacy request not found.")
    item.status = "completed"
    item.completed_at = datetime.now(UTC)
    item.customer_id_encrypted = encrypt_shopify_token("")
    item.order_ids_encrypted = encrypt_shopify_token("[]")
    db.commit()
    return Response(status_code=204)


@router.post("/connect/start")
def start_connection(
    payload: ConnectStartRequest,
    response: Response,
    context: CurrentWorkspace = Depends(require_owner),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    if settings.shopify_public_app:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "shopify_embedded_install_required",
                "message": "Open ChatPilot from Shopify Admin to connect this store.",
            },
        )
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
    if not shopify_ready() or not verify_shopify_request(
        list(request.query_params.multi_items())
    ):
        return _frontend_redirect("failed", "web")
    now = datetime.now(UTC)
    db.execute(delete(ShopifyOAuthState).where(ShopifyOAuthState.expires_at <= now))
    if state is None:
        existing_installation = db.scalar(
            select(ShopifyConnection.id).where(
                ShopifyConnection.shop_domain == normalized_shop,
                ShopifyConnection.status != "disconnected",
            )
        )
        if existing_installation:
            return _frontend_redirect("opened", "web")
    db.execute(
        delete(ShopifyPendingInstallation).where(
            ShopifyPendingInstallation.expires_at <= now
        )
    )
    if state:
        state_hash = state_digest(state)
        oauth_state = db.scalar(
            select(ShopifyOAuthState).where(
                ShopifyOAuthState.state_hash == state_hash,
                ShopifyOAuthState.consumed_at.is_(None),
                ShopifyOAuthState.expires_at > now,
            )
        )
        if oauth_state is None:
            existing_installation = db.scalar(
                select(ShopifyConnection.id).where(
                    ShopifyConnection.shop_domain == normalized_shop,
                    ShopifyConnection.status != "disconnected",
                )
            )
            if existing_installation:
                return _frontend_redirect("opened", "web")
    else:
        state = new_state()
        oauth_state = ShopifyOAuthState(
            state_hash=state_digest(state),
            workspace_id=None,
            user_id=None,
            shop_domain=normalized_shop,
            client="web",
            expires_at=now + timedelta(seconds=SHOPIFY_STATE_TTL_SECONDS),
            created_at=now,
        )
        db.add(oauth_state)
        db.flush()
    if oauth_state is None or not _initiating_owner_exists(db, oauth_state):
        db.rollback()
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
        db.rollback()
        return _frontend_redirect("failed", oauth_state.client)
    redirect = RedirectResponse(target, status_code=303)
    if request.cookies.get(SHOPIFY_STATE_COOKIE) is None:
        db.commit()
        redirect.set_cookie(
            SHOPIFY_STATE_COOKIE,
            state,
            max_age=SHOPIFY_STATE_TTL_SECONDS,
            httponly=True,
            secure=settings.cookie_secure,
            samesite="lax",
            path="/api/shopify",
        )
    return redirect


@router.post("/pending-install/claim")
def claim_pending_shopify_install(
    request: Request,
    response: Response,
    context: CurrentWorkspace = Depends(require_owner),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    claim_secret = request.cookies.get(SHOPIFY_PENDING_INSTALL_COOKIE)
    if not claim_secret:
        raise HTTPException(
            status_code=404,
            detail={"code": "shopify_pending_install_not_found", "message": "No pending install."},
        )
    now = datetime.now(UTC)
    claim_hash = state_digest(claim_secret)
    claimed = db.execute(
        update(ShopifyPendingInstallation)
        .where(
            ShopifyPendingInstallation.claim_hash == claim_hash,
            ShopifyPendingInstallation.claimed_at.is_(None),
            ShopifyPendingInstallation.expires_at > now,
        )
        .values(claimed_at=now)
        .execution_options(synchronize_session=False)
    )
    if getattr(claimed, "rowcount", 0) != 1:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail={
                "code": "shopify_pending_install_expired",
                "message": "The Shopify install link expired. Start again from Shopify.",
            },
        )
    pending = db.get(ShopifyPendingInstallation, claim_hash)
    if pending is None:
        db.rollback()
        raise HTTPException(status_code=404, detail="Pending Shopify install not found.")
    conflicting = db.scalar(
        select(ShopifyConnection.id).where(
            ShopifyConnection.shop_domain == pending.shop_domain,
            ShopifyConnection.workspace_id != context.workspace.id,
            ShopifyConnection.status != "disconnected",
        )
    )
    connection = db.scalar(
        select(ShopifyConnection).where(
            ShopifyConnection.workspace_id == context.workspace.id,
            ShopifyConnection.shop_domain == pending.shop_domain,
        )
    )
    active_connection = db.scalar(
        select(ShopifyConnection).where(
            ShopifyConnection.workspace_id == context.workspace.id,
            ShopifyConnection.status != "disconnected",
        )
    )
    if conflicting or (
        active_connection and active_connection.shop_domain != pending.shop_domain
    ):
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail={
                "code": "shopify_workspace_store_conflict",
                "message": (
                    "This workspace or store already has a different active Shopify connection."
                ),
            },
        )
    if connection is None:
        connection = ShopifyConnection(
            workspace_id=context.workspace.id,
            shop_domain=pending.shop_domain,
            shop_id=pending.shop_id,
            shop_name=pending.shop_name,
            token_encrypted=pending.token_encrypted,
            refresh_token_encrypted=pending.refresh_token_encrypted,
            token_expires_at=pending.token_expires_at,
            refresh_token_expires_at=pending.refresh_token_expires_at,
            scopes=pending.scopes,
            status="connected",
            connected_at=now,
            updated_at=now,
        )
        db.add(connection)
    else:
        connection.shop_domain = pending.shop_domain
        connection.shop_id = pending.shop_id
        connection.shop_name = pending.shop_name
        connection.token_encrypted = pending.token_encrypted
        connection.refresh_token_encrypted = pending.refresh_token_encrypted
        connection.token_expires_at = pending.token_expires_at
        connection.refresh_token_expires_at = pending.refresh_token_expires_at
        connection.token_refresh_started_at = None
        connection.scopes = pending.scopes
        connection.status = "connected"
        connection.connected_at = now
        connection.updated_at = now
        connection.last_error_code = None
    shop_domain = pending.shop_domain
    db.delete(pending)
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail={
                "code": "shopify_workspace_store_conflict",
                "message": "The store is already connected to a workspace.",
            },
        ) from error
    response.delete_cookie(
        SHOPIFY_PENDING_INSTALL_COOKIE,
        path="/api/shopify",
        secure=settings.cookie_secure,
        httponly=True,
        samesite="lax",
    )
    return {"connected": True, "shop_domain": shop_domain}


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
    if workspace_id is None:
        if (
            token_bundle.refresh_token is None
            or token_bundle.expires_at is None
            or token_bundle.refresh_token_expires_at is None
        ):
            return _frontend_redirect("failed", client)
        pending_secret = new_state()
        db.execute(
            delete(ShopifyPendingInstallation).where(
                ShopifyPendingInstallation.expires_at <= now
            )
        )
        previous_pending = db.scalar(
            select(ShopifyPendingInstallation).where(
                ShopifyPendingInstallation.shop_domain == normalized_shop
            )
        )
        if previous_pending:
            db.delete(previous_pending)
            db.flush()
        pending = ShopifyPendingInstallation(
            claim_hash=state_digest(pending_secret),
            shop_domain=normalized_shop,
            shop_name=normalized_shop.removesuffix(".myshopify.com"),
            token_encrypted=encrypt_shopify_token(token_bundle.access_token),
            refresh_token_encrypted=encrypt_shopify_token(token_bundle.refresh_token),
            token_expires_at=token_bundle.expires_at,
            refresh_token_expires_at=token_bundle.refresh_token_expires_at,
            scopes=token_bundle.scopes,
            expires_at=now + timedelta(seconds=SHOPIFY_PENDING_INSTALL_TTL_SECONDS),
            created_at=now,
        )
        db.add(pending)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            return _frontend_redirect("failed", client)
        response = _frontend_redirect("workspace_required", client)
        response.set_cookie(
            SHOPIFY_PENDING_INSTALL_COOKIE,
            pending_secret,
            max_age=SHOPIFY_PENDING_INSTALL_TTL_SECONDS,
            httponly=True,
            secure=settings.cookie_secure,
            samesite="lax",
            path="/api/shopify",
        )
        return response
    connection = db.scalar(
        select(ShopifyConnection).where(
            ShopifyConnection.workspace_id == workspace_id,
            ShopifyConnection.shop_domain == normalized_shop,
        )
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
            ShopifyConnection.status != "disconnected",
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
            delete(ShopifyStaffLink).where(ShopifyStaffLink.connection_id == connection.id)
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


def _record_shopify_privacy_request(
    db: Session,
    connection: ShopifyConnection,
    payload: dict[str, object],
    request: Request,
) -> None:
    if not settings.shopify_token_encryption_key:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "shopify_privacy_storage_not_configured",
                "message": "Privacy request storage is unavailable.",
            },
        )
    customer = payload.get("customer")
    data_request = payload.get("data_request")
    customer_value = customer.get("id") if isinstance(customer, dict) else None
    request_value = data_request.get("id") if isinstance(data_request, dict) else None
    customer_id = _shopify_numeric_id(customer_value)
    customer_email = (
        customer.get("email", "").strip().casefold()
        if isinstance(customer, dict) and isinstance(customer.get("email"), str)
        else ""
    )
    customer_reference = (
        f"gid://shopify/Customer/{customer_id}"
        if customer_id
        else f"email:{customer_email}"
        if customer_email
        else None
    )
    request_id = str(request_value) if isinstance(request_value, (str, int)) else ""
    if not request_id:
        request_id = request.headers.get("X-Shopify-Webhook-Id", "")
    if not request_id or len(request_id) > 120 or customer_reference is None:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "shopify_privacy_request_invalid",
                "message": "Privacy request identifiers are invalid.",
            },
        )
    orders = payload.get("orders_requested", [])
    if orders is None:
        orders = []
    if not isinstance(orders, list) or len(orders) > 10_000:
        raise HTTPException(
            status_code=400,
            detail={"code": "shopify_privacy_request_invalid", "message": "Invalid order list."},
        )
    normalized_orders: list[str] = []
    for order in orders:
        order_id = _shopify_numeric_id(order)
        if order_id is None:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "shopify_privacy_request_invalid",
                    "message": "Invalid order identifier.",
                },
            )
        normalized_orders.append(order_id)
    existing = db.scalar(
        select(ShopifyPrivacyRequest.id).where(
            ShopifyPrivacyRequest.connection_id == connection.id,
            ShopifyPrivacyRequest.shopify_request_id == request_id,
        )
    )
    if existing:
        return
    db.add(
        ShopifyPrivacyRequest(
            connection_id=connection.id,
            workspace_id=connection.workspace_id,
            shopify_request_id=request_id,
            customer_id_encrypted=encrypt_shopify_token(customer_reference),
            order_ids_encrypted=encrypt_shopify_token(json.dumps(normalized_orders)),
            status="pending",
        )
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()


def _redact_shopify_customer(
    db: Session, connection: ShopifyConnection, payload: dict[str, object]
) -> None:
    customer = payload.get("customer")
    customer_value = customer.get("id") if isinstance(customer, dict) else None
    customer_id = _shopify_numeric_id(customer_value)
    customer_email = (
        customer.get("email", "").strip().casefold()
        if isinstance(customer, dict) and isinstance(customer.get("email"), str)
        else ""
    )
    customer_gid = f"gid://shopify/Customer/{customer_id}" if customer_id else None
    customer_reference = customer_gid or (f"email:{customer_email}" if customer_email else None)
    if customer_reference is None:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "shopify_privacy_request_invalid",
                "message": "Customer identifier is invalid.",
            },
        )
    orders = payload.get("orders_to_redact", [])
    if orders is None:
        orders = []
    if not isinstance(orders, list) or len(orders) > 10_000:
        raise HTTPException(
            status_code=400,
            detail={"code": "shopify_privacy_request_invalid", "message": "Invalid order list."},
        )
    order_gids: list[str] = []
    for order in orders:
        order_id = _shopify_numeric_id(order)
        if order_id is None:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "shopify_privacy_request_invalid",
                    "message": "Invalid order identifier.",
                },
            )
        order_gids.append(f"gid://shopify/Order/{order_id}")

    conversation_ids: set[str] = set()
    customer_hash = shopify_customer_id_digest(customer_gid) if customer_gid else None
    if customer_hash:
        conversation_ids.update(
            db.scalars(
                select(ShopifyCustomerConversation.conversation_id).where(
                    ShopifyCustomerConversation.connection_id == connection.id,
                    ShopifyCustomerConversation.shopify_customer_id_hash == customer_hash,
                )
            ).all()
        )
    elif customer_email:
        conversation_ids.update(
            db.scalars(
                select(Conversation.id).where(
                    Conversation.workspace_id == connection.workspace_id,
                    func.lower(Conversation.customer_email) == customer_email,
                )
            ).all()
        )
    if order_gids:
        conversation_ids.update(
            db.scalars(
                select(ShopifyOrderConversation.conversation_id).where(
                    ShopifyOrderConversation.connection_id == connection.id,
                    ShopifyOrderConversation.order_id.in_(order_gids),
                )
            ).all()
        )
    challenge_scope = [OrderVerificationChallenge.connection_id == connection.id]
    challenge_scope.append(
        or_(
            OrderVerificationChallenge.shopify_customer_id_hash == customer_hash
            if customer_hash
            else false(),
            OrderVerificationChallenge.order_id.in_(order_gids)
            if order_gids
            else false(),
        )
    )
    conversation_ids.update(
        db.scalars(
            select(OrderVerificationChallenge.conversation_id).where(*challenge_scope)
        ).all()
    )
    _erase_conversations(db, connection.workspace_id, list(conversation_ids))
    if conversation_ids:
        db.execute(
            delete(OrderVerificationChallenge).where(
                OrderVerificationChallenge.connection_id == connection.id,
                OrderVerificationChallenge.conversation_id.in_(conversation_ids),
            )
        )
    db.execute(
        delete(OrderVerificationChallenge).where(*challenge_scope)
    )
    pending_requests = db.scalars(
        select(ShopifyPrivacyRequest).where(
            ShopifyPrivacyRequest.connection_id == connection.id,
            ShopifyPrivacyRequest.status == "pending",
        )
    ).all()
    for item in pending_requests:
        if decrypt_shopify_token(item.customer_id_encrypted) == customer_reference:
            db.delete(item)


def _erase_conversations(db: Session, workspace_id: str, conversation_ids: list[str]) -> None:
    if not conversation_ids:
        return
    db.execute(
        delete(Message).where(
            Message.workspace_id == workspace_id,
            Message.conversation_id.in_(conversation_ids),
        )
    )
    db.execute(
        delete(ShopifyCustomerConversation).where(
            ShopifyCustomerConversation.workspace_id == workspace_id,
            ShopifyCustomerConversation.conversation_id.in_(conversation_ids),
        )
    )
    db.execute(
        delete(ShopifyOrderConversation).where(
            ShopifyOrderConversation.workspace_id == workspace_id,
            ShopifyOrderConversation.conversation_id.in_(conversation_ids),
        )
    )
    db.execute(
        update(Conversation)
        .where(
            Conversation.workspace_id == workspace_id,
            Conversation.id.in_(conversation_ids),
        )
        .values(
            customer_name="Deleted customer",
            customer_email=None,
            customer_external_id=None,
            subject="Deleted conversation",
            status="closed",
            unread_count=0,
        )
    )


def _shopify_numeric_id(value: object) -> str | None:
    if isinstance(value, int) and not isinstance(value, bool):
        normalized = str(value)
    elif isinstance(value, str) and value.isdigit():
        normalized = value
    else:
        return None
    return normalized if len(normalized) <= 30 else None


def _initiating_owner_exists(db: Session, state: ShopifyOAuthState) -> bool:
    if state.workspace_id is None and state.user_id is None:
        return True
    if state.workspace_id is None or state.user_id is None:
        return False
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
