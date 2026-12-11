from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class AnalysisWorkflow(Base):
    __tablename__ = "analysis_workflows"
    __table_args__ = (
        CheckConstraint(
            "interval_minutes >= 15 AND max_runs BETWEEN 1 AND 1000 AND run_count >= 0 AND budget_cents >= 0",
            name="ck_workflow_limits",
        ),
        CheckConstraint(
            "status IN ('active','paused','exhausted','archived')",
            name="ck_workflow_status",
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    name: Mapped[str] = mapped_column(String(120))
    source_task_id: Mapped[UUID] = mapped_column(
        ForeignKey("analysis_tasks.id", ondelete="RESTRICT")
    )
    source_plan_revision: Mapped[int] = mapped_column(Integer)
    template: Mapped[dict] = mapped_column(JSONB)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    version_policy: Mapped[str] = mapped_column(String(16), default="pinned")
    interval_minutes: Mapped[int] = mapped_column(Integer)
    max_runs: Mapped[int] = mapped_column(Integer)
    budget_cents: Mapped[int] = mapped_column(Integer, default=0)
    run_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="paused", index=True)
    execution_authorized: Mapped[bool] = mapped_column(Boolean, default=False)
    next_run_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class WorkflowRun(Base):
    __tablename__ = "workflow_runs"
    __table_args__ = (
        UniqueConstraint("workflow_id", "trigger_key", name="uq_workflow_trigger"),
        CheckConstraint(
            "status IN ('queued','dispatching','dispatched','failed')",
            name="ck_workflow_run_status",
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workflow_id: Mapped[UUID] = mapped_column(
        ForeignKey("analysis_workflows.id", ondelete="RESTRICT"), index=True
    )
    workflow_revision: Mapped[int] = mapped_column(Integer)
    template: Mapped[dict] = mapped_column(JSONB)
    trigger_key: Mapped[str] = mapped_column(String(128))
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    task_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("analysis_tasks.id", ondelete="RESTRICT")
    )
    error_code: Mapped[str | None] = mapped_column(String(64))
    lease_owner: Mapped[str | None] = mapped_column(String(64))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dispatch_token: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
