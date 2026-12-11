from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

TASK_STATUSES = (
    "pending",
    "running",
    "awaiting_input",
    "awaiting_approval",
    "cancelling",
    "succeeded",
    "failed",
    "cancelled",
)
STEP_STATUSES = ("pending", "running", "succeeded", "failed", "skipped")


def status_check(column: str, values: tuple[str, ...], name: str) -> CheckConstraint:
    """把 Python 常量元组变成 SQL 的 IN 检查，避免两处写死不一致。"""
    joined = ", ".join(f"'{value}'" for value in values)
    return CheckConstraint(f"{column} IN ({joined})", name=name)


class WorkerHeartbeat(Base):
    __tablename__ = "worker_heartbeats"

    worker_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    heartbeat_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)


class AnalysisTask(Base):
    __tablename__ = "analysis_tasks"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    # 数据集被删除时保留任务，只断开引用
    dataset_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("datasets.id", ondelete="SET NULL"), index=True
    )
    question: Mapped[str] = mapped_column(Text)
    dataset_version_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("dataset_versions.id", ondelete="RESTRICT"), index=True
    )
    source_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("data_sources.id", ondelete="SET NULL"), index=True
    )
    knowledge_version_ids: Mapped[list] = mapped_column(JSONB, default=list)
    related_inputs: Mapped[list] = mapped_column(JSONB, default=list)
    plan_revision: Mapped[int] = mapped_column(Integer, default=1)
    plan: Mapped[dict | None] = mapped_column(JSONB)
    approved_revision: Mapped[int | None] = mapped_column(Integer)
    phase: Mapped[str] = mapped_column(String(32), default="planning")
    result: Mapped[dict | None] = mapped_column(JSONB)
    request_hash: Mapped[str | None] = mapped_column(String(64))
    review_mode: Mapped[str] = mapped_column(String(16), default="dual")
    model_call_count: Mapped[int] = mapped_column(Integer, default=0)
    tool_call_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(24), default="pending", index=True)
    idempotency_key: Mapped[str] = mapped_column(String(64))
    budget_cents: Mapped[int] = mapped_column(Integer, default=0)
    error_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # 租约：谁在跑、租到什么时候、第几次领取
    lease_owner: Mapped[str | None] = mapped_column(String(64))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fencing_token: Mapped[int] = mapped_column(Integer, default=0)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)

    __table_args__ = (
        UniqueConstraint(
            "owner_id", "idempotency_key", name="uq_task_owner_idempotency"
        ),
        status_check("status", TASK_STATUSES, "ck_task_status"),
        CheckConstraint("budget_cents >= 0", name="ck_task_budget"),
        Index("ix_task_owner_created", "owner_id", "created_at"),
        CheckConstraint("fencing_token >= 0", name="ck_task_fencing"),
        CheckConstraint("attempt_count >= 0", name="ck_task_attempts"),
        Index("ix_task_claim", "status", "lease_expires_at"),
    )


class TaskStep(Base):
    __tablename__ = "task_steps"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    task_id: Mapped[UUID] = mapped_column(
        ForeignKey("analysis_tasks.id", ondelete="CASCADE"), index=True
    )
    step_no: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    # 每次执行独立保存，旧 attempt 的结果和错误不覆盖。
    attempt_no: Mapped[int] = mapped_column(Integer, default=1)

    # 不用名字 input/output，避免和 Python 内置名混淆
    input_payload: Mapped[dict | None] = mapped_column(JSONB)
    output_payload: Mapped[dict | None] = mapped_column(JSONB)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "task_id", "step_no", "attempt_no", name="uq_step_task_attempt"
        ),
        status_check("status", STEP_STATUSES, "ck_step_status"),
        CheckConstraint("step_no >= 1", name="ck_step_no_positive"),
        CheckConstraint("attempt_no >= 1", name="ck_step_attempt_positive"),
    )


class TaskEvent(Base):
    __tablename__ = "task_events"

    # BigInteger 自增主键：天然单调，SSE 的 Last-Event-ID 可直接用它
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    task_id: Mapped[UUID] = mapped_column(
        ForeignKey("analysis_tasks.id", ondelete="CASCADE"), index=True
    )
    type: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
