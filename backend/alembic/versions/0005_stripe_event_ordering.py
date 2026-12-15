"""Track Stripe event order for subscription entitlement updates."""

import sqlalchemy as sa

from alembic import op

revision = "0005_stripe_event_ordering"
down_revision = "0004_agent_usage_billing"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "subscriptions",
        sa.Column("stripe_event_created", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("subscriptions", "stripe_event_created")
