"""add task leases, fencing tokens and step attempts

Revision ID: e3a7c2f90d18
Revises: b8d4e1f6a207
Create Date: 2026-12-09 19:26:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e3a7c2f90d18"
down_revision: Union[str, Sequence[str], None] = "b8d4e1f6a207"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # 先按可空加列、回填、再收紧为 NOT NULL，避免已有任务行阻塞升级，
    # 也让数据库列不带 server default（与模型的 Python 默认值保持一致）。
    op.add_column(
        "analysis_tasks", sa.Column("lease_owner", sa.String(length=64), nullable=True)
    )
    op.add_column(
        "analysis_tasks",
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "analysis_tasks", sa.Column("fencing_token", sa.Integer(), nullable=True)
    )
    op.add_column(
        "analysis_tasks", sa.Column("attempt_count", sa.Integer(), nullable=True)
    )
    op.execute("UPDATE analysis_tasks SET fencing_token = 0, attempt_count = 0")
    op.alter_column("analysis_tasks", "fencing_token", nullable=False)
    op.alter_column("analysis_tasks", "attempt_count", nullable=False)
    op.create_check_constraint(
        "ck_task_fencing", "analysis_tasks", "fencing_token >= 0"
    )
    op.create_check_constraint(
        "ck_task_attempts", "analysis_tasks", "attempt_count >= 0"
    )
    op.create_index(
        "ix_task_claim", "analysis_tasks", ["status", "lease_expires_at"]
    )

    op.add_column("task_steps", sa.Column("attempt_no", sa.Integer(), nullable=True))
    op.execute("UPDATE task_steps SET attempt_no = 1")
    op.alter_column("task_steps", "attempt_no", nullable=False)
    op.create_check_constraint(
        "ck_step_attempt_positive", "task_steps", "attempt_no >= 1"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint("ck_step_attempt_positive", "task_steps", type_="check")
    op.drop_column("task_steps", "attempt_no")

    op.drop_index("ix_task_claim", table_name="analysis_tasks")
    op.drop_constraint("ck_task_attempts", "analysis_tasks", type_="check")
    op.drop_constraint("ck_task_fencing", "analysis_tasks", type_="check")
    op.drop_column("analysis_tasks", "attempt_count")
    op.drop_column("analysis_tasks", "fencing_token")
    op.drop_column("analysis_tasks", "lease_expires_at")
    op.drop_column("analysis_tasks", "lease_owner")
