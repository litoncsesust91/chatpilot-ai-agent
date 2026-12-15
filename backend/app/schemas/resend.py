from pydantic import BaseModel, ConfigDict, Field


class ResendReceivedData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    email_id: str = Field(min_length=1, max_length=120)


class ResendWebhookEvent(BaseModel):
    model_config = ConfigDict(extra="ignore")

    type: str = Field(max_length=80)
    data: ResendReceivedData
