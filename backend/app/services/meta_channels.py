import base64
import binascii
import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import httpx
from fastapi import HTTPException

from app.config import settings

GRAPH_TIMEOUT_SECONDS = 10.0
TOKEN_AAD = b"chatpilot-meta-channel-token-v1"


def verify_meta_signature(payload: bytes, signature: str | None) -> bool:
    secret = settings.meta_app_secret
    if not secret or not signature or not signature.startswith("sha256="):
        return False
    expected = hmac.new(
        secret.get_secret_value().encode("utf-8"), payload, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature[7:])


class MetaProviderError(Exception):
    def __init__(self, code: str, retryable: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable


def meta_oauth_ready() -> bool:
    configured = bool(
        settings.meta_app_id
        and settings.meta_app_secret
        and settings.meta_callback_url
        and settings.meta_token_encryption_key
    )
    if not configured:
        return False
    try:
        _encryption_key()
        _aesgcm()
    except MetaProviderError:
        return False
    return True


def require_meta_oauth() -> None:
    if not meta_oauth_ready():
        raise HTTPException(
            status_code=503,
            detail={
                "code": "meta_channels_not_configured",
                "message": "Meta channel connections are not configured yet.",
            },
        )


def require_meta_channels_ready() -> None:
    require_meta_oauth()
    if not settings.meta_webhook_verify_token:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "meta_webhook_not_configured",
                "message": "Meta webhook verification is not configured yet.",
            },
        )


def _encryption_key() -> bytes:
    if not settings.meta_token_encryption_key:
        raise MetaProviderError("token_encryption_not_configured")
    try:
        key = base64.urlsafe_b64decode(
            settings.meta_token_encryption_key.get_secret_value().encode("ascii")
        )
    except (ValueError, UnicodeEncodeError, binascii.Error) as error:
        raise MetaProviderError("token_encryption_key_invalid") from error
    if len(key) != 32:
        raise MetaProviderError("token_encryption_key_invalid")
    return key


def encrypt_access_token(token: str) -> str:
    nonce = secrets.token_bytes(12)
    ciphertext = _aesgcm()(_encryption_key()).encrypt(nonce, token.encode(), TOKEN_AAD)
    return "v1:" + base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")


def decrypt_access_token(value: str) -> str:
    if not value.startswith("v1:"):
        raise MetaProviderError("stored_token_invalid")
    try:
        payload = base64.urlsafe_b64decode(value[3:].encode("ascii"))
        decrypted: bytes = _aesgcm()(_encryption_key()).decrypt(
            payload[:12], payload[12:], TOKEN_AAD
        )
        return decrypted.decode()
    except (ValueError, UnicodeEncodeError, binascii.Error) as error:
        raise MetaProviderError("stored_token_invalid") from error
    except Exception as error:
        # Authenticated decryption failures are exposed only as a generic internal code.
        raise MetaProviderError("stored_token_invalid") from error


def _aesgcm() -> Any:
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError as error:
        raise MetaProviderError("token_encryption_unavailable") from error
    return AESGCM


def oauth_url(provider: str, state: str) -> str:
    require_meta_oauth()
    assert settings.meta_app_id and settings.meta_callback_url
    if provider == "facebook":
        query = {
            "client_id": settings.meta_app_id,
            "redirect_uri": settings.meta_callback_url,
            "state": state,
            "response_type": "code",
            "scope": "pages_show_list,pages_manage_metadata,pages_messaging",
        }
        return f"https://www.facebook.com/{settings.meta_graph_api_version}/dialog/oauth?{urlencode(query)}"
    if provider == "instagram":
        query = {
            "client_id": settings.meta_app_id,
            "redirect_uri": settings.meta_callback_url,
            "response_type": "code",
            "scope": "instagram_business_basic,instagram_business_manage_messages",
            "state": state,
        }
        return f"https://www.instagram.com/oauth/authorize?{urlencode(query)}"
    raise HTTPException(
        status_code=400,
        detail={"code": "invalid_channel_provider", "message": "Unknown Meta channel."},
    )


