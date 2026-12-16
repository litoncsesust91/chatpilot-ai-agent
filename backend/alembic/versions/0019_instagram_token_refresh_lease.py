"""Add a lease for concurrent-safe Instagram token refresh jobs."""

import sqlalchemy as sa

from alembic import op

revision = "0019_instagram_token_refresh_lease"
down_revision = "0018_inbox_query_indexes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "channel_accounts",
        sa.Column("token_refresh_started_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("channel_accounts", "token_refresh_started_at")
