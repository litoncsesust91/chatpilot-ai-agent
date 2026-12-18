from pydantic import BaseModel, HttpUrl


class CheckoutResponse(BaseModel):
    url: HttpUrl


class PortalResponse(BaseModel):
    url: HttpUrl


class BillingStatus(BaseModel):
    plan: str
    status: str
    current_period_end: str | None
    payments_enabled: bool
    shopify_public_app: bool
