from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import and_, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.modules.tasks.errors import LeaseLost
from app.modules.tasks.models import AnalysisTask, TaskEvent, TaskStep, WorkerHeartbeat


async def record_worker_heartbeat(session, worker_id, ttl_seconds):
    async with session.begin():
        statement = insert(WorkerHeartbeat).values(
            worker_id=worker_id, heartbeat_at=func.clock_timestamp(),
            expires_at=func.clock_timestamp() + timedelta(seconds=ttl_seconds),
        )
        await session.execute(statement.on_conflict_do_update(
            index_elements=[WorkerHeartbeat.worker_id],
            set_={"heartbeat_at": statement.excluded.heartbeat_at,
                  "expires_at": statement.excluded.expires_at},
        ))


async def remove_worker_heartbeat(session, worker_id):
    from sqlalchemy import delete

    async with session.begin():
        await session.execute(delete(WorkerHeartbeat).where(WorkerHeartbeat.worker_id == worker_id))


async def worker_available(session):
    return bool(await session.scalar(select(
        select(WorkerHeartbeat.worker_id)
        .where(WorkerHeartbeat.expires_at > func.clock_timestamp()).exists()
    )))


async def retry_generation(session, task_id):
    return await session.scalar(
        select(func.count()).select_from(TaskEvent).where(
            TaskEvent.task_id == task_id, TaskEvent.type == "task_retried"
        )
    )


async def find_by_idempotency_key(
    session: AsyncSession, owner_id: UUID, key: str
) -> AnalysisTask | None:
    return await session.scalar(
        select(AnalysisTask).where(
            AnalysisTask.owner_id == owner_id,
            AnalysisTask.idempotency_key == key,
        )
    )


async def find_owned_task(
    session: AsyncSession,
    owner_id: UUID,
    task_id: UUID,
    *,
    for_update: bool = False,
) -> AnalysisTask | None:
    statement = select(AnalysisTask).where(
        AnalysisTask.id == task_id,
        AnalysisTask.owner_id == owner_id,
    )
    if for_update:
        statement = statement.with_for_update(of=AnalysisTask)
    return await session.scalar(statement)


async def insert_task(session: AsyncSession, task: AnalysisTask) -> None:
    session.add(task)


async def insert_event(
    session: AsyncSession, task_id: UUID, event_type: str, payload: dict
) -> None:
    session.add(TaskEvent(task_id=task_id, type=event_type, payload=payload))


