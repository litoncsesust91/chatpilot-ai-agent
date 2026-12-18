import base64
import binascii
import hashlib
import hmac
import re
import secrets
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import httpx
from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.config import settings
from app.models.shopify import ShopifyConnection

SHOP_DOMAIN = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9-]{0,252}\.myshopify\.com$")
SHOPIFY_STATE_COOKIE = "chatpilot_shopify_state"
SHOPIFY_STATE_TTL_SECONDS = 600
SHOPIFY_REQUIRED_SCOPE = "read_orders"
SHOPIFY_TOKEN_AAD = b"chatpilot-shopify-token-v1"
TOKEN_REFRESH_SKEW = timedelta(minutes=5)
TOKEN_REFRESH_LEASE = timedelta(seconds=45)


class ShopifyOAuthError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class ShopifyTokenBundle:
    access_token: str
    scopes: list[str]
    expires_at: datetime | None
    refresh_token: str | None
    refresh_token_expires_at: datetime | None


def shopify_ready() -> bool:
    shared = bool(
        settings.shopify_enabled
        and settings.shopify_client_id
        and settings.shopify_client_secret
        and settings.shopify_app_url
        and settings.shopify_token_encryption_key
    )
    if settings.shopify_public_app:
        return shared
    return bool(shared and settings.shopify_app_install_url and settings.shopify_callback_url)


def normalize_shop_domain(shop: str) -> str:
    value = shop.strip().lower()
    if len(value) > 255 or not SHOP_DOMAIN.fullmatch(value):
        raise ShopifyOAuthError("shop_domain_invalid")
    return value


def new_state() -> str:
    return secrets.token_urlsafe(32)


def state_digest(state: str) -> str:
    return hashlib.sha256(state.encode("utf-8")).hexdigest()


def verify_shopify_request(query: list[tuple[str, str]], *, now: float | None = None) -> bool:
    values: dict[str, list[str]] = defaultdict(list)
    supplied_hmac: str | None = None
    timestamp: str | None = None
    for key, value in query:
        if key == "hmac":
            if supplied_hmac is not None:
                return False
            supplied_hmac = value
        elif key == "timestamp":
            if timestamp is not None:
                return False
            timestamp = value
            values[key].append(value)
        else:
            values[key].append(value)
    if any(len(items) != 1 for items in values.values()):
        return False
    if not supplied_hmac or not timestamp or not settings.shopify_client_secret:
        return False
    try:
        timestamp_number = int(timestamp)
    except ValueError:
        return False
    current = time.time() if now is None else now
    if abs(current - timestamp_number) > 300:
        return False
    message = "&".join(
        f"{key}={','.join(values[key])}" for key in sorted(values)
    )
    expected = hmac.new(
        settings.shopify_client_secret.get_secret_value().encode("utf-8"),
        message.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, supplied_hmac)


def verify_shopify_webhook_signature(body: bytes, supplied_signature: str | None) -> bool:
    if not supplied_signature or not settings.shopify_client_secret:
        return False
    expected = base64.b64encode(
        hmac.new(
            settings.shopify_client_secret.get_secret_value().encode("utf-8"),
            body,
            hashlib.sha256,
        ).digest()
    ).decode("ascii")
    return hmac.compare_digest(expected, supplied_signature)


def authorization_url(shop: str, state: str) -> str:
    if not shopify_ready() or not settings.shopify_client_id or not settings.shopify_callback_url:
        raise ShopifyOAuthError("shopify_not_configured")
    query = urlencode(
        {
            "client_id": settings.shopify_client_id,
            "scope": SHOPIFY_REQUIRED_SCOPE,
            "redirect_uri": settings.shopify_callback_url,
            "state": state,
        }
    )
    return f"https://{normalize_shop_domain(shop)}/admin/oauth/authorize?{query}"


def exchange_authorization_code(shop: str, code: str) -> ShopifyTokenBundle:
    if (
        not shopify_ready()
        or not settings.shopify_client_id
        or not settings.shopify_client_secret
    ):
        raise ShopifyOAuthError("shopify_not_configured")
    normalized_shop = normalize_shop_domain(shop)
    try:
        response = httpx.post(
            f"https://{normalized_shop}/admin/oauth/access_token",
            data={
                "client_id": settings.shopify_client_id,
                "client_secret": settings.shopify_client_secret.get_secret_value(),
                "code": code,
                "expiring": "1",
            },
            headers={"Accept": "application/json"},
            timeout=10.0,
        )
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as error:
        raise ShopifyOAuthError("shopify_exchange_failed") from error
    bundle = _token_bundle(payload)
    if bundle is None:
        raise ShopifyOAuthError("shopify_exchange_failed")
    if SHOPIFY_REQUIRED_SCOPE not in bundle.scopes:
        raise ShopifyOAuthError("shopify_scope_missing")
    return bundle


