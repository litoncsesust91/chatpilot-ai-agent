"""Add application-owner managed automatic acknowledgment defaults."""

import sqlalchemy as sa

from alembic import op

revision = "0023_platform_auto_ack_settings"
down_revision = "0022_shopify_and_usage_billing"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "platform_auto_ack_settings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("auto_ack_enabled", sa.Boolean(), nullable=False),
        sa.Column("auto_ack_delay_seconds", sa.Integer(), nullable=False),
        sa.Column("auto_ack_message", sa.Text(), nullable=False),
        sa.Column("updated_by_user_id", sa.String(length=36), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("id = 1", name="ck_platform_auto_ack_singleton"),
        sa.CheckConstraint(
            "auto_ack_delay_seconds BETWEEN 15 AND 86400",
            name="ck_platform_auto_ack_delay",
        ),
        sa.ForeignKeyConstraint(["updated_by_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("platform_auto_ack_settings")