def exchange_oauth_code(provider: str, code: str) -> tuple[list[dict[str, str]], datetime | None]:
    require_meta_oauth()
    if provider == "facebook":
        return _exchange_facebook_code(code)
    if provider == "instagram":
        return _exchange_instagram_code(code)
    raise MetaProviderError("provider_oauth_not_supported")


def complete_whatsapp_signup(
    code: str, waba_id: str, phone_number_id: str, pin: str, *, register_phone: bool = True
) -> tuple[dict[str, str], datetime | None]:
    require_meta_oauth()
    assert settings.meta_app_id and settings.meta_app_secret
    short_token = _request_json(
        "GET",
        f"https://graph.facebook.com/{settings.meta_graph_api_version}/oauth/access_token",
        params={
            "client_id": settings.meta_app_id,
            "client_secret": settings.meta_app_secret.get_secret_value(),
            "code": code,
        },
    )
    token = short_token.get("access_token")
    if not isinstance(token, str) or not token:
        raise MetaProviderError("oauth_token_missing")
    business_token = token
    phone_list = _request_json(
        "GET",
        f"https://graph.facebook.com/{settings.meta_graph_api_version}/{waba_id}/phone_numbers",
        params={"fields": "id", "limit": "100"},
        token=business_token,
    ).get("data")
    if not isinstance(phone_list, list) or not any(
        isinstance(item, dict) and item.get("id") == phone_number_id for item in phone_list
    ):
        raise MetaProviderError("whatsapp_phone_not_in_business_account")
    phone = _request_json(
        "GET",
        f"https://graph.facebook.com/{settings.meta_graph_api_version}/{phone_number_id}",
        params={"fields": "id,display_phone_number,verified_name"},
        token=business_token,
    )
    _request_json(
        "POST",
        f"https://graph.facebook.com/{settings.meta_graph_api_version}/{waba_id}/subscribed_apps",
        params={},
        token=business_token,
    )
    if register_phone:
        _request_json(
            "POST",
            f"https://graph.facebook.com/{settings.meta_graph_api_version}/{phone_number_id}/register",
            params={},
            token=business_token,
            json_body={"messaging_product": "whatsapp", "pin": pin},
        )
    name = phone.get("verified_name") or phone.get("display_phone_number")
    phone_id = phone.get("id")
    if not isinstance(phone_id, str) or not isinstance(name, str):
        raise MetaProviderError("whatsapp_phone_unavailable")
    return (
        {"id": phone_id, "name": name, "token": business_token, "parent_id": waba_id},
        _expiry(short_token.get("expires_in")),
    )


