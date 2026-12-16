"""Make human reply submissions idempotent per workspace."""

import sqlalchemy as sa
from alembic import op

revision = "0016_human_reply_idempotency"
down_revision = "0015_message_search_index"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("messages", sa.Column("idempotency_key", sa.String(length=128), nullable=True))
    op.create_index(
        "uq_messages_workspace_idempotency_key",
        "messages",
        ["workspace_id", "idempotency_key"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_messages_workspace_idempotency_key", table_name="messages")
    op.drop_column("messages", "idempotency_key")
