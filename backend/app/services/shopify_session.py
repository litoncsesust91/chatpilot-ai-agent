import base64
import binascii
import hashlib
import hmac
import json
import time
from dataclasses import dataclass

from app.config import settings
from app.services.shopify_oauth import ShopifyOAuthError, normalize_shop_domain

MAX_ID_TOKEN_LENGTH = 8192


class ShopifySessionTokenError(Exception):
    pass


@dataclass(frozen=True)
class ShopifySessionIdentity:
    shop_domain: str
    shopify_user_id: str


def verify_shopify_id_token(
    token: str | None, *, now: float | None = None
) -> ShopifySessionIdentity:
    if (
        not token
        or not token.isascii()
        or len(token) > MAX_ID_TOKEN_LENGTH
        or not settings.shopify_client_secret
        or not settings.shopify_client_id
    ):
        raise ShopifySessionTokenError
    parts = token.split(".")
    if len(parts) != 3:
        raise ShopifySessionTokenError
    try:
        header = _decode_json(parts[0])
        claims = _decode_json(parts[1])
        signature = _decode_part(parts[2])
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
        raise ShopifySessionTokenError from None
    if header.get("alg") != "HS256":
        raise ShopifySessionTokenError
    expected = hmac.new(
        settings.shopify_client_secret.get_secret_value().encode("utf-8"),
        f"{parts[0]}.{parts[1]}".encode("ascii"),
        hashlib.sha256,
    ).digest()
    if not hmac.compare_digest(signature, expected):
        raise ShopifySessionTokenError

    audience = claims.get("aud")
    if isinstance(audience, list):
        audience_matches = settings.shopify_client_id in audience
    else:
        audience_matches = audience == settings.shopify_client_id
    destination = claims.get("dest")
    issuer = claims.get("iss")
    subject = claims.get("sub")
    try:
        if not isinstance(destination, str) or not isinstance(issuer, str):
            raise ShopifySessionTokenError
        shop_domain = normalize_shop_domain(destination.removeprefix("https://"))
    except ShopifyOAuthError:
        raise ShopifySessionTokenError from None
    current = time.time() if now is None else now
    expires_at = claims.get("exp")
    not_before = claims.get("nbf", 0)
    if (
        not audience_matches
        or destination != f"https://{shop_domain}"
        or issuer != f"https://{shop_domain}/admin"
        or not isinstance(subject, str)
        or not subject.isdigit()
        or len(subject) > 100
        or not isinstance(expires_at, (int, float))
        or expires_at <= current
        or not isinstance(not_before, (int, float))
        or not_before > current
    ):
        raise ShopifySessionTokenError
    return ShopifySessionIdentity(shop_domain=shop_domain, shopify_user_id=subject)


def _decode_json(part: str) -> dict[str, object]:
    value = json.loads(_decode_part(part))
    if not isinstance(value, dict):
        raise ValueError("JWT segment must be an object")
    return value


def _decode_part(part: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))
    except (ValueError, binascii.Error) as error:
        raise ValueError("Invalid base64url JWT segment") from error
