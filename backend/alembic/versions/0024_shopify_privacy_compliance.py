"""Track verified Shopify customer conversations for privacy requests."""

import sqlalchemy as sa

from alembic import op

revision = "0024_shopify_privacy_compliance"
down_revision = "0023_platform_auto_ack_settings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("shopify_oauth_states") as batch_op:
        batch_op.alter_column("workspace_id", existing_type=sa.String(length=36), nullable=True)
        batch_op.alter_column("user_id", existing_type=sa.String(length=36), nullable=True)
        batch_op.create_check_constraint(
            "ck_shopify_oauth_state_initiator",
            "(workspace_id IS NULL AND user_id IS NULL) OR "
            "(workspace_id IS NOT NULL AND user_id IS NOT NULL)",
        )
    with op.batch_alter_table("shopify_connections") as batch_op:
        batch_op.create_unique_constraint(
            "uq_shopify_connection_workspace", ["id", "workspace_id"]
        )
    with op.batch_alter_table("order_verification_challenges") as batch_op:
        batch_op.add_column(
            sa.Column("shopify_customer_id_hash", sa.String(length=64), nullable=True)
        )

    op.create_table(
        "shopify_customer_conversations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("connection_id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("conversation_id", sa.String(length=36), nullable=False),
        sa.Column("shopify_customer_id_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["conversation_id", "workspace_id"],
            ["conversations.id", "conversations.workspace_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["connection_id", "workspace_id"],
            ["shopify_connections.id", "shopify_connections.workspace_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "connection_id",
            "shopify_customer_id_hash",
            "conversation_id",
            name="uq_shopify_customer_conversation",
        ),
    )
    op.create_index(
        "ix_shopify_customer_conversations_customer",
        "shopify_customer_conversations",
        ["connection_id", "shopify_customer_id_hash"],
    )

    op.create_table(
        "shopify_pending_installations",
        sa.Column("claim_hash", sa.String(length=64), nullable=False),
        sa.Column("shop_domain", sa.String(length=255), nullable=False),
        sa.Column("shop_id", sa.String(length=100), nullable=True),
        sa.Column("shop_name", sa.String(length=200), nullable=True),
        sa.Column("token_encrypted", sa.String(length=4000), nullable=False),
        sa.Column("refresh_token_encrypted", sa.String(length=4000), nullable=False),
        sa.Column("token_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("refresh_token_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("expires_at > created_at", name="ck_shopify_pending_install_expiry"),
        sa.PrimaryKeyConstraint("claim_hash"),
        sa.UniqueConstraint("shop_domain", name="uq_shopify_pending_install_shop"),
    )
    op.create_index(
        "ix_shopify_pending_install_expiry",
        "shopify_pending_installations",
        ["expires_at"],
    )

    op.create_table(
        "shopify_privacy_requests",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("connection_id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("shopify_request_id", sa.String(length=120), nullable=False),
        sa.Column("customer_id_encrypted", sa.Text(), nullable=False),
        sa.Column("order_ids_encrypted", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'completed')", name="ck_shopify_privacy_request_status"
        ),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["connection_id", "workspace_id"],
            ["shopify_connections.id", "shopify_connections.workspace_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "connection_id", "shopify_request_id", name="uq_shopify_privacy_request"
        ),
    )
    op.create_index(
        "ix_shopify_privacy_requests_workspace",
        "shopify_privacy_requests",
        ["workspace_id", "status", "received_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_shopify_pending_install_expiry", table_name="shopify_pending_installations"
    )
    op.drop_table("shopify_pending_installations")
    op.drop_index(
        "ix_shopify_privacy_requests_workspace", table_name="shopify_privacy_requests"
    )
    op.drop_table("shopify_privacy_requests")
    op.drop_index(
        "ix_shopify_customer_conversations_customer",
        table_name="shopify_customer_conversations",
    )
    op.drop_table("shopify_customer_conversations")
    with op.batch_alter_table("order_verification_challenges") as batch_op:
        batch_op.drop_column("shopify_customer_id_hash")
    with op.batch_alter_table("shopify_connections") as batch_op:
        batch_op.drop_constraint("uq_shopify_connection_workspace", type_="unique")
    with op.batch_alter_table("shopify_oauth_states") as batch_op:
        batch_op.drop_constraint("ck_shopify_oauth_state_initiator", type_="check")
        batch_op.alter_column("workspace_id", existing_type=sa.String(length=36), nullable=False)
        batch_op.alter_column("user_id", existing_type=sa.String(length=36), nullable=False)
