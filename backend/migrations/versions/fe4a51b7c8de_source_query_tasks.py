"""Preserve source identity for confirmed natural-language query tasks."""

import sqlalchemy as sa
from alembic import op

revision = "fe4a51b7c8de"
down_revision = "fd3940a6b7cd"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("analysis_tasks", sa.Column("source_id", sa.Uuid(), nullable=True))
    op.create_foreign_key("fk_task_source", "analysis_tasks", "data_sources", ["source_id"], ["id"], ondelete="SET NULL")
    op.create_index("ix_analysis_tasks_source_id", "analysis_tasks", ["source_id"])


def downgrade():
    op.drop_index("ix_analysis_tasks_source_id", table_name="analysis_tasks")
    op.drop_constraint("fk_task_source", "analysis_tasks", type_="foreignkey")
    op.drop_column("analysis_tasks", "source_id")
