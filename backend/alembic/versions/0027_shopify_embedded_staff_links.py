"""Link authenticated Shopify staff to ChatPilot workspace memberships."""

import sqlalchemy as sa

from alembic import op

revision = "0027_shopify_embedded_staff_links"
down_revision = "0026_shopify_connection_history"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "shopify_staff_links",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("connection_id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("shopify_user_id", sa.String(length=100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["connection_id", "workspace_id"],
            ["shopify_connections.id", "shopify_connections.workspace_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id", "workspace_id"],
            ["memberships.user_id", "memberships.workspace_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "connection_id", "shopify_user_id", name="uq_shopify_staff_link_shopify_user"
        ),
    )
    op.create_index(
        "ix_shopify_staff_links_user", "shopify_staff_links", ["user_id", "workspace_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_shopify_staff_links_user", table_name="shopify_staff_links")
    op.drop_table("shopify_staff_links")
