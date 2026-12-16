"""Add channel customer routing and webhook idempotency."""

import sqlalchemy as sa

from alembic import op

revision = "0010_channel_message_routing"
down_revision = "0009_channel_oauth_state"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("conversations") as batch_op:
        batch_op.add_column(sa.Column("customer_external_id", sa.String(200)))
        batch_op.add_column(sa.Column("last_customer_message_at", sa.DateTime(timezone=True)))
        batch_op.create_index(
            "ix_conversations_channel_customer",
            ["channel_account_id", "customer_external_id"],
        )
    op.create_table(
        "channel_webhook_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "channel_account_id",
            sa.String(36),
            sa.ForeignKey("channel_accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("external_message_id", sa.String(998), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "channel_account_id",
            "external_message_id",
            name="uq_channel_webhook_account_message",
        ),
    )
    op.create_index(
        "ix_channel_webhook_events_channel_account_id",
        "channel_webhook_events",
        ["channel_account_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_channel_webhook_events_channel_account_id", table_name="channel_webhook_events"
    )
    op.drop_table("channel_webhook_events")
    with op.batch_alter_table("conversations") as batch_op:
        batch_op.drop_index("ix_conversations_channel_customer")
        batch_op.drop_column("last_customer_message_at")
        batch_op.drop_column("customer_external_id")
