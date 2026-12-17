from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class MessageUsageEvent(Base):
    """One outbound message attempt, without its body or recipient address."""

    __tablename__ = "message_usage_events"
    __table_args__ = (
        CheckConstraint("channel IN ('sms', 'email')", name="ck_message_usage_channel"),
        CheckConstraint(
            "outcome IN ('accepted', 'delivered', 'failed', 'undelivered', 'unknown')",
            name="ck_message_usage_outcome",
        ),
        CheckConstraint("quantity > 0", name="ck_message_usage_quantity"),
        UniqueConstraint("workspace_id", "event_key", name="uq_message_usage_workspace_event"),
        UniqueConstraint(
            "provider", "provider_message_id", name="uq_message_usage_provider_message"
        ),
        Index("ix_message_usage_workspace_time", "workspace_id", "occurred_at"),
        Index("ix_message_usage_filter", "channel", "purpose", "outcome", "occurred_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    event_key: Mapped[str] = mapped_column(String(180), nullable=False)
    channel: Mapped[str] = mapped_column(String(12), nullable=False)
    purpose: Mapped[str] = mapped_column(String(40), nullable=False)
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    outcome: Mapped[str] = mapped_column(String(20), nullable=False)
    provider_message_id: Mapped[str | None] = mapped_column(String(200))
    quantity: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    provider_cost_micros: Mapped[int | None] = mapped_column(BigInteger)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class UsageRateCard(Base):
    """An immutable version of application-owner configured usage rates."""

    __tablename__ = "usage_rate_cards"
    __table_args__ = (
        CheckConstraint("version > 0", name="ck_usage_rate_card_version"),
        CheckConstraint("length(currency) = 3", name="ck_usage_rate_card_currency"),
        UniqueConstraint("version", name="uq_usage_rate_card_version"),
        UniqueConstraint("effective_at", name="uq_usage_rate_card_effective_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="USD", nullable=False)
    effective_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class UsageRate(Base):
    __tablename__ = "usage_rates"
    __table_args__ = (
        CheckConstraint("plan IN ('free', 'pro')", name="ck_usage_rate_plan"),
        CheckConstraint("meter IN ('ai_draft', 'sms', 'email')", name="ck_usage_rate_meter"),
        CheckConstraint("unit_price_micros >= 0", name="ck_usage_rate_price"),
        CheckConstraint("included_units >= 0", name="ck_usage_rate_included"),
        UniqueConstraint("rate_card_id", "plan", "meter", name="uq_usage_rate_card_plan_meter"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    rate_card_id: Mapped[str] = mapped_column(
        ForeignKey("usage_rate_cards.id", ondelete="CASCADE"), nullable=False
    )
    plan: Mapped[str] = mapped_column(String(20), nullable=False)
    meter: Mapped[str] = mapped_column(String(20), nullable=False)
    unit_price_micros: Mapped[int] = mapped_column(BigInteger, nullable=False)
    included_units: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    billable_outcomes: Mapped[list[str]] = mapped_column(JSON, nullable=False)


class BillingCalculation(Base):
    """Shared calculation snapshot refreshed from a versioned rate card and ledger."""

    __tablename__ = "billing_calculations"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "period_start",
            "period_end",
            "rate_card_id",
            name="uq_billing_calc_snapshot",
        ),
        Index("ix_billing_calculation_workspace_period", "workspace_id", "period_start"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    rate_card_id: Mapped[str] = mapped_column(
        ForeignKey("usage_rate_cards.id", ondelete="RESTRICT"), nullable=False
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    total_micros: Mapped[int] = mapped_column(BigInteger, nullable=False)
    breakdown: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
