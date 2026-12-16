"""Index tenant-scoped message history search by conversation."""

from alembic import op

revision = "0015_message_search_index"
down_revision = "0014_whatsapp_delivery_status"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_messages_workspace_conversation",
        "messages",
        ["workspace_id", "conversation_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_messages_workspace_conversation", table_name="messages")
