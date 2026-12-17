from datetime import UTC, datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class PlatformAutoAckSettings(Base):
    """Application-owner defaults inherited by workspaces that opt in."""

    __tablename__ = "platform_auto_ack_settings"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_platform_auto_ack_singleton"),
        CheckConstraint(
            "auto_ack_delay_seconds BETWEEN 15 AND 86400",
            name="ck_platform_auto_ack_delay",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    auto_ack_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    auto_ack_delay_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    auto_ack_message: Mapped[str] = mapped_column(Text, nullable=False)
    updated_by_user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
