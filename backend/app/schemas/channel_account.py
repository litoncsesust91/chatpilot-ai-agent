from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ChannelAccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    provider: str
    external_account_id: str
    display_name: str
    status: str
    connected_at: datetime
    last_received_at: datetime | None = None
    last_error_code: str | None = None


class ChannelAccountList(BaseModel):
    items: list[ChannelAccountResponse]
    meta_channels_ready: bool
    meta_webhook_ready: bool
    whatsapp_signup_ready: bool
