from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ConversationCreate(BaseModel):
    customer_name: str = Field(min_length=1, max_length=160)
    subject: str = Field(min_length=1, max_length=300)
    first_message: str = Field(min_length=1, max_length=20_000)


class ConversationUpdate(BaseModel):
    status: str = Field(pattern="^(open|closed)$")


class HumanMessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=20_000)

    @field_validator("content")
    @classmethod
    def require_nonblank_content(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Reply cannot be blank.")
        return normalized


class DraftUpdate(BaseModel):
    content: str = Field(min_length=1, max_length=8_000)


class DraftFeedback(BaseModel):
    value: str = Field(pattern="^(helpful|not_helpful)$")


class DraftResultResponse(BaseModel):
    ai_run_id: str
    status: str
    escalated: bool
    reason: str | None = None
    draft: "MessageResponse | None" = None


class MessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    conversation_id: str
    role: str
    content: str
    status: str
    is_automatic_ack: bool = False
    delivery_error_code: str | None = None
    citations: list[dict[str, str]] = Field(default_factory=list)
    created_at: datetime


class ConversationSummary(BaseModel):
    id: str
    customer_name: str
    subject: str
    status: str
    channel: str
    channel_account_id: str | None = None
    channel_account_name: str | None = None
    created_at: datetime
    latest_message: str | None = None
    unread_count: int = 0


class ConversationPage(BaseModel):
    items: list[ConversationSummary]
    total: int
    unread_total: int
    page: int
    page_size: int


class ConversationDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    customer_name: str
    customer_email: str | None
    channel: str
    channel_account_id: str | None = None
    channel_account_name: str | None = None
    subject: str
    status: str
    unread_count: int = 0
    created_at: datetime
    messages: list[MessageResponse]
