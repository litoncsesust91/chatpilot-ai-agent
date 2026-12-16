from datetime import UTC, datetime
from typing import TYPE_CHECKING
from uuid import uuid4

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

if TYPE_CHECKING:
    from app.models.channel_account import ChannelAccount


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint("status IN ('open', 'closed')", name="ck_conversations_status"),
        UniqueConstraint("id", "workspace_id", name="uq_conversations_id_workspace"),
        Index("ix_conversations_workspace_created", "workspace_id", "created_at"),
        Index(
            "ix_conversations_workspace_status_updated",
            "workspace_id",
            "status",
            "updated_at",
            "id",
        ),
        Index(
            "ix_conversations_workspace_channel_updated",
            "workspace_id",
            "channel",
            "status",
            "updated_at",
            "id",
        ),
        Index(
            "ix_conversations_channel_customer",
            "channel_account_id",
            "customer_external_id",
        ),
        ForeignKeyConstraint(
            ["channel_account_id", "workspace_id"],
            ["channel_accounts.id", "channel_accounts.workspace_id"],
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    customer_name: Mapped[str] = mapped_column(String(160), nullable=False)
    customer_email: Mapped[str | None] = mapped_column(String(320))
    customer_external_id: Mapped[str | None] = mapped_column(String(200))
    channel: Mapped[str] = mapped_column(String(20), default="simulated", nullable=False)
    channel_account_id: Mapped[str | None] = mapped_column(String(36), index=True)
    subject: Mapped[str] = mapped_column(String(300), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="open", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
        nullable=False,
    )
    last_customer_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    meta_click_to_message_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    unread_count: Mapped[int] = mapped_column(default=0, server_default="0", nullable=False)
    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan", order_by="Message.created_at"
    )
    channel_account: Mapped["ChannelAccount | None"] = relationship()

    @property
    def channel_account_name(self) -> str | None:
        return self.channel_account.display_name if self.channel_account else None


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["conversation_id", "workspace_id"],
            ["conversations.id", "conversations.workspace_id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("role IN ('customer', 'agent', 'human')", name="ck_messages_role"),
        CheckConstraint(
            "status IN ('draft', 'queued', 'sent', 'failed')", name="ck_messages_status"
        ),
        CheckConstraint(
            "feedback IS NULL OR feedback IN ('helpful', 'not_helpful')",
            name="ck_messages_feedback",
        ),
        Index("ix_messages_workspace_created", "workspace_id", "created_at"),
        Index(
            "ix_messages_workspace_conversation_latest",
            "workspace_id",
            "conversation_id",
            "created_at",
            "id",
        ),
        Index(
            "uq_messages_workspace_idempotency_key",
            "workspace_id",
            "idempotency_key",
            unique=True,
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    conversation_id: Mapped[str] = mapped_column(String(36), nullable=False)
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="sent", nullable=False)
    external_message_id: Mapped[str | None] = mapped_column(String(998), index=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(128))
    delivery_attempts: Mapped[int] = mapped_column(default=0, nullable=False)
    delivery_error_code: Mapped[str | None] = mapped_column(String(80))
    delivery_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ai_run_id: Mapped[str | None] = mapped_column(ForeignKey("ai_runs.id", ondelete="SET NULL"))
    feedback: Mapped[str | None] = mapped_column(String(20))
    is_automatic_ack: Mapped[bool] = mapped_column(
        default=False, server_default="false", nullable=False
    )
    citations: Mapped[list[dict[str, str]]] = mapped_column(JSON, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    conversation: Mapped[Conversation] = relationship(back_populates="messages")
