"""Allow workspace store changes while retaining per-store privacy records."""

import sqlalchemy as sa

from alembic import op

revision = "0026_shopify_connection_history"
down_revision = "0025_shopify_order_conversations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index("uq_shopify_connections_shop_active", table_name="shopify_connections")
    with op.batch_alter_table("shopify_connections") as batch_op:
        batch_op.drop_constraint("uq_shopify_connections_workspace", type_="unique")
        batch_op.create_unique_constraint(
            "uq_shopify_connections_workspace_shop", ["workspace_id", "shop_domain"]
        )
    op.create_index(
        "uq_shopify_connections_shop_active",
        "shopify_connections",
        ["shop_domain"],
        unique=True,
        sqlite_where=sa.text("status != 'disconnected'"),
        postgresql_where=sa.text("status != 'disconnected'"),
    )
    op.create_index(
        "uq_shopify_connections_workspace_active",
        "shopify_connections",
        ["workspace_id"],
        unique=True,
        sqlite_where=sa.text("status != 'disconnected'"),
        postgresql_where=sa.text("status != 'disconnected'"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_shopify_connections_workspace_active", table_name="shopify_connections"
    )
    with op.batch_alter_table("shopify_connections") as batch_op:
        batch_op.drop_constraint("uq_shopify_connections_workspace_shop", type_="unique")
        batch_op.create_unique_constraint(
            "uq_shopify_connections_workspace", ["workspace_id"]
        )