async def list_tasks_page(
    session: AsyncSession,
    owner_id: UUID,
    page: int,
    page_size: int,
    q: str = "",
    status: str | None = None,
    chat_only: bool = False,
) -> tuple[list[AnalysisTask], int]:
    conditions = [AnalysisTask.owner_id == owner_id]
    if chat_only:
        conditions.append(~select(TaskEvent.id).where(
            TaskEvent.task_id == AnalysisTask.id, TaskEvent.type == "conversation_deleted"
        ).exists())
    if q:
        conditions.append(AnalysisTask.question.icontains(q, autoescape=True))
    if status:
        conditions.append(AnalysisTask.status == status)
    total = (
        await session.scalar(
            select(func.count()).select_from(AnalysisTask).where(*conditions)
        )
        or 0
    )
    rows = await session.scalars(
        select(AnalysisTask)
        .where(*conditions)
        .order_by(AnalysisTask.created_at.desc(), AnalysisTask.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return list(rows.all()), total


async def list_steps(session: AsyncSession, task_id: UUID) -> list[TaskStep]:
    rows = await session.scalars(
        select(TaskStep)
        .where(TaskStep.task_id == task_id)
        .order_by(TaskStep.step_no, TaskStep.attempt_no)
    )
    return list(rows.all())


async def summarize_usage(session, task_id, model_call_count):
    events = await session.scalars(
        select(TaskEvent)
        .where(TaskEvent.task_id == task_id, TaskEvent.type == "model_usage")
        .order_by(TaskEvent.id)
    )
    summary = {
        "input_tokens": 0,
        "output_tokens": 0,
        "reported_calls": 0,
        "model_calls": model_call_count,
        "complete": False,
        "cost_cents": None,
        "roles": {},
    }
    seen = set()
    for event in events:
        data = event.payload
        identity = data.get("message_id") or str(event.id)
        if identity in seen:
            continue
        seen.add(identity)
        usage = data.get("usage")
        if not usage:
            continue
        summary["reported_calls"] += 1
        role = summary["roles"].setdefault(
            data["role"], {"input_tokens": 0, "output_tokens": 0, "calls": 0}
        )
        role["calls"] += 1
        for field in ("input_tokens", "output_tokens"):
            value = usage.get(field, 0)
            summary[field] += value
            role[field] += value
    summary["complete"] = summary["reported_calls"] == model_call_count
    from app.modules.tasks.billing import summarize_cost

    summary.update(await summarize_cost(session, task_id, model_call_count))
    return summary


async def list_events_after(
    session: AsyncSession, task_id: UUID, after: int, limit: int = 200
) -> list[TaskEvent]:
    rows = await session.scalars(
        select(TaskEvent)
        .where(TaskEvent.task_id == task_id, TaskEvent.id > after)
        .order_by(TaskEvent.id)
        .limit(limit)
    )
    return list(rows.all())


@dataclass(frozen=True)
class ClaimedTask:
    """领取结果：只带执行需要的字段，不返回 ORM 对象。"""

    id: UUID
    owner_id: UUID
    dataset_id: UUID | None
    question: str
    fencing_token: int
    attempt_count: int
    status: str = "running"


async def claim_next_task(
    session: AsyncSession,
    worker_id: str,
    now: datetime,
    lease_until: datetime,
    max_per_owner: int = 2,
    max_running: int = 8,
    created_after: datetime | None = None,
) -> ClaimedTask | None:
    """原子领取一个可执行任务。

    SKIP LOCKED 让多个 worker 不会抢同一行；租约过期的 running 任务允许接管，
    接管时 fencing_token 递增，旧执行者的写入立即作废。
    """
    async with session.begin():
        # 小规模部署串行化领取事务，保证多个 worker 对并发配额的判断一致。
        await session.execute(
            text(
                "SELECT pg_advisory_xact_lock(hashtextextended('datapilot:task-claim', 0))"
            )
        )
        peer = aliased(AnalysisTask)
        active = and_(peer.status == "running", peer.lease_expires_at > now)
        owner_running = (
            select(func.count())
            .select_from(peer)
            .where(active, peer.owner_id == AnalysisTask.owner_id)
            .correlate(AnalysisTask)
            .scalar_subquery()
        )
        global_running = (
            select(func.count()).select_from(peer).where(active).scalar_subquery()
        )
        claimable = or_(
            AnalysisTask.status == "pending",
            and_(
                AnalysisTask.status.in_(["running", "cancelling"]),
                or_(
                    AnalysisTask.lease_expires_at.is_(None),
                    AnalysisTask.lease_expires_at < now,
                ),
            ),
        )
        task = await session.scalar(
            select(AnalysisTask)
            .where(
                claimable,
                *([or_(
                    AnalysisTask.created_at >= created_after,
                    select(TaskEvent.id).where(
                        TaskEvent.task_id == AnalysisTask.id,
                        TaskEvent.type == "group_sum_replan",
                        TaskEvent.created_at >= created_after,
                        TaskEvent.payload["revision"].as_integer() == AnalysisTask.plan_revision,
                    ).exists(),
                )] if created_after is not None else []),
                or_(
                    AnalysisTask.status == "cancelling",
                    and_(owner_running < max_per_owner, global_running < max_running),
                ),
            )
            .order_by(
                (AnalysisTask.status != "cancelling"),
                AnalysisTask.created_at,
                AnalysisTask.id,
            )
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if task is None:
            return None

        if task.status != "cancelling":
            task.status = "running"
        task.lease_owner = worker_id
        task.lease_expires_at = lease_until
        task.fencing_token += 1
        task.attempt_count += 1
        if task.started_at is None:
            task.started_at = now
        await session.flush()

        return ClaimedTask(
            id=task.id,
            owner_id=task.owner_id,
            dataset_id=task.dataset_id,
            question=task.question,
            fencing_token=task.fencing_token,
            attempt_count=task.attempt_count,
            status=task.status,
        )


async def renew_lease(
    session: AsyncSession,
    task_id: UUID,
    fencing_token: int,
    lease_until: datetime,
) -> bool:
    """续租；代号不符或任务已不在 running 时返回 False。"""
    async with session.begin():
        result = await session.execute(
            update(AnalysisTask)
            .where(
                AnalysisTask.id == task_id,
                AnalysisTask.fencing_token == fencing_token,
                AnalysisTask.status == "running",
            )
            .values(lease_expires_at=lease_until)
        )
        return result.rowcount == 1


async def lock_fenced_task(
    session: AsyncSession,
    task_id: UUID,
    fencing_token: int,
) -> AnalysisTask | None:
    """在调用方事务内锁行并核对代号；None 表示没有写入权。"""
    return await session.scalar(
        select(AnalysisTask)
        .where(
            AnalysisTask.id == task_id,
            AnalysisTask.fencing_token == fencing_token,
            AnalysisTask.status == "running",
        )
        .with_for_update(of=AnalysisTask)
    )


async def finish_task(
    session: AsyncSession,
    task_id: UUID,
    fencing_token: int,
    *,
    status: str,
    error_code: str | None,
    now: datetime,
    event_type: str,
    payload: dict,
) -> bool:
    """收尾：改状态、清租约、写事件，三者同事务，代号不符则整体不生效。"""
    async with session.begin():
        task = await lock_fenced_task(session, task_id, fencing_token)
        if task is None:
            return False
        task.status = status
        task.error_code = error_code
        task.finished_at = now
        task.lease_owner = None
        task.lease_expires_at = None
        await insert_event(session, task_id, event_type, payload)
        await session.flush()
        return True


async def start_step(
    session: AsyncSession,
    task_id: UUID,
    fencing_token: int,
    *,
    step_no: int,
    kind: str,
    input_payload: dict,
) -> int:
    """开始（或重试）一个步骤，返回本次 attempt_no。"""
    async with session.begin():
        if await lock_fenced_task(session, task_id, fencing_token) is None:
            raise LeaseLost
        last_attempt = await session.scalar(
            select(func.max(TaskStep.attempt_no)).where(
                TaskStep.task_id == task_id, TaskStep.step_no == step_no
            )
        )
        attempt = (last_attempt or 0) + 1
        await session.execute(
            update(TaskStep)
            .where(
                TaskStep.task_id == task_id,
                TaskStep.step_no == step_no,
                TaskStep.status == "running",
            )
            .values(
                status="failed", error_code="worker_interrupted", finished_at=func.now()
            )
        )
        session.add(
            TaskStep(
                task_id=task_id,
                step_no=step_no,
                kind=kind,
                status="running",
                attempt_no=attempt,
                input_payload=input_payload,
                started_at=func.now(),
            )
        )
        await insert_event(
            session,
            task_id,
            "step_started",
            {"step_no": step_no, "attempt_no": attempt, "kind": kind},
        )
        return attempt


async def finish_step(
    session: AsyncSession,
    task_id: UUID,
    fencing_token: int,
    *,
    step_no: int,
    output_payload: dict,
) -> None:
    async with session.begin():
        if await lock_fenced_task(session, task_id, fencing_token) is None:
            raise LeaseLost
        await session.execute(
            update(TaskStep)
            .where(
                TaskStep.task_id == task_id,
                TaskStep.step_no == step_no,
                TaskStep.status == "running",
            )
            .values(
                status="succeeded",
                output_payload=output_payload,
                finished_at=func.now(),
            )
        )
        await insert_event(session, task_id, "step_succeeded", {"step_no": step_no})


async def fail_step(
    session: AsyncSession,
    task_id: UUID,
    fencing_token: int,
    *,
    step_no: int,
    error_code: str,
    error_message: str,
) -> None:
    async with session.begin():
        if await lock_fenced_task(session, task_id, fencing_token) is None:
            raise LeaseLost
        await session.execute(
            update(TaskStep)
            .where(
                TaskStep.task_id == task_id,
                TaskStep.step_no == step_no,
                TaskStep.status == "running",
            )
            .values(
                status="failed",
                error_code=error_code,
                error_message=error_message[:500],
                finished_at=func.now(),
            )
        )
        await insert_event(
            session, task_id, "step_failed", {"step_no": step_no, "code": error_code}
        )


async def list_succeeded_steps(
    session: AsyncSession,
    task_id: UUID,
) -> dict[int, TaskStep]:
    """恢复时读 checkpoint：这些步骤不再重跑。"""
    rows = await session.scalars(
        select(TaskStep)
        .where(TaskStep.task_id == task_id, TaskStep.status == "succeeded")
        .order_by(TaskStep.attempt_no)
    )
    return {row.step_no: row for row in rows}
