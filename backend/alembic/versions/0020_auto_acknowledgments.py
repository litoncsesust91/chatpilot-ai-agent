"""Add configurable delayed automatic acknowledgments."""

import sqlalchemy as sa

from alembic import op

revision = "0020_auto_acknowledgments"
down_revision = "0019_instagram_token_refresh_lease"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("workspaces") as batch_op:
        batch_op.add_column(sa.Column("auto_ack_enabled", sa.Boolean(), nullable=True))
        batch_op.add_column(sa.Column("auto_ack_delay_seconds", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("auto_ack_message", sa.Text(), nullable=True))
        batch_op.create_check_constraint(
            "ck_workspaces_auto_ack_delay",
            "auto_ack_delay_seconds IS NULL OR auto_ack_delay_seconds BETWEEN 15 AND 86400",
        )
    op.add_column(
        "messages",
        sa.Column(
            "is_automatic_ack", sa.Boolean(), server_default=sa.false(), nullable=False
        ),
    )
    op.create_table(
        "auto_acknowledgments",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("conversation_id", sa.String(length=36), nullable=False),
        sa.Column("customer_message_id", sa.String(length=36), nullable=False),
        sa.Column("response_message_id", sa.String(length=36), nullable=True),
        sa.Column("message_content", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'processing', 'sent', 'skipped', 'failed')",
            name="ck_auto_acknowledgments_status",
        ),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["conversation_id", "workspace_id"],
            ["conversations.id", "conversations.workspace_id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["customer_message_id"], ["messages.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["response_message_id"], ["messages.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("customer_message_id", name="uq_auto_ack_customer_message"),
        sa.UniqueConstraint("response_message_id", name="uq_auto_ack_response_message"),
    )
    op.create_index(
        "ix_auto_ack_status_due", "auto_acknowledgments", ["status", "due_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_auto_ack_status_due", table_name="auto_acknowledgments")
    op.drop_table("auto_acknowledgments")
    op.drop_column("messages", "is_automatic_ack")
    with op.batch_alter_table("workspaces") as batch_op:
        batch_op.drop_constraint("ck_workspaces_auto_ack_delay", type_="check")
        batch_op.drop_column("auto_ack_message")
        batch_op.drop_column("auto_ack_delay_seconds")
        batch_op.drop_column("auto_ack_enabled")
