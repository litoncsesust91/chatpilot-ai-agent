import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentWorkspace, require_owner
from app.config import settings
from app.db import get_db
from app.models.channel_account import ChannelAccount
from app.models.channel_oauth_state import ChannelOAuthState
from app.models.membership import Membership
from app.schemas.channel_oauth import ChannelConnectStart, WhatsAppSignupComplete
from app.services.meta_channels import (
    MetaProviderError,
    complete_whatsapp_signup,
    encrypt_access_token,
    exchange_oauth_code,
    oauth_url,
    require_meta_channels_ready,
    subscribe_facebook_page,
)

router = APIRouter(prefix="/api/channels/oauth", tags=["channel OAuth"])
STATE_TTL = timedelta(minutes=10)
PROVIDERS = {"facebook", "instagram", "whatsapp"}


@router.post("/{provider}/start", response_model=ChannelConnectStart)
def start_connection(
    provider: str,
    context: CurrentWorkspace = Depends(require_owner),
    db: Session = Depends(get_db),
) -> ChannelConnectStart:
    if provider not in PROVIDERS:
        raise HTTPException(
            status_code=404,
            detail={"code": "channel_provider_not_found", "message": "Channel not found."},
        )
    require_meta_channels_ready()
    if provider == "whatsapp" and not settings.meta_whatsapp_config_id:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "whatsapp_signup_not_configured",
                "message": "WhatsApp setup is not configured yet.",
            },
        )

    now = datetime.now(UTC)
    db.execute(delete(ChannelOAuthState).where(ChannelOAuthState.expires_at < now))
    state = secrets.token_urlsafe(32)
    db.add(
        ChannelOAuthState(
            state_hash=hashlib.sha256(state.encode()).hexdigest(),
            workspace_id=context.workspace.id,
            user_id=context.user.id,
            provider=provider,
            expires_at=now + STATE_TTL,
        )
    )
    db.commit()
    return ChannelConnectStart(
        provider=provider,
        authorization_url=oauth_url(provider, state) if provider != "whatsapp" else None,
        state=state,
        meta_app_id=settings.meta_app_id or "",
        graph_api_version=settings.meta_graph_api_version,
        whatsapp_config_id=settings.meta_whatsapp_config_id if provider == "whatsapp" else None,
    )


@router.get("/callback")
def oauth_callback(
    code: str | None = Query(default=None, max_length=4096),
    state: str = Query(min_length=32, max_length=128),
    error: str | None = Query(default=None, max_length=200),
    db: Session = Depends(get_db),
) -> RedirectResponse:
    oauth_state = _consume_state(db, state)
    if error or not code or oauth_state.provider == "whatsapp":
        return _frontend_redirect("failed")
    if not _owner_membership_exists(db, oauth_state):
        return _frontend_redirect("failed")
    db.rollback()
    try:
        require_meta_channels_ready()
        accounts, expires_at = exchange_oauth_code(oauth_state.provider, code)
        pending_pages = oauth_state.provider == "facebook" and len(accounts) > 1
        has_pending_pages = False
        for account in accounts:
            status = "connected"
            if oauth_state.provider == "facebook":
                if pending_pages:
                    existing = db.scalar(
                        select(ChannelAccount).where(
                            ChannelAccount.workspace_id == oauth_state.workspace_id,
                            ChannelAccount.provider == "facebook",
                            ChannelAccount.external_account_id == account["id"],
                        )
                    )
                    if existing is None or existing.status != "connected":
                        status = "pending_selection"
                        has_pending_pages = True
                else:
                    subscribe_facebook_page(account["id"], account["token"])
            _save_account(
                db,
                oauth_state.workspace_id,
                oauth_state.provider,
                account["id"],
                account["name"],
                account["token"],
                expires_at,
                account.get("parent_id"),
                status,
            )
        db.commit()
    except MetaProviderError as provider_error:
        db.rollback()
        return _frontend_redirect(
            "account_in_use"
            if provider_error.code == "channel_account_in_use"
            else "failed"
        )
    except (HTTPException, IntegrityError):
        db.rollback()
        return _frontend_redirect("failed")
    return _frontend_redirect("choose_accounts" if has_pending_pages else "connected")


