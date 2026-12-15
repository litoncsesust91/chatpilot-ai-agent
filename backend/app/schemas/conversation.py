from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ConversationCreate(BaseModel):
    customer_name: str = Field(min_length=1, max_length=160)
    subject: str = Field(min_length=1, max_length=300)
    first_message: str = Field(min_length=1, max_length=20_000)


class ConversationUpdate(BaseModel):
    status: str = Field(pattern="^(open|closed)$")


class HumanMessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=20_000)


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
    delivery_error_code: str | None = None
    citations: list[dict[str, str]] = Field(default_factory=list)
    created_at: datetime


class ConversationSummary(BaseModel):
    id: str
    customer_name: str
    subject: str
    status: str
    channel: str
    created_at: datetime
    latest_message: str | None = None


class ConversationPage(BaseModel):
    items: list[ConversationSummary]
    total: int
    page: int
    page_size: int


class ConversationDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    customer_name: str
    customer_email: str | None
    channel: str
    subject: str
    status: str
    created_at: datetime
    messages: list[MessageResponse]
