"""Add Shopify connections, order verification, and metered billing data."""

import sqlalchemy as sa

from alembic import op

revision = "0022_shopify_and_usage_billing"
down_revision = "0021_password_reset_tokens"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("workspaces") as batch_op:
        batch_op.add_column(
            sa.Column(
                "order_verification_method",
                sa.String(length=12),
                server_default="phone",
                nullable=False,
            )
        )
        batch_op.create_check_constraint(
            "ck_workspaces_order_verification_method",
            "order_verification_method IN ('phone', 'email')",
        )

    op.create_table(
        "shopify_connections",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("shop_domain", sa.String(length=255), nullable=False),
        sa.Column("shop_id", sa.String(length=100), nullable=True),
        sa.Column("shop_name", sa.String(length=200), nullable=True),
        sa.Column("token_encrypted", sa.String(length=4000), nullable=True),
        sa.Column("refresh_token_encrypted", sa.String(length=4000), nullable=True),
        sa.Column("token_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("refresh_token_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("token_refresh_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("connected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_error_code", sa.String(length=80), nullable=True),
        sa.CheckConstraint(
            "status IN ('connected', 'reauth_required', 'disconnected')",
            name="ck_shopify_connections_status",
        ),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id", name="uq_shopify_connections_workspace"),
    )
    op.create_index(
        "uq_shopify_connections_shop_active",
        "shopify_connections",
        ["shop_domain"],
        unique=True,
        sqlite_where=sa.text("status != 'disconnected'"),
        postgresql_where=sa.text("status != 'disconnected'"),
    )

    op.create_table(
        "shopify_oauth_states",
        sa.Column("state_hash", sa.String(length=64), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("handoff_hash", sa.String(length=64), nullable=True),
        sa.Column("handoff_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("shop_domain", sa.String(length=255), nullable=True),
        sa.Column("client", sa.String(length=8), server_default="web", nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("expires_at > created_at", name="ck_shopify_oauth_state_expiry"),
        sa.CheckConstraint(
            "client IN ('web', 'mobile')", name="ck_shopify_oauth_state_client"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("state_hash"),
        sa.UniqueConstraint("handoff_hash"),
    )
    op.create_index(
        "ix_shopify_oauth_state_expiry", "shopify_oauth_states", ["expires_at"]
    )

    op.create_table(
        "order_verification_challenges",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("connection_id", sa.String(length=36), nullable=False),
        sa.Column("conversation_id", sa.String(length=36), nullable=False),
        sa.Column("channel", sa.String(length=20), nullable=False),
        sa.Column("channel_account_id", sa.String(length=36), nullable=True),
        sa.Column("sender_external_id", sa.String(length=200), nullable=False),
        sa.Column("order_id", sa.String(length=200), nullable=False),
        sa.Column("method", sa.String(length=12), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "method IN ('phone', 'email')", name="ck_order_verification_method"
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'verified', 'failed', 'expired')",
            name="ck_order_verification_status",
        ),
        sa.CheckConstraint("attempt_count >= 0", name="ck_order_verification_attempt_count"),
        sa.ForeignKeyConstraint(
            ["connection_id"], ["shopify_connections.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id", "workspace_id"],
            ["conversations.id", "conversations.workspace_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_order_verification_scope",
        "order_verification_challenges",
        ["workspace_id", "conversation_id", "status", "expires_at"],
    )
    op.create_index(
        "uq_order_verification_pending_sender",
        "order_verification_challenges",
        ["workspace_id", "sender_external_id"],
        unique=True,
        sqlite_where=sa.text("status = 'pending'"),
        postgresql_where=sa.text("status = 'pending'"),
    )

    op.create_table(
        "message_usage_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("event_key", sa.String(length=180), nullable=False),
        sa.Column("channel", sa.String(length=12), nullable=False),
        sa.Column("purpose", sa.String(length=40), nullable=False),
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("outcome", sa.String(length=20), nullable=False),
        sa.Column("provider_message_id", sa.String(length=200), nullable=True),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("provider_cost_micros", sa.BigInteger(), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("channel IN ('sms', 'email')", name="ck_message_usage_channel"),
        sa.CheckConstraint(
            "outcome IN ('accepted', 'delivered', 'failed', 'undelivered', 'unknown')",
            name="ck_message_usage_outcome",
        ),
        sa.CheckConstraint("quantity > 0", name="ck_message_usage_quantity"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id", "event_key", name="uq_message_usage_workspace_event"),
        sa.UniqueConstraint("provider", "provider_message_id", name="uq_message_usage_provider_message"),
    )
    op.create_index(
        "ix_message_usage_workspace_time",
        "message_usage_events",
        ["workspace_id", "occurred_at"],
    )
    op.create_index(
        "ix_message_usage_filter",
        "message_usage_events",
        ["channel", "purpose", "outcome", "occurred_at"],
    )

    op.create_table(
        "usage_rate_cards",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by_user_id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("version > 0", name="ck_usage_rate_card_version"),
        sa.CheckConstraint("length(currency) = 3", name="ck_usage_rate_card_currency"),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"], ["users.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("version", name="uq_usage_rate_card_version"),
        sa.UniqueConstraint("effective_at", name="uq_usage_rate_card_effective_at"),
    )

    op.create_table(
        "usage_rates",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("rate_card_id", sa.String(length=36), nullable=False),
        sa.Column("plan", sa.String(length=20), nullable=False),
        sa.Column("meter", sa.String(length=20), nullable=False),
        sa.Column("unit_price_micros", sa.BigInteger(), nullable=False),
        sa.Column("included_units", sa.Integer(), nullable=False),
        sa.Column("billable_outcomes", sa.JSON(), nullable=False),
        sa.CheckConstraint("plan IN ('free', 'pro')", name="ck_usage_rate_plan"),
        sa.CheckConstraint("meter IN ('ai_draft', 'sms', 'email')", name="ck_usage_rate_meter"),
        sa.CheckConstraint("unit_price_micros >= 0", name="ck_usage_rate_price"),
        sa.CheckConstraint("included_units >= 0", name="ck_usage_rate_included"),
        sa.ForeignKeyConstraint(["rate_card_id"], ["usage_rate_cards.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("rate_card_id", "plan", "meter", name="uq_usage_rate_card_plan_meter"),
    )

    op.create_table(
        "billing_calculations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rate_card_id", sa.String(length=36), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("total_micros", sa.BigInteger(), nullable=False),
        sa.Column("breakdown", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["rate_card_id"], ["usage_rate_cards.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "workspace_id",
            "period_start",
            "period_end",
            "rate_card_id",
            name="uq_billing_calc_snapshot",
        ),
    )
    op.create_index(
        "ix_billing_calculation_workspace_period",
        "billing_calculations",
        ["workspace_id", "period_start"],
    )


def downgrade() -> None:
    op.drop_index("ix_billing_calculation_workspace_period", table_name="billing_calculations")
    op.drop_table("billing_calculations")
    op.drop_table("usage_rates")
    op.drop_table("usage_rate_cards")
    op.drop_index("ix_message_usage_filter", table_name="message_usage_events")
    op.drop_index("ix_message_usage_workspace_time", table_name="message_usage_events")
    op.drop_table("message_usage_events")
    op.drop_index("ix_order_verification_scope", table_name="order_verification_challenges")
    op.drop_index(
        "uq_order_verification_pending_sender", table_name="order_verification_challenges"
    )
    op.drop_table("order_verification_challenges")
    op.drop_index("ix_shopify_oauth_state_expiry", table_name="shopify_oauth_states")
    op.drop_table("shopify_oauth_states")
    op.drop_index("uq_shopify_connections_shop_active", table_name="shopify_connections")
    op.drop_table("shopify_connections")
    with op.batch_alter_table("workspaces") as batch_op:
        batch_op.drop_constraint("ck_workspaces_order_verification_method", type_="check")
        batch_op.drop_column("order_verification_method")
