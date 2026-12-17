from pydantic import BaseModel, Field, field_validator


class PlatformAutoAckSettingsUpdate(BaseModel):
    auto_ack_enabled: bool
    auto_ack_delay_seconds: int = Field(ge=15, le=86_400)
    auto_ack_message: str = Field(min_length=1, max_length=1000)

    @field_validator("auto_ack_message")
    @classmethod
    def validate_message(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized or len(normalized.encode("utf-8")) > 1000:
            raise ValueError("Acknowledgment message must be 1,000 UTF-8 bytes or fewer.")
        return normalized
