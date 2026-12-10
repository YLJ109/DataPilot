"""Persist call budgets and controlled single/dual comparisons."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "f7c3ea40b16d"
down_revision = "f6b2d93fa05c"
branch_labels = None
depends_on = None


def upgrade():
    for name in ("model_call_count", "tool_call_count"):
        op.add_column(
            "analysis_tasks",
            sa.Column(name, sa.Integer(), nullable=False, server_default="0"),
        )
        op.alter_column("analysis_tasks", name, server_default=None)
    op.add_column(
        "analysis_tasks",
        sa.Column("review_mode", sa.String(16), nullable=False, server_default="dual"),
    )
    op.alter_column("analysis_tasks", "review_mode", server_default=None)
    op.create_table(
        "evaluation_suites",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "owner_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("cases", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_evaluation_suites_owner_id", "evaluation_suites", ["owner_id"])
    op.create_table(
        "evaluation_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "owner_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "suite_id",
            sa.Uuid(),
            sa.ForeignKey("evaluation_suites.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.String(64), nullable=False),
        sa.Column("jobs", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "owner_id", "idempotency_key", name="uq_evaluation_request"
        ),
    )
    op.create_index("ix_evaluation_runs_owner_id", "evaluation_runs", ["owner_id"])
    op.create_index("ix_evaluation_runs_suite_id", "evaluation_runs", ["suite_id"])


def downgrade():
    raise RuntimeError("Restore a verified backup to preserve budget accounting")
