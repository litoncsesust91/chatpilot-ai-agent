"""Add single-use OAuth state for Meta channel connections."""

import sqlalchemy as sa

from alembic import op

revision = "0009_channel_oauth_state"
down_revision = "0008_channel_accounts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "channel_oauth_states",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("state_hash", sa.String(64), nullable=False),
        sa.Column(
            "workspace_id",
            sa.String(36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.String(36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "provider IN ('facebook', 'instagram', 'whatsapp')",
            name="ck_channel_oauth_states_provider",
        ),
        sa.UniqueConstraint("state_hash", name="uq_channel_oauth_states_state_hash"),
    )
    op.create_index("ix_channel_oauth_states_workspace_id", "channel_oauth_states", ["workspace_id"])
    op.create_index("ix_channel_oauth_states_user_id", "channel_oauth_states", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_channel_oauth_states_user_id", table_name="channel_oauth_states")
    op.drop_index("ix_channel_oauth_states_workspace_id", table_name="channel_oauth_states")
    op.drop_table("channel_oauth_states")
