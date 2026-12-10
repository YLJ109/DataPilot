"""Freeze related dataset versions for controlled joins."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "f8d4fb51c27e"
down_revision = "f7c3ea40b16d"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "analysis_tasks",
        sa.Column(
            "related_inputs",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.alter_column("analysis_tasks", "related_inputs", server_default=None)


def downgrade():
    raise RuntimeError("Restore a verified backup to preserve version bindings")
