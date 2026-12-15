from pydantic import BaseModel, EmailStr


class EmailChannelStatus(BaseModel):
    connected: bool
    inbound_address: EmailStr | None
    provider_ready: bool
    last_received_at: str | None = None
