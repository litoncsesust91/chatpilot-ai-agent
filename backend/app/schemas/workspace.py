from typing import Literal

from pydantic import BaseModel, Field, field_validator

TonePreset = Literal["professional", "friendly", "concise"]
OrderVerificationMethod = Literal["phone", "email"]


class WorkspaceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    tone_preset: TonePreset | None = None
    order_verification_method: OrderVerificationMethod | None = None
    auto_ack_use_defaults: bool | None = None
    auto_ack_enabled: bool | None = None
    auto_ack_delay_seconds: int | None = Field(default=None, ge=15, le=86_400)
    auto_ack_message: str | None = Field(default=None, min_length=1, max_length=1000)

    @field_validator("auto_ack_message")
    @classmethod
    def validate_auto_ack_message(cls, value: str | None) -> str | None:
        if value is None:
            return value
        normalized = value.strip()
        if not normalized or len(normalized.encode("utf-8")) > 1000:
            raise ValueError("Acknowledgment message must be 1–1,000 UTF-8 bytes.")
        return normalized
