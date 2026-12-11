"""Worker availability heartbeat; existing tasks and leases remain unchanged."""

import sqlalchemy as sa
from alembic import op

revision = "fa061d73e49a"
down_revision = "f9e50c62d38f"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "worker_heartbeats",
        sa.Column("worker_id", sa.String(64), primary_key=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_worker_heartbeats_expires_at", "worker_heartbeats", ["expires_at"])


def downgrade():
    op.drop_table("worker_heartbeats")
