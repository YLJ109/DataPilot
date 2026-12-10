"""Allow explicit approval states without truncating existing task records."""
import sqlalchemy as sa
from alembic import op

revision = "f6b2d93fa05c"
down_revision = "f5a1c82e904b"
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column("analysis_tasks", "status", type_=sa.String(24), existing_type=sa.String(16))


def downgrade():
    raise RuntimeError("Long task states cannot be truncated safely")
