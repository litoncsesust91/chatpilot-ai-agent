"""Add workspace-scoped Meta channel accounts and conversation routing."""

import sqlalchemy as sa

from alembic import op

revision = "0008_channel_accounts"
down_revision = "0007_workspace_tone_preset"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "channel_accounts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("external_account_id", sa.String(200), nullable=False),
        sa.Column("display_name", sa.String(200), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("access_token_encrypted", sa.String(4000)),
        sa.Column("token_expires_at", sa.DateTime(timezone=True)),
        sa.Column("connected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_received_at", sa.DateTime(timezone=True)),
        sa.Column("last_error_code", sa.String(80)),
        sa.CheckConstraint(
            "provider IN ('facebook', 'instagram', 'whatsapp')",
            name="ck_channel_accounts_provider",
        ),
        sa.CheckConstraint(
            "status IN ('connected', 'reauth_required', 'disconnected')",
            name="ck_channel_accounts_status",
        ),
        sa.UniqueConstraint(
            "workspace_id",
            "provider",
            "external_account_id",
            name="uq_channel_accounts_workspace_provider_external",
        ),
        sa.UniqueConstraint("id", "workspace_id", name="uq_channel_accounts_id_workspace"),
    )
    op.create_index("ix_channel_accounts_workspace_id", "channel_accounts", ["workspace_id"])
    with op.batch_alter_table("conversations") as batch_op:
        batch_op.add_column(sa.Column("channel_account_id", sa.String(36), nullable=True))
        batch_op.create_index(
            "ix_conversations_channel_account_id", ["channel_account_id"]
        )
        batch_op.create_foreign_key(
            "fk_conversations_channel_account_workspace",
            "channel_accounts",
            ["channel_account_id", "workspace_id"],
            ["id", "workspace_id"],
            ondelete="RESTRICT",
        )


def downgrade() -> None:
    with op.batch_alter_table("conversations") as batch_op:
        batch_op.drop_constraint("fk_conversations_channel_account_workspace", type_="foreignkey")
        batch_op.drop_index("ix_conversations_channel_account_id")
        batch_op.drop_column("channel_account_id")
    op.drop_index("ix_channel_accounts_workspace_id", table_name="channel_accounts")
    op.drop_table("channel_accounts")
