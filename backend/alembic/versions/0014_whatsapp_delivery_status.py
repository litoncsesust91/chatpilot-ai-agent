"""Track WhatsApp delivery failures from status webhooks."""

import sqlalchemy as sa

from alembic import op

revision = "0014_whatsapp_delivery_status"
down_revision = "0013_facebook_page_selection"
branch_labels = None
depends_on = None


def upgrade() -> None:
    duplicate = op.get_bind().execute(
        sa.text(
            "SELECT 1 FROM channel_accounts WHERE status != 'disconnected' "
            "GROUP BY provider, external_account_id HAVING COUNT(*) > 1 LIMIT 1"
        )
    ).first()
    if duplicate:
        raise RuntimeError(
            "Disconnect duplicate active Meta accounts across workspaces before upgrading."
        )
    op.create_index(
        "uq_channel_accounts_provider_external_active",
        "channel_accounts",
        ["provider", "external_account_id"],
        unique=True,
        sqlite_where=sa.text("status != 'disconnected'"),
        postgresql_where=sa.text("status != 'disconnected'"),
    )
    op.create_table(
        "channel_delivery_failures",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("channel_account_id", sa.String(length=36), nullable=False),
        sa.Column("external_message_id", sa.String(length=998), nullable=False),
        sa.Column("error_code", sa.String(length=80), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["channel_account_id"], ["channel_accounts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "channel_account_id",
            "external_message_id",
            name="uq_channel_delivery_failure_account_message",
        ),
    )
    op.create_index(
        op.f("ix_channel_delivery_failures_channel_account_id"),
        "channel_delivery_failures",
        ["channel_account_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_channel_delivery_failures_channel_account_id"),
        table_name="channel_delivery_failures",
    )
    op.drop_table("channel_delivery_failures")
    op.drop_index(
        "uq_channel_accounts_provider_external_active", table_name="channel_accounts"
    )
