"""Versioned plans and immutable step attempts; preserve existing tasks."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "f5a1c82e904b"
down_revision = "e3a7c2f90d18"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "analysis_tasks", sa.Column("dataset_version_id", sa.Uuid(), nullable=True)
    )
    op.create_foreign_key(
        "fk_task_dataset_version",
        "analysis_tasks",
        "dataset_versions",
        ["dataset_version_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_analysis_tasks_dataset_version_id", "analysis_tasks", ["dataset_version_id"]
    )
    for name, kind in [
        ("plan", postgresql.JSONB()),
        ("result", postgresql.JSONB()),
        ("approved_revision", sa.Integer()),
        ("request_hash", sa.String(64)),
    ]:
        op.add_column("analysis_tasks", sa.Column(name, kind, nullable=True))
    for name, kind, default in [
        ("knowledge_version_ids", postgresql.JSONB(), "'[]'::jsonb"),
        ("plan_revision", sa.Integer(), "1"),
        ("phase", sa.String(32), "'planning'"),
    ]:
        op.add_column(
            "analysis_tasks",
            sa.Column(name, kind, nullable=False, server_default=sa.text(default)),
        )
        op.alter_column("analysis_tasks", name, server_default=None)
    op.drop_constraint("ck_task_status", "analysis_tasks", type_="check")
    op.create_check_constraint(
        "ck_task_status",
        "analysis_tasks",
        "status IN ('pending','running','awaiting_input','awaiting_approval','cancelling','succeeded','failed','cancelled')",
    )
    op.drop_constraint("uq_step_task_no", "task_steps", type_="unique")
    op.create_unique_constraint(
        "uq_step_task_attempt", "task_steps", ["task_id", "step_no", "attempt_no"]
    )
    op.create_table(
        "reports",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "owner_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "task_id",
            sa.Uuid(),
            sa.ForeignKey("analysis_tasks.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("plan_revision", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("content", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint("task_id", "plan_revision", name="uq_report_task_revision"),
    )
    op.create_index("ix_reports_owner_id", "reports", ["owner_id"])
    op.create_index("ix_reports_task_id", "reports", ["task_id"])


def downgrade():
    # Returning to an overwrite-only schema would discard attempt history.
    raise RuntimeError(
        "This migration preserves attempt history; restore a verified backup to roll back."
    )
