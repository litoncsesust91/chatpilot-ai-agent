from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.models.channel_account import ChannelAccount
from app.services.meta_channels import (
    MetaProviderError,
    decrypt_access_token,
    encrypt_access_token,
    refresh_instagram_access_token,
)

REFRESH_AHEAD = timedelta(days=7)
REFRESH_LEASE_TTL = timedelta(minutes=10)


def refresh_due_instagram_tokens(
    db: Session, *, now: datetime | None = None
) -> dict[str, int]:
    """Refresh Instagram tokens approaching expiry without holding DB locks over HTTP."""
    current_time = now or datetime.now(UTC)
    due_before = current_time + REFRESH_AHEAD
    stale_before = current_time - REFRESH_LEASE_TTL
    account_ids = db.scalars(
        select(ChannelAccount.id).where(
            ChannelAccount.provider == "instagram",
            ChannelAccount.status == "connected",
            ChannelAccount.access_token_encrypted.is_not(None),
            ChannelAccount.token_expires_at.is_not(None),
            ChannelAccount.token_expires_at <= due_before,
        )
    ).all()
    results = {
        "refreshed": 0,
        "reauth_required": 0,
        "retryable_failures": 0,
        "configuration_errors": 0,
    }

    for account_id in account_ids:
        claimed = db.execute(
            update(ChannelAccount)
            .where(
                ChannelAccount.id == account_id,
                ChannelAccount.provider == "instagram",
                ChannelAccount.status == "connected",
                ChannelAccount.token_expires_at <= due_before,
                or_(
                    ChannelAccount.token_refresh_started_at.is_(None),
                    ChannelAccount.token_refresh_started_at < stale_before,
                ),
            )
            .values(token_refresh_started_at=current_time)
        )
        db.commit()
        if getattr(claimed, "rowcount", 0) != 1:
            continue

        row = db.execute(
            select(ChannelAccount.access_token_encrypted, ChannelAccount.token_expires_at).where(
                ChannelAccount.id == account_id,
                ChannelAccount.status == "connected",
                ChannelAccount.token_refresh_started_at == current_time,
            )
        ).one_or_none()
        db.commit()
        if row is None:
            continue
        encrypted_token, expires_at = row
        if not encrypted_token or expires_at is None:
            _finish_refresh(
                db,
                account_id,
                current_time,
                status="reauth_required",
                error_code="token_missing",
            )
            results["reauth_required"] += 1
            continue

        if _as_utc(expires_at) <= current_time:
            _finish_refresh(
                db,
                account_id,
                current_time,
                status="reauth_required",
                error_code="token_expired",
            )
            results["reauth_required"] += 1
            continue

        try:
            access_token = decrypt_access_token(encrypted_token)
            refreshed_token, refreshed_expiry = refresh_instagram_access_token(access_token)
            encrypted_refreshed_token = encrypt_access_token(refreshed_token)
        except MetaProviderError as error:
            configuration_error = error.code in {
                "token_encryption_not_configured",
                "token_encryption_key_invalid",
                "token_encryption_unavailable",
            }
            reauth_required = not error.retryable and not configuration_error
            _finish_refresh(
                db,
                account_id,
                current_time,
                status="reauth_required" if reauth_required else "connected",
                error_code=(
                    "token_encryption_not_ready"
                    if configuration_error
                    else "token_refresh_failed"
                ),
            )
            if configuration_error:
                results["configuration_errors"] += 1
            else:
                results["reauth_required" if reauth_required else "retryable_failures"] += 1
            continue

        updated = db.execute(
            update(ChannelAccount)
            .where(
                ChannelAccount.id == account_id,
                ChannelAccount.provider == "instagram",
                ChannelAccount.status == "connected",
                ChannelAccount.token_refresh_started_at == current_time,
            )
            .values(
                access_token_encrypted=encrypted_refreshed_token,
                token_expires_at=refreshed_expiry,
                token_refresh_started_at=None,
                last_error_code=None,
            )
        )
        db.commit()
        if getattr(updated, "rowcount", 0) == 1:
            results["refreshed"] += 1

    return results


def _finish_refresh(
    db: Session,
    account_id: str,
    claimed_at: datetime,
    *,
    status: str,
    error_code: str,
) -> None:
    db.execute(
        update(ChannelAccount)
        .where(
            ChannelAccount.id == account_id,
            ChannelAccount.status == "connected",
            ChannelAccount.token_refresh_started_at == claimed_at,
        )
        .values(
            status=status,
            token_refresh_started_at=None,
            last_error_code=error_code,
        )
    )
    db.commit()


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
