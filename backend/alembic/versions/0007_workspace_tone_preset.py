"""Add a validated workspace tone preset."""

import sqlalchemy as sa

from alembic import op

revision = "0007_workspace_tone_preset"
down_revision = "0006_email_channel"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("workspaces") as batch_op:
        batch_op.add_column(
            sa.Column("tone_preset", sa.String(20), server_default="professional", nullable=False)
        )
        batch_op.create_check_constraint(
            "ck_workspaces_tone_preset",
            "tone_preset IN ('professional', 'friendly', 'concise')",
        )


def downgrade() -> None:
    with op.batch_alter_table("workspaces") as batch_op:
        batch_op.drop_constraint("ck_workspaces_tone_preset", type_="check")
        batch_op.drop_column("tone_preset")
