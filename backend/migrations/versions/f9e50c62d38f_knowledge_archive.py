"""Reversible knowledge archive; keep source versions and report evidence."""

import sqlalchemy as sa
from alembic import op

revision = "f9e50c62d38f"
down_revision = "f8d4fb51c27e"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "knowledge_documents",
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade():
    raise RuntimeError("Restore a verified backup to preserve archive state")
