from datetime import UTC, datetime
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
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class ShopifyConnection(Base):
    __tablename__ = "shopify_connections"
    __table_args__ = (
        CheckConstraint(
            "status IN ('connected', 'reauth_required', 'disconnected')",
            name="ck_shopify_connections_status",
        ),
        UniqueConstraint(
            "workspace_id", "shop_domain", name="uq_shopify_connections_workspace_shop"
        ),
        UniqueConstraint("id", "workspace_id", name="uq_shopify_connection_workspace"),
        Index(
            "uq_shopify_connections_workspace_active",
            "workspace_id",
            unique=True,
            sqlite_where=text("status != 'disconnected'"),
            postgresql_where=text("status != 'disconnected'"),
        ),
        Index(
            "uq_shopify_connections_shop_active",
            "shop_domain",
            unique=True,
            sqlite_where=text("status != 'disconnected'"),
            postgresql_where=text("status != 'disconnected'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    shop_domain: Mapped[str] = mapped_column(String(255), nullable=False)
    shop_id: Mapped[str | None] = mapped_column(String(100))
    shop_name: Mapped[str | None] = mapped_column(String(200))
    token_encrypted: Mapped[str | None] = mapped_column(String(4000))
    refresh_token_encrypted: Mapped[str | None] = mapped_column(String(4000))
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    refresh_token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    token_refresh_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    scopes: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="connected", nullable=False)
    connected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    last_error_code: Mapped[str | None] = mapped_column(String(80))


class ShopifyOAuthState(Base):
    __tablename__ = "shopify_oauth_states"
    __table_args__ = (
        CheckConstraint("expires_at > created_at", name="ck_shopify_oauth_state_expiry"),
        CheckConstraint("client IN ('web', 'mobile')", name="ck_shopify_oauth_state_client"),
        CheckConstraint(
            "(workspace_id IS NULL AND user_id IS NULL) OR "
            "(workspace_id IS NOT NULL AND user_id IS NOT NULL)",
            name="ck_shopify_oauth_state_initiator",
        ),
        Index("ix_shopify_oauth_state_expiry", "expires_at"),
    )

    state_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str | None] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE")
    )
    user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE")
    )
    handoff_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    handoff_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    shop_domain: Mapped[str | None] = mapped_column(String(255))
    client: Mapped[str] = mapped_column(String(8), default="web", nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class ShopifyPendingInstallation(Base):
    __tablename__ = "shopify_pending_installations"
    __table_args__ = (
        CheckConstraint("expires_at > created_at", name="ck_shopify_pending_install_expiry"),
        UniqueConstraint("shop_domain", name="uq_shopify_pending_install_shop"),
        Index("ix_shopify_pending_install_expiry", "expires_at"),
    )

    claim_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    shop_domain: Mapped[str] = mapped_column(String(255), nullable=False)
    shop_id: Mapped[str | None] = mapped_column(String(100))
    shop_name: Mapped[str | None] = mapped_column(String(200))
    token_encrypted: Mapped[str] = mapped_column(String(4000), nullable=False)
    refresh_token_encrypted: Mapped[str] = mapped_column(String(4000), nullable=False)
    token_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    refresh_token_expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    scopes: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class ShopifyStaffLink(Base):
    __tablename__ = "shopify_staff_links"
    __table_args__ = (
        ForeignKeyConstraint(
            ["connection_id", "workspace_id"],
            ["shopify_connections.id", "shopify_connections.workspace_id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["user_id", "workspace_id"],
            ["memberships.user_id", "memberships.workspace_id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "connection_id", "shopify_user_id", name="uq_shopify_staff_link_shopify_user"
        ),
        Index("ix_shopify_staff_links_user", "user_id", "workspace_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    connection_id: Mapped[str] = mapped_column(String(36), nullable=False)
    workspace_id: Mapped[str] = mapped_column(String(36), nullable=False)
    user_id: Mapped[str] = mapped_column(String(36), nullable=False)
    shopify_user_id: Mapped[str] = mapped_column(String(100), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class ShopifyCustomerConversation(Base):
    __tablename__ = "shopify_customer_conversations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["conversation_id", "workspace_id"],
            ["conversations.id", "conversations.workspace_id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["connection_id", "workspace_id"],
            ["shopify_connections.id", "shopify_connections.workspace_id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "connection_id", "shopify_customer_id_hash", "conversation_id",
            name="uq_shopify_customer_conversation",
        ),
        Index(
            "ix_shopify_customer_conversations_customer",
            "connection_id",
            "shopify_customer_id_hash",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    connection_id: Mapped[str] = mapped_column(String(36), nullable=False)
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    conversation_id: Mapped[str] = mapped_column(String(36), nullable=False)
    shopify_customer_id_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class ShopifyOrderConversation(Base):
    __tablename__ = "shopify_order_conversations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["conversation_id", "workspace_id"],
            ["conversations.id", "conversations.workspace_id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["connection_id", "workspace_id"],
            ["shopify_connections.id", "shopify_connections.workspace_id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "connection_id", "order_id", "conversation_id", name="uq_shopify_order_conversation"
        ),
        Index("ix_shopify_order_conversations_order", "connection_id", "order_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    connection_id: Mapped[str] = mapped_column(String(36), nullable=False)
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    conversation_id: Mapped[str] = mapped_column(String(36), nullable=False)
    order_id: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )


class ShopifyPrivacyRequest(Base):
    __tablename__ = "shopify_privacy_requests"
    __table_args__ = (
        UniqueConstraint(
            "connection_id", "shopify_request_id", name="uq_shopify_privacy_request"
        ),
        CheckConstraint(
            "status IN ('pending', 'completed')", name="ck_shopify_privacy_request_status"
        ),
        Index("ix_shopify_privacy_requests_workspace", "workspace_id", "status", "received_at"),
        ForeignKeyConstraint(
            ["connection_id", "workspace_id"],
            ["shopify_connections.id", "shopify_connections.workspace_id"],
            ondelete="CASCADE",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    connection_id: Mapped[str] = mapped_column(String(36), nullable=False)
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    shopify_request_id: Mapped[str] = mapped_column(String(120), nullable=False)
    customer_id_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    order_ids_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OrderVerificationChallenge(Base):
    __tablename__ = "order_verification_challenges"
    __table_args__ = (
        CheckConstraint("method IN ('phone', 'email')", name="ck_order_verification_method"),
        CheckConstraint(
            "status IN ('pending', 'verified', 'failed', 'expired')",
            name="ck_order_verification_status",
        ),
        CheckConstraint("attempt_count >= 0", name="ck_order_verification_attempt_count"),
        ForeignKeyConstraint(
            ["conversation_id", "workspace_id"],
            ["conversations.id", "conversations.workspace_id"],
            ondelete="CASCADE",
        ),
        Index(
            "ix_order_verification_scope",
            "workspace_id",
            "conversation_id",
            "status",
            "expires_at",
        ),
        Index(
            "uq_order_verification_pending_sender",
            "workspace_id",
            "sender_external_id",
            unique=True,
            sqlite_where=text("status = 'pending'"),
            postgresql_where=text("status = 'pending'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    connection_id: Mapped[str] = mapped_column(
        ForeignKey("shopify_connections.id", ondelete="CASCADE"), nullable=False
    )
    conversation_id: Mapped[str] = mapped_column(String(36), nullable=False)
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    channel_account_id: Mapped[str | None] = mapped_column(String(36))
    sender_external_id: Mapped[str] = mapped_column(String(200), nullable=False)
    order_id: Mapped[str] = mapped_column(String(200), nullable=False)
    shopify_customer_id_hash: Mapped[str | None] = mapped_column(String(64))
    method: Mapped[str] = mapped_column(String(12), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    attempt_count: Mapped[int] = mapped_column(default=0, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), nullable=False
    )
