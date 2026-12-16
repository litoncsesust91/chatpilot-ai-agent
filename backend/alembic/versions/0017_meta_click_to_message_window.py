"""Track Meta click-to-message ad reply windows."""

import sqlalchemy as sa
from alembic import op

revision = "0017_meta_click_to_message_window"
down_revision = "0016_human_reply_idempotency"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "conversations",
        sa.Column("meta_click_to_message_started_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("conversations", "meta_click_to_message_started_at")