def exchange_shopify_id_token(shop: str, id_token: str) -> ShopifyTokenBundle:
    """Exchange a verified Shopify Admin ID token for an expiring offline token."""
    if (
        not settings.shopify_client_id
        or not settings.shopify_client_secret
        or not settings.shopify_token_encryption_key
    ):
        raise ShopifyOAuthError("shopify_not_configured")
    normalized_shop = normalize_shop_domain(shop)
    try:
        response = httpx.post(
            f"https://{normalized_shop}/admin/oauth/access_token",
            data={
                "client_id": settings.shopify_client_id,
                "client_secret": settings.shopify_client_secret.get_secret_value(),
                "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
                "subject_token": id_token,
                "subject_token_type": "urn:shopify:params:oauth:token-type:id_token",
                "requested_token_type": "urn:shopify:params:oauth:token-type:offline-access-token",
                "expiring": "1",
            },
            headers={"Accept": "application/json"},
            timeout=10.0,
        )
        if response.status_code == 400:
            raise ShopifyOAuthError("shopify_id_token_invalid")
        response.raise_for_status()
        payload = response.json()
    except ShopifyOAuthError:
        raise
    except (httpx.HTTPError, ValueError) as error:
        raise ShopifyOAuthError("shopify_token_exchange_failed") from error
    bundle = _token_bundle(payload)
    if bundle is None:
        raise ShopifyOAuthError("shopify_token_exchange_failed")
    if SHOPIFY_REQUIRED_SCOPE not in bundle.scopes:
        raise ShopifyOAuthError("shopify_scope_missing")
    return bundle


def refresh_access_token(shop: str, refresh_token: str) -> ShopifyTokenBundle:
    if not settings.shopify_client_id or not settings.shopify_client_secret:
        raise ShopifyOAuthError("shopify_not_configured")
    normalized_shop = normalize_shop_domain(shop)
    try:
        response = httpx.post(
            f"https://{normalized_shop}/admin/oauth/access_token",
            data={
                "client_id": settings.shopify_client_id,
                "client_secret": settings.shopify_client_secret.get_secret_value(),
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            },
            headers={"Accept": "application/json"},
            timeout=10.0,
        )
        if response.status_code == 401:
            raise ShopifyOAuthError("shopify_refresh_token_expired")
        response.raise_for_status()
        payload = response.json()
    except ShopifyOAuthError:
        raise
    except (httpx.HTTPError, ValueError) as error:
        raise ShopifyOAuthError("shopify_refresh_unavailable") from error
    bundle = _token_bundle(payload)
    if bundle is None or SHOPIFY_REQUIRED_SCOPE not in bundle.scopes:
        raise ShopifyOAuthError("shopify_refresh_failed")
    return bundle


def access_token_for_connection(db: Session, connection: ShopifyConnection) -> str:
    if connection.status != "connected" or not connection.token_encrypted:
        raise ShopifyOAuthError("shopify_reauthorization_required")
    now = datetime.now(UTC)
    expiry = _as_utc(connection.token_expires_at) if connection.token_expires_at else None
    if expiry is None or expiry - now > TOKEN_REFRESH_SKEW:
        token = decrypt_shopify_token(connection.token_encrypted)
        db.commit()
        return token
    if not connection.refresh_token_encrypted:
        connection.status = "reauth_required"
        connection.token_encrypted = None
        connection.updated_at = now
        db.commit()
        raise ShopifyOAuthError("shopify_reauthorization_required")
    refresh_expiry = (
        _as_utc(connection.refresh_token_expires_at)
        if connection.refresh_token_expires_at
        else None
    )
    if refresh_expiry and refresh_expiry <= now:
        connection.status = "reauth_required"
        connection.token_encrypted = None
        connection.refresh_token_encrypted = None
        connection.updated_at = now
        db.commit()
        raise ShopifyOAuthError("shopify_reauthorization_required")

    stale_lease = now - TOKEN_REFRESH_LEASE
    claimed = db.execute(
        update(ShopifyConnection)
        .where(
            ShopifyConnection.id == connection.id,
            ShopifyConnection.status == "connected",
            or_(
                ShopifyConnection.token_refresh_started_at.is_(None),
                ShopifyConnection.token_refresh_started_at < stale_lease,
            ),
        )
        .values(token_refresh_started_at=now)
        .execution_options(synchronize_session=False)
    )
    if getattr(claimed, "rowcount", 0) != 1:
        db.rollback()
        current = db.scalar(
            select(ShopifyConnection).where(ShopifyConnection.id == connection.id)
        )
        if current and current.token_encrypted and current.token_expires_at:
            current_expiry = _as_utc(current.token_expires_at)
            if current_expiry > now:
                token = decrypt_shopify_token(current.token_encrypted)
                db.commit()
                return token
        raise ShopifyOAuthError("shopify_refresh_in_progress")
    encrypted_refresh_token = connection.refresh_token_encrypted
    shop = connection.shop_domain
    db.commit()
    try:
        refreshed = refresh_access_token(shop, decrypt_shopify_token(encrypted_refresh_token))
    except ShopifyOAuthError as error:
        current = db.scalar(
            select(ShopifyConnection).where(ShopifyConnection.id == connection.id)
        )
        if current:
            current.token_refresh_started_at = None
            if error.code == "shopify_refresh_token_expired":
                current.status = "reauth_required"
                current.token_encrypted = None
                current.refresh_token_encrypted = None
            current.updated_at = datetime.now(UTC)
            db.commit()
        raise
    current = db.scalar(
        select(ShopifyConnection).where(ShopifyConnection.id == connection.id)
    )
    if current is None or current.status != "connected":
        db.rollback()
        raise ShopifyOAuthError("shopify_connection_changed")
    current.token_encrypted = encrypt_shopify_token(refreshed.access_token)
    current.token_expires_at = refreshed.expires_at
    current.refresh_token_encrypted = (
        encrypt_shopify_token(refreshed.refresh_token)
        if refreshed.refresh_token
        else None
    )
    current.refresh_token_expires_at = refreshed.refresh_token_expires_at
    current.scopes = refreshed.scopes
    current.token_refresh_started_at = None
    current.updated_at = datetime.now(UTC)
    db.commit()
    return refreshed.access_token