@router.post("/whatsapp/complete")
def complete_whatsapp_connection(
    payload: WhatsAppSignupComplete,
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    require_meta_channels_ready()
    oauth_state = _consume_state(db, payload.state, "whatsapp")
    if not _owner_membership_exists(db, oauth_state):
        raise HTTPException(
            status_code=403,
            detail={"code": "owner_required", "message": "Workspace owner access is required."},
        )
    db.rollback()
    try:
        account, expires_at = complete_whatsapp_signup(
            payload.code,
            payload.waba_id,
            payload.phone_number_id,
            payload.pin,
            register_phone=payload.signup_event != "FINISH_WHATSAPP_BUSINESS_APP_ONBOARDING",
        )
        _save_account(
            db,
            oauth_state.workspace_id,
            "whatsapp",
            account["id"],
            account["name"],
            account["token"],
            expires_at,
            account.get("parent_id"),
        )
        db.commit()
    except (MetaProviderError, HTTPException, IntegrityError) as error:
        db.rollback()
        if isinstance(error, HTTPException):
            raise
        if isinstance(error, MetaProviderError) and error.code == "channel_account_in_use":
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "channel_account_in_use",
                    "message": "This Meta account is already connected to another workspace.",
                },
            ) from error
        raise HTTPException(
            status_code=502,
            detail={
                "code": "whatsapp_connection_failed",
                "message": "WhatsApp could not be connected. Try again.",
            },
        ) from error
    return {"connected": True}


def _consume_state(
    db: Session, state: str, expected_provider: str | None = None
) -> ChannelOAuthState:
    state_hash = hashlib.sha256(state.encode()).hexdigest()
    now = datetime.now(UTC)
    conditions = [
        ChannelOAuthState.state_hash == state_hash,
        ChannelOAuthState.consumed_at.is_(None),
        ChannelOAuthState.expires_at > now,
    ]
    if expected_provider:
        conditions.append(ChannelOAuthState.provider == expected_provider)
    result = db.execute(
        update(ChannelOAuthState).where(*conditions).values(consumed_at=now)
    )
    if getattr(result, "rowcount", 0) != 1:
        db.rollback()
        raise HTTPException(
            status_code=400,
            detail={
                "code": "oauth_state_invalid",
                "message": "The connection session expired. Start again.",
            },
        )
    row = db.scalar(select(ChannelOAuthState).where(ChannelOAuthState.state_hash == state_hash))
    if row is None:
        db.rollback()
        raise HTTPException(
            status_code=400,
            detail={"code": "oauth_state_invalid", "message": "The connection session is invalid."},
        )
    db.commit()
    return row


def _owner_membership_exists(db: Session, oauth_state: ChannelOAuthState) -> bool:
    return db.scalar(
        select(Membership.id).where(
            Membership.workspace_id == oauth_state.workspace_id,
            Membership.user_id == oauth_state.user_id,
            Membership.role == "owner",
        )
    ) is not None


def _save_account(
    db: Session,
    workspace_id: str,
    provider: str,
    external_id: str,
    name: str,
    token: str,
    expires_at: datetime | None,
    parent_external_account_id: str | None = None,
    status: str = "connected",
) -> None:
    existing_owner = db.scalar(
        select(ChannelAccount).where(
            ChannelAccount.provider == provider,
            ChannelAccount.external_account_id == external_id,
            ChannelAccount.workspace_id != workspace_id,
            ChannelAccount.status != "disconnected",
        )
    )
    if existing_owner is not None:
        raise MetaProviderError("channel_account_in_use")
    account = db.scalar(
        select(ChannelAccount).where(
            ChannelAccount.workspace_id == workspace_id,
            ChannelAccount.provider == provider,
            ChannelAccount.external_account_id == external_id,
        )
    )
    if account is None:
        account = ChannelAccount(
            workspace_id=workspace_id,
            provider=provider,
            external_account_id=external_id,
            display_name=name[:200],
        )
        db.add(account)
    account.display_name = name[:200]
    account.status = status
    account.access_token_encrypted = encrypt_access_token(token)
    account.token_expires_at = expires_at
    account.token_refresh_started_at = None
    account.parent_external_account_id = parent_external_account_id
    account.connected_at = datetime.now(UTC)
    account.last_error_code = None


def _frontend_redirect(result: str) -> RedirectResponse:
    return RedirectResponse(
        f"{settings.app_base_url.rstrip('/')}?channel_connection={result}", status_code=303
    )


