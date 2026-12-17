from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

if TYPE_CHECKING:
    from app.models.membership import Membership
    from app.models.subscription import Subscription


class Workspace(Base):
    __tablename__ = "workspaces"
    __table_args__ = (
        CheckConstraint(
            "tone_preset IN ('professional', 'friendly', 'concise')",
            name="ck_workspaces_tone_preset",
        ),
        CheckConstraint(
            "auto_ack_delay_seconds IS NULL OR auto_ack_delay_seconds BETWEEN 15 AND 86400",
            name="ck_workspaces_auto_ack_delay",
        ),
        CheckConstraint(
            "order_verification_method IN ('phone', 'email')",
            name="ck_workspaces_order_verification_method",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    slug: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    tone_preset: Mapped[str] = mapped_column(
        String(20), default="professional", server_default="professional", nullable=False
    )
    order_verification_method: Mapped[str] = mapped_column(
        String(12), default="phone", server_default="phone", nullable=False
    )
    auto_ack_enabled: Mapped[bool | None] = mapped_column(Boolean)
    auto_ack_delay_seconds: Mapped[int | None] = mapped_column()
    auto_ack_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    memberships: Mapped[list["Membership"]] = relationship(
        back_populates="workspace", cascade="all, delete-orphan"
    )
    subscription: Mapped["Subscription | None"] = relationship(
        back_populates="workspace", cascade="all, delete-orphan", uselist=False
    )
