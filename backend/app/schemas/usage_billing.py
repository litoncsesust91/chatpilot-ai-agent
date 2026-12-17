from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

Plan = Literal["free", "pro"]
Meter = Literal["ai_draft", "sms", "email"]
UsageOutcome = Literal[
    "accepted", "delivered", "failed", "undelivered", "unknown", "completed"
]


class UsageRateInput(BaseModel):
    plan: Plan
    meter: Meter
    unit_price_micros: int = Field(ge=0, le=10_000_000_000)
    included_units: int = Field(ge=0, le=1_000_000_000)
    billable_outcomes: list[UsageOutcome] = Field(min_length=1, max_length=6)

    @field_validator("billable_outcomes")
    @classmethod
    def unique_outcomes(cls, value: list[UsageOutcome]) -> list[UsageOutcome]:
        if len(set(value)) != len(value):
            raise ValueError("Billable outcomes must not repeat.")
        return value


class UsageRateCardCreate(BaseModel):
    effective_month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    rates: list[UsageRateInput] = Field(min_length=6, max_length=6)

    @model_validator(mode="after")
    def all_plan_meters_once(self) -> "UsageRateCardCreate":
        combos = {(rate.plan, rate.meter) for rate in self.rates}
        expected = {
            (plan, meter)
            for plan in ("free", "pro")
            for meter in ("ai_draft", "sms", "email")
        }
        if combos != expected:
            raise ValueError("Provide exactly one rate for each plan and usage category.")
        for rate in self.rates:
            if rate.meter == "ai_draft" and rate.billable_outcomes != ["completed"]:
                raise ValueError("AI draft rates must use the completed outcome.")
            if rate.meter != "ai_draft" and "completed" in rate.billable_outcomes:
                raise ValueError("Message rates cannot use the AI draft outcome.")
        return self
