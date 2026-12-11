"""Persist pinned authorized analysis workflow schedules and dispatch leases."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "fc283f95a6bc"
down_revision = "fb172e84f5ab"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "analysis_workflows",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "owner_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column(
            "source_task_id",
            sa.Uuid(),
            sa.ForeignKey("analysis_tasks.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("source_plan_revision", sa.Integer(), nullable=False),
        sa.Column("template", postgresql.JSONB(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("version_policy", sa.String(16), nullable=False),
        sa.Column("interval_minutes", sa.Integer(), nullable=False),
        sa.Column("max_runs", sa.Integer(), nullable=False),
        sa.Column("budget_cents", sa.Integer(), nullable=False),
        sa.Column("run_count", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("execution_authorized", sa.Boolean(), nullable=False),
        sa.Column("next_run_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "interval_minutes >= 15 AND max_runs BETWEEN 1 AND 1000 AND run_count >= 0 AND budget_cents >= 0",
            name="ck_workflow_limits",
        ),
        sa.CheckConstraint(
            "status IN ('active','paused','exhausted','archived')",
            name="ck_workflow_status",
        ),
    )
    op.create_index(
        "ix_analysis_workflows_owner_id", "analysis_workflows", ["owner_id"]
    )
    op.create_index("ix_analysis_workflows_status", "analysis_workflows", ["status"])
    op.create_index(
        "ix_analysis_workflows_next_run_at", "analysis_workflows", ["next_run_at"]
    )
    op.create_table(
        "workflow_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "workflow_id",
            sa.Uuid(),
            sa.ForeignKey("analysis_workflows.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("workflow_revision", sa.Integer(), nullable=False),
        sa.Column("template", postgresql.JSONB(), nullable=False),
        sa.Column("trigger_key", sa.String(128), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column(
            "task_id",
            sa.Uuid(),
            sa.ForeignKey("analysis_tasks.id", ondelete="RESTRICT"),
        ),
        sa.Column("error_code", sa.String(64)),
        sa.Column("lease_owner", sa.String(64)),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("dispatch_token", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint("workflow_id", "trigger_key", name="uq_workflow_trigger"),
        sa.CheckConstraint(
            "status IN ('queued','dispatching','dispatched','failed')",
            name="ck_workflow_run_status",
        ),
    )
    op.create_index("ix_workflow_runs_workflow_id", "workflow_runs", ["workflow_id"])
    op.create_index("ix_workflow_runs_status", "workflow_runs", ["status"])


def downgrade():
    op.drop_table("workflow_runs")
    op.drop_table("analysis_workflows")
