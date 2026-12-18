"""Keep Shopify order-to-conversation links for privacy requests."""

import sqlalchemy as sa

from alembic import op

revision = "0025_shopify_order_conversations"
down_revision = "0024_shopify_privacy_compliance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "shopify_order_conversations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("connection_id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("conversation_id", sa.String(length=36), nullable=False),
        sa.Column("order_id", sa.String(length=200), nullable=False),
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
            "order_id",
            "conversation_id",
            name="uq_shopify_order_conversation",
        ),
    )
    op.create_index(
        "ix_shopify_order_conversations_order",
        "shopify_order_conversations",
        ["connection_id", "order_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_shopify_order_conversations_order", table_name="shopify_order_conversations"
    )
    op.drop_table("shopify_order_conversations")
