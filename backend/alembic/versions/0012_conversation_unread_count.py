"""Track unread customer messages in the shared inbox."""

import sqlalchemy as sa

from alembic import op

revision = "0012_conversation_unread_count"
down_revision = "0011_channel_parent_account"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("conversations") as batch_op:
        batch_op.add_column(
            sa.Column("unread_count", sa.Integer(), server_default="0", nullable=False)
        )


def downgrade() -> None:
    with op.batch_alter_table("conversations") as batch_op:
        batch_op.drop_column("unread_count")