def _token_bundle(payload: object) -> ShopifyTokenBundle | None:
    if not isinstance(payload, dict):
        return None
    token = payload.get("access_token")
    raw_scopes = payload.get("scope")
    if not isinstance(token, str) or not token or not isinstance(raw_scopes, str):
        return None
    expires_in = payload.get("expires_in")
    refresh_expires_in = payload.get("refresh_token_expires_in")
    raw_refresh_token = payload.get("refresh_token")
    current = datetime.now(UTC)
    expires_at = _expiry(current, expires_in)
    refresh_token_expires_at = _expiry(current, refresh_expires_in)
    if (
        expires_at is None
        or not isinstance(raw_refresh_token, str)
        or not raw_refresh_token
        or refresh_token_expires_at is None
    ):
        return None
    return ShopifyTokenBundle(
        access_token=token,
        scopes=sorted({scope.strip() for scope in raw_scopes.split(",") if scope.strip()}),
        expires_at=expires_at,
        refresh_token=raw_refresh_token,
        refresh_token_expires_at=refresh_token_expires_at,
    )


def _expiry(now: datetime, seconds: object) -> datetime | None:
    if isinstance(seconds, int) and 0 < seconds < 365 * 24 * 60 * 60:
        return now + timedelta(seconds=seconds)
    return None


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def encrypt_shopify_token(token: str) -> str:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    key = _shopify_encryption_key()
    nonce = secrets.token_bytes(12)
    encrypted = AESGCM(key).encrypt(nonce, token.encode("utf-8"), SHOPIFY_TOKEN_AAD)
    return "v1:" + base64.urlsafe_b64encode(nonce + encrypted).decode("ascii")


def shopify_customer_id_digest(customer_id: str) -> str:
    key = _shopify_encryption_key()
    return hmac.new(
        key,
        b"chatpilot-shopify-customer-id-v1:" + customer_id.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _shopify_encryption_key() -> bytes:
    if not settings.shopify_token_encryption_key:
        raise ShopifyOAuthError("shopify_encryption_unavailable")
    try:
        key = base64.urlsafe_b64decode(
            settings.shopify_token_encryption_key.get_secret_value().encode("ascii")
        )
    except (ValueError, UnicodeEncodeError, binascii.Error) as error:
        raise ShopifyOAuthError("shopify_encryption_key_invalid") from error
    if len(key) != 32:
        raise ShopifyOAuthError("shopify_encryption_key_invalid")
    return key


def decrypt_shopify_token(value: str) -> str:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if not value.startswith("v1:") or not settings.shopify_token_encryption_key:
        raise ShopifyOAuthError("shopify_token_invalid")
    try:
        key = _shopify_encryption_key()
        payload = base64.urlsafe_b64decode(value[3:].encode("ascii"))
        plaintext: bytes = AESGCM(key).decrypt(
            payload[:12], payload[12:], SHOPIFY_TOKEN_AAD
        )
        return plaintext.decode("utf-8")
    except Exception as error:
        raise ShopifyOAuthError("shopify_token_invalid") from error
