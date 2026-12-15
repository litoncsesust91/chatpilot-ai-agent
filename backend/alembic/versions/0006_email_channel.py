"""Add the provisional Resend email channel and delivery state."""

import sqlalchemy as sa

from alembic import op

revision = "0006_email_channel"
down_revision = "0005_stripe_event_ordering"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "email_channels",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("inbound_address", sa.String(320), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("connected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_received_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("inbound_address", name="uq_email_channels_inbound_address"),
        sa.CheckConstraint(
            "status IN ('connected', 'disconnected')", name="ck_email_channels_status"
        ),
    )
    op.create_index(
        "ix_email_channels_workspace_id", "email_channels", ["workspace_id"], unique=True
    )
    op.add_column("conversations", sa.Column("customer_email", sa.String(320), nullable=True))
    op.add_column(
        "conversations",
        sa.Column("channel", sa.String(20), nullable=False, server_default="simulated"),
    )
    op.add_column("messages", sa.Column("external_message_id", sa.String(998), nullable=True))
    op.add_column(
        "messages", sa.Column("delivery_attempts", sa.Integer(), nullable=False, server_default="0")
    )
    op.add_column("messages", sa.Column("delivery_error_code", sa.String(80), nullable=True))
    op.add_column("messages", sa.Column("delivery_started_at", sa.DateTime(timezone=True)))
    op.create_index("ix_messages_external_message_id", "messages", ["external_message_id"])
    with op.batch_alter_table("messages") as batch_op:
        batch_op.drop_constraint("ck_messages_status", type_="check")
        batch_op.create_check_constraint(
            "ck_messages_status", "status IN ('draft', 'queued', 'sent', 'failed')"
        )


def downgrade() -> None:
    with op.batch_alter_table("messages") as batch_op:
        batch_op.drop_constraint("ck_messages_status", type_="check")
        batch_op.create_check_constraint("ck_messages_status", "status IN ('draft', 'sent')")
    op.drop_index("ix_messages_external_message_id", table_name="messages")
    op.drop_column("messages", "delivery_error_code")
    op.drop_column("messages", "delivery_started_at")
    op.drop_column("messages", "delivery_attempts")
    op.drop_column("messages", "external_message_id")
    op.drop_column("conversations", "channel")
    op.drop_column("conversations", "customer_email")
    op.drop_index("ix_email_channels_workspace_id", table_name="email_channels")
    op.drop_table("email_channels")
