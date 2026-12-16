"""Add indexes for the paginated inbox query paths."""

from alembic import op

revision = "0018_inbox_query_indexes"
down_revision = "0017_meta_click_to_message_window"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_conversations_workspace_status_updated",
        "conversations",
        ["workspace_id", "status", "updated_at", "id"],
    )
    op.create_index(
        "ix_conversations_workspace_channel_updated",
        "conversations",
        ["workspace_id", "channel", "status", "updated_at", "id"],
    )
    op.drop_index("ix_messages_workspace_conversation", table_name="messages")
    op.create_index(
        "ix_messages_workspace_conversation_latest",
        "messages",
        ["workspace_id", "conversation_id", "created_at", "id"],
    )


def downgrade() -> None:
    op.drop_index("ix_messages_workspace_conversation_latest", table_name="messages")
    op.create_index(
        "ix_messages_workspace_conversation",
        "messages",
        ["workspace_id", "conversation_id"],
    )
    op.drop_index("ix_conversations_workspace_channel_updated", table_name="conversations")
    op.drop_index("ix_conversations_workspace_status_updated", table_name="conversations")
