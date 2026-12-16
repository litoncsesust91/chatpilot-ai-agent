"""Store parent business account identifiers for channel cleanup."""

import sqlalchemy as sa

from alembic import op

revision = "0011_channel_parent_account"
down_revision = "0010_channel_message_routing"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("channel_accounts") as batch_op:
        batch_op.add_column(sa.Column("parent_external_account_id", sa.String(200)))


def downgrade() -> None:
    with op.batch_alter_table("channel_accounts") as batch_op:
        batch_op.drop_column("parent_external_account_id")
