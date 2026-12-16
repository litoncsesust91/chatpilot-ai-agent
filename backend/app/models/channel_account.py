from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class ChannelAccount(Base):
    """A business-owned account connected to an external messaging channel."""

    __tablename__ = "channel_accounts"
    __table_args__ = (
        CheckConstraint(
            "provider IN ('facebook', 'instagram', 'whatsapp')",
            name="ck_channel_accounts_provider",
        ),
        CheckConstraint(
            "status IN ('connected', 'reauth_required', 'disconnected', "
            "'pending_selection', 'connecting')",
            name="ck_channel_accounts_status",
        ),
        UniqueConstraint(
            "workspace_id",
            "provider",
            "external_account_id",
            name="uq_channel_accounts_workspace_provider_external",
        ),
        Index(
            "uq_channel_accounts_provider_external_active",
            "provider",
            "external_account_id",
            unique=True,
            sqlite_where=text("status != 'disconnected'"),
            postgresql_where=text("status != 'disconnected'"),
        ),
        UniqueConstraint("id", "workspace_id", name="uq_channel_accounts_id_workspace"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    external_account_id: Mapped[str] = mapped_column(String(200), nullable=False)
    parent_external_account_id: Mapped[str | None] = mapped_column(String(200))
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="connected", nullable=False)
    # OAuth credentials are stored encrypted by the connection service before persistence.
    access_token_encrypted: Mapped[str | None] = mapped_column(String(4000))
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    token_refresh_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    connected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    last_received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error_code: Mapped[str | None] = mapped_column(String(80))
