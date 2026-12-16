from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentWorkspace, get_current_context, require_owner
from app.config import settings
from app.db import get_db
from app.models.channel_account import ChannelAccount
from app.schemas.channel_account import ChannelAccountList, ChannelAccountResponse
from app.services.meta_channels import (
    MetaProviderError,
    decrypt_access_token,
    meta_oauth_ready,
    require_meta_channels_ready,
    subscribe_facebook_page,
    unsubscribe_channel,
)

router = APIRouter(prefix="/api/channels/accounts", tags=["channel accounts"])
CONNECTING_TTL = timedelta(minutes=2)
PAGE_SELECTION_TTL = timedelta(hours=24)


@router.get("", response_model=ChannelAccountList)
def list_channel_accounts(
    context: CurrentWorkspace = Depends(get_current_context),
    db: Session = Depends(get_db),
) -> ChannelAccountList:
    now = datetime.now(UTC)
    expired = db.scalars(
        select(ChannelAccount)
        .where(
            ChannelAccount.workspace_id == context.workspace.id,
            ChannelAccount.status == "pending_selection",
            ChannelAccount.connected_at < now - PAGE_SELECTION_TTL,
        )
    ).all()
    for account in expired:
        account.status = "disconnected"
        account.access_token_encrypted = None
        account.last_error_code = "page_selection_expired"
    if expired:
        db.commit()
    rows = db.scalars(
        select(ChannelAccount)
        .where(ChannelAccount.workspace_id == context.workspace.id)
        .where(ChannelAccount.status != "disconnected")
        .order_by(ChannelAccount.provider, ChannelAccount.display_name)
    ).all()
    meta_ready = meta_oauth_ready()
    webhook_ready = bool(settings.meta_webhook_verify_token)
    return ChannelAccountList(
        items=[ChannelAccountResponse.model_validate(row) for row in rows],
        meta_channels_ready=meta_ready and webhook_ready,
        meta_webhook_ready=webhook_ready,
        whatsapp_signup_ready=(
            meta_ready and webhook_ready and bool(settings.meta_whatsapp_config_id)
        ),
    )


@router.post("/{account_id}/connect", response_model=ChannelAccountResponse)
def connect_selected_account(
    account_id: str,
    context: CurrentWorkspace = Depends(require_owner),
    db: Session = Depends(get_db),
) -> ChannelAccount:
    account = db.scalar(
        select(ChannelAccount)
        .where(
            ChannelAccount.id == account_id,
            ChannelAccount.workspace_id == context.workspace.id,
        )
        .with_for_update()
    )
    if account is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "channel_account_not_found", "message": "Channel account not found."},
        )
    if account.status == "connected":
        return account
    require_meta_channels_ready()
    now = datetime.now(UTC)
    if account.status == "pending_selection":
        selected_at = (
            account.connected_at.replace(tzinfo=UTC)
            if account.connected_at.tzinfo is None
            else account.connected_at
        )
        if now - selected_at > PAGE_SELECTION_TTL:
            account.status = "disconnected"
            account.access_token_encrypted = None
            account.last_error_code = "page_selection_expired"
            db.commit()
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "page_selection_expired",
                    "message": "This Page selection expired. Connect Facebook again to choose it.",
                },
            )
    if account.status == "connecting":
        started_at = (
            account.connected_at.replace(tzinfo=UTC)
            if account.connected_at.tzinfo is None
            else account.connected_at
        )
        if now - started_at < CONNECTING_TTL:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "channel_connection_in_progress",
                    "message": "This Page is still connecting.",
                },
            )
    elif account.status != "pending_selection":
        raise HTTPException(
            status_code=409,
            detail={
                "code": "channel_account_unavailable",
                "message": "This account cannot be connected right now.",
            },
        )
    if account.provider != "facebook" or not account.access_token_encrypted:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "channel_account_unavailable",
                "message": "This account cannot be connected right now.",
            },
        )
    encrypted_token = account.access_token_encrypted
    external_id = account.external_account_id
    account.status = "connecting"
    account.connected_at = now
    account.last_error_code = None
    db.commit()
    try:
        subscribe_facebook_page(external_id, decrypt_access_token(encrypted_token))
    except MetaProviderError as error:
        account = db.scalar(
            select(ChannelAccount).where(
                ChannelAccount.id == account_id,
                ChannelAccount.workspace_id == context.workspace.id,
            )
        )
        if account is not None and account.status == "connecting":
            account.status = "pending_selection"
            account.last_error_code = "provider_connect_failed"
            db.commit()
        raise HTTPException(
            status_code=502,
            detail={
                "code": "provider_connect_failed",
                "message": "Meta could not connect this Page. Try again.",
            },
        ) from error
    account = db.scalar(
        select(ChannelAccount).where(
            ChannelAccount.id == account_id,
            ChannelAccount.workspace_id == context.workspace.id,
        )
    )
    if account is None or account.status != "connecting":
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail={
                "code": "channel_account_unavailable",
                "message": "This account changed during connection.",
            },
        )
    account.status = "connected"
    account.connected_at = datetime.now(UTC)
    account.last_error_code = None
    db.commit()
    db.refresh(account)
    return account


@router.delete("/{account_id}", response_model=ChannelAccountResponse)
def disconnect_channel_account(
    account_id: str,
    context: CurrentWorkspace = Depends(require_owner),
    db: Session = Depends(get_db),
) -> ChannelAccount:
    account = db.scalar(
        select(ChannelAccount)
        .where(ChannelAccount.id == account_id)
        .where(ChannelAccount.workspace_id == context.workspace.id)
        .with_for_update()
    )
    if account is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "channel_account_not_found", "message": "Channel account not found."},
        )
    if account.status == "disconnected":
        raise HTTPException(
            status_code=409,
            detail={
                "code": "channel_account_disconnected",
                "message": "Channel account is already disconnected.",
            },
        )
    provider, external_id = account.provider, account.external_account_id
    parent_id, encrypted_token = account.parent_external_account_id, account.access_token_encrypted
    should_unsubscribe = account.status in {"connected", "reauth_required"}
    if account.status == "connecting":
        raise HTTPException(
            status_code=409,
            detail={
                "code": "channel_connection_in_progress",
                "message": "Wait for this account to finish connecting.",
            },
        )
    if account.provider == "whatsapp" and account.parent_external_account_id:
        other_phone = db.scalar(
            select(ChannelAccount.id)
            .where(
                ChannelAccount.workspace_id == account.workspace_id,
                ChannelAccount.provider == "whatsapp",
                ChannelAccount.parent_external_account_id == account.parent_external_account_id,
                ChannelAccount.id != account.id,
                ChannelAccount.status != "disconnected",
            )
            .limit(1)
        )
        should_unsubscribe = other_phone is None
    cleanup_failed = False
    account.status = "disconnected"
    account.access_token_encrypted = None
    account.token_refresh_started_at = None
    account.last_error_code = None
    db.commit()
    if should_unsubscribe and encrypted_token:
        try:
            unsubscribe_channel(
                provider,
                external_id,
                parent_id,
                decrypt_access_token(encrypted_token),
            )
        except MetaProviderError:
            cleanup_failed = True
    if cleanup_failed:
        account.last_error_code = "provider_disconnect_incomplete"
        db.commit()
    db.refresh(account)
    return account