def send_channel_text(
    provider: str,
    account_id: str,
    customer_id: str,
    text: str,
    token: str,
    *,
    human_agent_tag: bool = False,
) -> str | None:
    if provider == "facebook":
        host = "graph.facebook.com"
        payload: dict[str, object] = {
            "recipient": {"id": customer_id},
            "messaging_type": "RESPONSE",
            "message": {"text": text},
        }
    elif provider == "instagram":
        if len(text.encode("utf-8")) > 1000:
            raise MetaProviderError("instagram_message_too_long")
        host = "graph.instagram.com"
        payload = {"recipient": {"id": customer_id}, "message": {"text": text}}
    elif provider == "whatsapp":
        if len(text) > 4096:
            raise MetaProviderError("message_too_long")
        host = "graph.facebook.com"
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": customer_id,
            "type": "text",
            "text": {"preview_url": False, "body": text},
        }
    else:
        raise MetaProviderError("provider_not_supported")
    if human_agent_tag and provider in {"facebook", "instagram"}:
        payload["tag"] = "HUMAN_AGENT"
    url = f"https://{host}/{settings.meta_graph_api_version}/{account_id}/messages"
    try:
        response = httpx.post(
            url,
            json=payload,
            headers={"Authorization": f"Bearer {token}"},
            timeout=GRAPH_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        result = response.json()
    except httpx.TimeoutException as error:
        # The provider may have accepted the message before the connection timed out.
        raise MetaProviderError("delivery_unknown") from error
    except httpx.HTTPStatusError as error:
        if error.response.status_code == 429:
            raise MetaProviderError("meta_rate_limited", retryable=True) from error
        code = "delivery_unknown" if error.response.status_code >= 500 else "meta_delivery_failed"
        if _requires_meta_thread_control(error.response):
            code = "meta_thread_control_required"
        raise MetaProviderError(code) from error
    except httpx.ConnectError as error:
        raise MetaProviderError("meta_connect_failed", retryable=True) from error
    except (httpx.HTTPError, ValueError) as error:
        raise MetaProviderError("delivery_unknown") from error
    if not isinstance(result, dict) or "error" in result:
        raise MetaProviderError("meta_delivery_failed")
    messages = result.get("messages")
    if isinstance(messages, list) and messages and isinstance(messages[0], dict):
        message_id = messages[0].get("id") or messages[0].get("message_id")
        return message_id if isinstance(message_id, str) else None
    message_id = result.get("message_id")
    return message_id if isinstance(message_id, str) else None


def _requires_meta_thread_control(response: httpx.Response) -> bool:
    try:
        payload = response.json()
    except ValueError:
        return False
    provider_error = payload.get("error") if isinstance(payload, dict) else None
    if not isinstance(provider_error, dict):
        return False
    return str(provider_error.get("code")) == "100" and str(
        provider_error.get("error_subcode")
    ) == "2534037"


def unsubscribe_channel(provider: str, account_id: str, parent_id: str | None, token: str) -> None:
    """Remove this account's webhook subscription during a user initiated disconnect."""
    if provider == "facebook":
        host, target = "graph.facebook.com", account_id
    elif provider == "instagram":
        host, target = "graph.instagram.com", account_id
    elif provider == "whatsapp" and parent_id:
        host, target = "graph.facebook.com", parent_id
    else:
        raise MetaProviderError("provider_disconnect_unsupported")
    _request_json(
        "DELETE",
        f"https://{host}/{settings.meta_graph_api_version}/{target}/subscribed_apps",
        params={},
        token=token,
    )


def subscribe_facebook_page(account_id: str, token: str) -> None:
    _request_json(
        "POST",
        f"https://graph.facebook.com/{settings.meta_graph_api_version}/{account_id}/subscribed_apps",
        params={"subscribed_fields": "messages,messaging_postbacks"},
        token=token,
    )


def _exchange_facebook_code(code: str) -> tuple[list[dict[str, str]], datetime | None]:
    assert settings.meta_app_id and settings.meta_app_secret and settings.meta_callback_url
    short_token = _request_json(
        "GET",
        f"https://graph.facebook.com/{settings.meta_graph_api_version}/oauth/access_token",
        params={
            "client_id": settings.meta_app_id,
            "client_secret": settings.meta_app_secret.get_secret_value(),
            "redirect_uri": settings.meta_callback_url,
            "code": code,
        },
    )
    token = short_token.get("access_token")
    if not isinstance(token, str) or not token:
        raise MetaProviderError("oauth_token_missing")
    long_token = _request_json(
        "GET",
        f"https://graph.facebook.com/{settings.meta_graph_api_version}/oauth/access_token",
        params={
            "grant_type": "fb_exchange_token",
            "client_id": settings.meta_app_id,
            "client_secret": settings.meta_app_secret.get_secret_value(),
            "fb_exchange_token": token,
        },
    )
    user_token = long_token.get("access_token")
    if not isinstance(user_token, str) or not user_token:
        raise MetaProviderError("oauth_token_missing")
    pages = _request_json(
        "GET",
        f"https://graph.facebook.com/{settings.meta_graph_api_version}/me/accounts",
        params={"fields": "id,name,access_token", "limit": "100"},
        token=user_token,
    ).get("data")
    if not isinstance(pages, list):
        raise MetaProviderError("page_accounts_unavailable")
    accounts = [
        {"id": page["id"], "name": page["name"], "token": page["access_token"]}
        for page in pages
        if isinstance(page, dict)
        and all(
            isinstance(page.get(key), str) and page[key] for key in ("id", "name", "access_token")
        )
    ]
    if not accounts:
        raise MetaProviderError("no_messenger_pages_found")
    expiry = _expiry(long_token.get("expires_in"))
    return accounts, expiry


def _exchange_instagram_code(code: str) -> tuple[list[dict[str, str]], datetime | None]:
    assert settings.meta_app_id and settings.meta_app_secret and settings.meta_callback_url
    try:
        response = httpx.post(
            "https://api.instagram.com/oauth/access_token",
            data={
                "client_id": settings.meta_app_id,
                "client_secret": settings.meta_app_secret.get_secret_value(),
                "grant_type": "authorization_code",
                "redirect_uri": settings.meta_callback_url,
                "code": code,
            },
            timeout=GRAPH_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        short_token = response.json()
    except (httpx.HTTPError, ValueError) as error:
        raise MetaProviderError(
            "instagram_oauth_failed", isinstance(error, httpx.TimeoutException)
        ) from error
    token = short_token.get("access_token") if isinstance(short_token, dict) else None
    if not isinstance(token, str) or not token:
        raise MetaProviderError("oauth_token_missing")
    long_token = _request_json(
        "GET",
        "https://graph.instagram.com/access_token",
        params={
            "grant_type": "ig_exchange_token",
            "client_secret": settings.meta_app_secret.get_secret_value(),
            "access_token": token,
        },
    )
    long_access_token = long_token.get("access_token")
    if not isinstance(long_access_token, str) or not long_access_token:
        raise MetaProviderError("oauth_token_missing")
    profile = _request_json(
        "GET",
        "https://graph.instagram.com/me",
        params={"fields": "user_id,username"},
        token=long_access_token,
    )
    account_id = profile.get("user_id") or profile.get("id")
    username = profile.get("username")
    if not isinstance(account_id, str) or not isinstance(username, str):
        raise MetaProviderError("instagram_profile_unavailable")
    _request_json(
        "POST",
        f"https://graph.instagram.com/{settings.meta_graph_api_version}/me/subscribed_apps",
        params={"subscribed_fields": "messages,messaging_postbacks"},
        token=long_access_token,
    )
    return [{"id": account_id, "name": username, "token": long_access_token}], _expiry(
        long_token.get("expires_in")
    )


def refresh_instagram_access_token(token: str) -> tuple[str, datetime]:
    """Refresh an unexpired Instagram Login token before its 60-day expiry."""
    refreshed = _request_json(
        "GET",
        "https://graph.instagram.com/refresh_access_token",
        params={"grant_type": "ig_refresh_token", "access_token": token},
    )
    access_token = refreshed.get("access_token")
    expires_at = _expiry(refreshed.get("expires_in"))
    if not isinstance(access_token, str) or not access_token or expires_at is None:
        raise MetaProviderError("instagram_token_refresh_invalid")
    return access_token, expires_at


def _request_json(
    method: str,
    url: str,
    *,
    params: dict[str, str],
    token: str | None = None,
    json_body: dict[str, str] | None = None,
) -> dict[str, object]:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        response = httpx.request(
            method,
            url,
            params=params,
            headers=headers,
            json=json_body,
            timeout=GRAPH_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        value = response.json()
    except httpx.TimeoutException as error:
        raise MetaProviderError("meta_timeout", retryable=True) from error
    except (httpx.HTTPError, ValueError) as error:
        raise MetaProviderError("meta_request_failed") from error
    if not isinstance(value, dict):
        raise MetaProviderError("meta_response_invalid")
    if "error" in value:
        raise MetaProviderError("meta_request_rejected")
    return value


def _expiry(value: object) -> datetime | None:
    if isinstance(value, int) and 0 < value < 10 * 365 * 24 * 60 * 60:
        return datetime.now(UTC) + timedelta(seconds=value)
    return None
