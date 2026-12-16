"""Allow Facebook Pages to wait for owner selection."""

import sqlalchemy as sa

from alembic import op

revision = "0013_facebook_page_selection"
down_revision = "0012_conversation_unread_count"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("channel_accounts") as batch_op:
        batch_op.drop_constraint("ck_channel_accounts_status", type_="check")
        batch_op.create_check_constraint(
            "ck_channel_accounts_status",
            "status IN ('connected', 'reauth_required', 'disconnected', "
            "'pending_selection', 'connecting')",
        )


def downgrade() -> None:
    with op.batch_alter_table("channel_accounts") as batch_op:
        batch_op.drop_constraint("ck_channel_accounts_status", type_="check")
        batch_op.create_check_constraint(
            "ck_channel_accounts_status",
            "status IN ('connected', 'reauth_required', 'disconnected')",
        )
