import re
from dataclasses import dataclass

import httpx
from email_validator import EmailNotValidError, validate_email

from app.config import settings
from app.services.resend_email import ResendEmailProvider, password_reset_email_ready

E164_PHONE = re.compile(r"^\+[1-9][0-9]{7,14}$")
TWILIO_SID = re.compile(r"^AC[a-fA-F0-9]{32}$")
TWILIO_MESSAGE_SID = re.compile(r"^SM[a-fA-F0-9]{32}$")


@dataclass(frozen=True)
class CodeDeliveryResult:
    provider: str
    provider_message_id: str | None


class CodeDeliveryError(Exception):
    def __init__(self, code: str, outcome: str = "failed") -> None:
        super().__init__(code)
        self.code = code
        self.outcome = outcome


def send_verification_code(
    method: str, destination: str, code: str, idempotency_key: str
) -> CodeDeliveryResult:
    if method == "email":
        return _send_email(destination, code, idempotency_key)
    if method == "phone":
        return _send_sms(destination, code)
    raise CodeDeliveryError("verification_method_unavailable")


def verification_delivery_ready(method: str, destination: str) -> bool:
    if method == "email":
        if not password_reset_email_ready():
            return False
        try:
            validate_email(destination, check_deliverability=False)
        except EmailNotValidError:
            return False
        return True
    return bool(
        method == "phone"
        and settings.sms_provider == "twilio"
        and settings.twilio_account_sid
        and settings.twilio_auth_token
        and (settings.twilio_from_number or settings.twilio_messaging_service_sid)
        and E164_PHONE.fullmatch(destination)
    )


def _send_email(destination: str, code: str, idempotency_key: str) -> CodeDeliveryResult:
    if not password_reset_email_ready():
        raise CodeDeliveryError("email_provider_not_configured")
    try:
        recipient = validate_email(destination, check_deliverability=False).normalized
    except EmailNotValidError as error:
        raise CodeDeliveryError("verification_destination_unavailable") from error
    message_id = ResendEmailProvider().send_order_verification_code(
        recipient, code, idempotency_key
    )
    return CodeDeliveryResult("resend", message_id)


def _send_sms(destination: str, code: str) -> CodeDeliveryResult:
    if settings.sms_provider != "twilio":
        raise CodeDeliveryError("sms_provider_not_configured")
    account_sid = settings.twilio_account_sid or ""
    auth_token = settings.twilio_auth_token
    if (
        not TWILIO_SID.fullmatch(account_sid)
        or auth_token is None
        or not E164_PHONE.fullmatch(destination)
    ):
        raise CodeDeliveryError("sms_provider_not_configured")
    payload = {
        "To": destination,
        "Body": (
            f"Your one-time order verification code is {code}. It expires in 10 minutes. "
            "Reply with the code in your existing support conversation. Do not share it."
        ),
    }
    if settings.twilio_messaging_service_sid:
        payload["MessagingServiceSid"] = settings.twilio_messaging_service_sid
    elif settings.twilio_from_number:
        payload["From"] = settings.twilio_from_number
    else:
        raise CodeDeliveryError("sms_provider_not_configured")
    try:
        response = httpx.post(
            f"https://api.twilio.com/2010-04-01/Accounts/{account_sid}/Messages.json",
            data=payload,
            auth=(account_sid, auth_token.get_secret_value()),
            timeout=10.0,
        )
    except (httpx.TimeoutException, httpx.NetworkError) as error:
        # Twilio may have accepted the message before the client timed out. Never retry it.
        raise CodeDeliveryError("sms_delivery_unknown", "unknown") from error
    if response.status_code >= 500 or response.status_code in {408, 425}:
        raise CodeDeliveryError("sms_delivery_unknown", "unknown")
    if response.status_code != 201:
        raise CodeDeliveryError("sms_delivery_failed")
    try:
        result = response.json()
    except ValueError as error:
        raise CodeDeliveryError("sms_delivery_unknown", "unknown") from error
    message_sid = result.get("sid") if isinstance(result, dict) else None
    if not isinstance(message_sid, str) or not TWILIO_MESSAGE_SID.fullmatch(message_sid):
        raise CodeDeliveryError("sms_delivery_unknown", "unknown")
    return CodeDeliveryResult("twilio", message_sid)
