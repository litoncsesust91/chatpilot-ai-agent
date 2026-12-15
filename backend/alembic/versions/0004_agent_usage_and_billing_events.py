"""Add AI runs, usage reservations, and webhook idempotency records."""

import sqlalchemy as sa

from alembic import op

revision = "0004_agent_usage_billing"
down_revision = "0003_faqs_and_inbox"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("subscriptions", sa.Column("current_period_start", sa.DateTime(timezone=True)))
    op.create_table(
        "usage_counters",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("drafts_used", sa.Integer(), nullable=False),
        sa.Column("drafts_reserved", sa.Integer(), nullable=False),
        sa.UniqueConstraint("workspace_id", "period_start", name="uq_usage_workspace_period"),
    )
    op.create_table(
        "usage_reservations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36), nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finalized_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(
            ["workspace_id", "period_start"],
            ["usage_counters.workspace_id", "usage_counters.period_start"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "workspace_id", "idempotency_key", name="uq_reservations_workspace_idempotency"
        ),
        sa.CheckConstraint(
            "state IN ('reserved', 'completed', 'released')", name="ck_usage_reservations_state"
        ),
    )
    op.create_table(
        "ai_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.String(36),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("conversation_id", sa.String(36), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("model", sa.String(120), nullable=False),
        sa.Column("prompt_tokens", sa.Integer()),
        sa.Column("completion_tokens", sa.Integer()),
        sa.Column("cost_usd", sa.Float()),
        sa.Column("latency_ms", sa.Integer()),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("error_code", sa.String(80)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["conversation_id", "workspace_id"],
            ["conversations.id", "conversations.workspace_id"],
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "workspace_id", "idempotency_key", name="uq_ai_runs_workspace_idempotency"
        ),
        sa.CheckConstraint(
            "status IN ('running', 'completed', 'escalated', 'failed')", name="ck_ai_runs_status"
        ),
    )
    op.create_index("ix_ai_runs_workspace_created", "ai_runs", ["workspace_id", "created_at"])
    op.add_column(
        "messages",
        sa.Column("citations", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
    )
    op.add_column("messages", sa.Column("feedback", sa.String(20)))
    with op.batch_alter_table("messages") as batch:
        batch.create_check_constraint(
            "ck_messages_feedback", "feedback IS NULL OR feedback IN ('helpful', 'not_helpful')"
        )
    with op.batch_alter_table("messages") as batch:
        batch.create_foreign_key(
            "fk_messages_ai_run_id", "ai_runs", ["ai_run_id"], ["id"], ondelete="SET NULL"
        )

    op.create_table(
        "webhook_events",
        sa.Column("stripe_event_id", sa.String(120), primary_key=True),
        sa.Column("type", sa.String(120), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("webhook_events")
    with op.batch_alter_table("messages") as batch:
        batch.drop_constraint("fk_messages_ai_run_id", type_="foreignkey")
    op.drop_column("messages", "feedback")
    op.drop_column("messages", "citations")
    op.drop_index("ix_ai_runs_workspace_created", table_name="ai_runs")
    op.drop_table("ai_runs")
    op.drop_table("usage_reservations")
    op.drop_table("usage_counters")
    op.drop_column("subscriptions", "current_period_start")
