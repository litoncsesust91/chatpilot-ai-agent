from pydantic import BaseModel, Field


class ChannelConnectStart(BaseModel):
    provider: str
    authorization_url: str | None = None
    state: str
    meta_app_id: str
    graph_api_version: str
    whatsapp_config_id: str | None = None


class WhatsAppSignupComplete(BaseModel):
    state: str = Field(min_length=32, max_length=128)
    code: str = Field(min_length=1, max_length=4096)
    waba_id: str = Field(min_length=1, max_length=200)
    phone_number_id: str = Field(min_length=1, max_length=200)
    pin: str = Field(pattern=r"^\d{6}$")
    signup_event: str = Field(default="FINISH", max_length=80)
