"""组织成员、单次邀请、共享与审计。"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "105c73d9e0f1"
down_revision = "ff5b62c8d9ef"
branch_labels = None
depends_on = None


def upgrade():
    uid = postgresql.UUID(as_uuid=True)

    def identity():
        return sa.Column("id", uid, primary_key=True)

    def timestamp():
        return sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        )

    def org():
        return sa.Column(
            "organization_id",
            uid,
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        )

    def user(name, ondelete="RESTRICT"):
        return sa.Column(
            name, uid, sa.ForeignKey("users.id", ondelete=ondelete), nullable=False
        )

    op.create_table(
        "organizations",
        identity(),
        user("creator_id"),
        sa.Column("name", sa.String(120), nullable=False),
        timestamp(),
    )
    op.create_index("ix_organizations_creator_id", "organizations", ["creator_id"])
    op.create_table(
        "organization_memberships",
        identity(),
        org(),
        user("user_id", "CASCADE"),
        sa.Column("role", sa.String(8), nullable=False),
        timestamp(),
        sa.UniqueConstraint("organization_id", "user_id", name="uq_org_member"),
        sa.CheckConstraint(
            "role IN ('owner','admin','member')", name="ck_org_member_role"
        ),
    )
    op.create_index(
        "ix_organization_memberships_organization_id",
        "organization_memberships",
        ["organization_id"],
    )
    op.create_index(
        "ix_organization_memberships_user_id", "organization_memberships", ["user_id"]
    )
    op.create_table(
        "organization_invites",
        identity(),
        org(),
        user("creator_id"),
        sa.Column("role", sa.String(8), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        timestamp(),
        sa.CheckConstraint("role IN ('admin','member')", name="ck_org_invite_role"),
    )
    op.create_index(
        "ix_organization_invites_organization_id",
        "organization_invites",
        ["organization_id"],
    )
    op.create_table(
        "organization_report_shares",
        identity(),
        org(),
        sa.Column(
            "report_id",
            uid,
            sa.ForeignKey("reports.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        user("owner_id"),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        timestamp(),
        sa.UniqueConstraint("organization_id", "report_id", name="uq_org_report_share"),
    )
    op.create_index(
        "ix_organization_report_shares_organization_id",
        "organization_report_shares",
        ["organization_id"],
    )
    op.create_table(
        "organization_audit_events",
        identity(),
        org(),
        user("actor_id"),
        sa.Column("action", sa.String(48), nullable=False),
        sa.Column("target_id", uid, nullable=False),
        sa.Column("request_id", sa.String(64), nullable=False),
        timestamp(),
    )
    op.create_index(
        "ix_organization_audit_events_organization_id",
        "organization_audit_events",
        ["organization_id"],
    )


def downgrade():
    for name in (
        "organization_audit_events",
        "organization_report_shares",
        "organization_invites",
        "organization_memberships",
        "organizations",
    ):
        op.drop_table(name)
