import asyncio
import logging
import os
import socket
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.modules.tasks.errors import LeaseLost
from app.modules.tasks.models import AnalysisTask
from app.modules.tasks.repository import (
    claim_next_task,
    finish_task,
    record_worker_heartbeat,
    remove_worker_heartbeat,
    renew_lease,
)

logger = logging.getLogger(__name__)


def worker_identity() -> str:
    # 同一台机器跑多个 worker 也不会撞名
    return f"{socket.gethostname()}-{os.getpid()}-{uuid4().hex[:8]}"[:64]


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def run_once(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    worker_id: str,
    checkpointer: Any = None,
    *,
    created_after: datetime | None = None,
) -> bool:
    """领取并执行一个任务；没有可执行任务时返回 False。"""
    now = _now()
    async with session_factory() as session:
        claim = await claim_next_task(
            session,
            worker_id,
            now,
            now + timedelta(seconds=settings.worker_lease_seconds),
            max_per_owner=settings.user_max_running_tasks,
            max_running=settings.global_max_running_tasks,
            created_after=created_after,
        )
    if claim is None:
        return False

    try:
        await _execute(session_factory, settings, claim, checkpointer)
    except LeaseLost:
        # 被取消或被接管：一个字段都不写
        logger.info("task %s 已失去租约，放弃本次执行", claim.id)
    return True


async def complete_cancellation(session_factory, settings, claim):
    from app.modules.execution.client import stop_task_executions
    from app.modules.tasks.repository import insert_event

    async with session_factory() as session:
        record = await session.get(AnalysisTask, claim.id)
        needs_cleanup = record.approved_revision is not None and (record.plan or {}).get("analysis_kind") not in {"analytics", "source_query"}
    if needs_cleanup:
        await stop_task_executions(settings, claim.id.hex)
    async with session_factory() as session, session.begin():
        record = await session.scalar(
            select(AnalysisTask).where(AnalysisTask.id == claim.id).with_for_update()
        )
        if (
            record.fencing_token == claim.fencing_token
            and record.status == "cancelling"
        ):
            record.status = "cancelled"
            record.finished_at = _now()
            record.lease_owner = None
            record.lease_expires_at = None
            await insert_event(session, claim.id, "task_cancelled", {})


async def _execute(session_factory, settings, claim, checkpointer):
    from app.modules.tasks.pipeline import execute_pipeline

    if claim.status == "cancelling":
        await complete_cancellation(session_factory, settings, claim)
        return

    work = asyncio.create_task(
        execute_pipeline(session_factory, settings, claim, checkpointer)
    )
    renewed_at = _now()
    started = asyncio.get_running_loop().time()
    try:
        while not work.done():
            if (
                asyncio.get_running_loop().time() - started
                > settings.task_run_timeout_seconds
            ):
                work.cancel()
                with suppress(asyncio.CancelledError):
                    await work
                from app.modules.tasks.errors import StepFailed

                raise StepFailed("task_timeout", "本阶段执行超过总时限，请收窄分析范围")
            await asyncio.wait({work}, timeout=1)
            if work.done():
                break
            async with session_factory() as session:
                row = (
                    await session.execute(
                        select(AnalysisTask.status, AnalysisTask.fencing_token).where(
                            AnalysisTask.id == claim.id
                        )
                    )
                ).one_or_none()
            if row is None or row[1] != claim.fencing_token:
                work.cancel()
                with suppress(asyncio.CancelledError):
                    await work
                raise LeaseLost
            if row[0] == "cancelling":
                work.cancel()
                with suppress(asyncio.CancelledError):
                    await work
                await complete_cancellation(session_factory, settings, claim)
                return
            if (
                _now() - renewed_at
            ).total_seconds() >= settings.worker_heartbeat_seconds:
                async with session_factory() as session:
                    if not await renew_lease(
                        session,
                        claim.id,
                        claim.fencing_token,
                        _now() + timedelta(seconds=settings.worker_lease_seconds),
                    ):
                        work.cancel()
                        with suppress(asyncio.CancelledError):
                            await work
                        raise LeaseLost
                renewed_at = _now()
        await work
    except LeaseLost, asyncio.CancelledError:
        raise
    except Exception as error:
        logger.exception("task %s 执行失败", claim.id)
        async with session_factory() as session:
            await finish_task(
                session,
                claim.id,
                claim.fencing_token,
                status="failed",
                error_code=getattr(error, "code", None) or "task_failed",
                now=_now(),
                event_type="task_failed",
                payload={"code": getattr(error, "code", None) or "task_failed"},
            )
    finally:
        if not work.done():
            work.cancel()
            with suppress(asyncio.CancelledError):
                await work


class WorkerLoop:
    """后台轮询器：随应用 lifespan 启停。"""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        checkpointer: Any = None,
        *,
        created_after: datetime | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._checkpointer = checkpointer
        self._created_after = created_after
        self._worker_id = worker_identity()
        self._stopping = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._available = asyncio.Event()

    @property
    def worker_id(self) -> str:
        return self._worker_id

    def start(self) -> None:
        if self._task is not None:
            return
        self._stopping.clear()
        self._task = asyncio.create_task(self._run(), name="datapilot-worker")

    async def stop(self) -> None:
        self._stopping.set()
        if self._task is not None:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _heartbeat(self) -> None:
        while not self._stopping.is_set():
            try:
                async with self._session_factory() as session:
                    await record_worker_heartbeat(session, self._worker_id, self._settings.worker_lease_seconds)
                self._available.set()
            except asyncio.CancelledError:
                raise
            except Exception:
                self._available.clear()
                logger.exception("worker 心跳失败，停止领取新任务")
                await self._remove_heartbeat()
            try:
                await asyncio.wait_for(self._stopping.wait(), timeout=self._settings.worker_heartbeat_seconds)
            except TimeoutError:
                pass

    async def _remove_heartbeat(self) -> None:
        try:
            async with self._session_factory() as session:
                await remove_worker_heartbeat(session, self._worker_id)
        except Exception:
            # 数据库不可用时旧记录仍会按数据库时间过期，不发布虚假的新心跳。
            logger.exception("worker 离线心跳清理失败，将等待记录过期")

    async def _run(self) -> None:
        heartbeat = asyncio.create_task(self._heartbeat(), name="datapilot-worker-heartbeat")
        try:
            await self._poll()
        finally:
            self._available.clear()
            heartbeat.cancel()
            with suppress(asyncio.CancelledError):
                await heartbeat
            await self._remove_heartbeat()

    async def _poll(self) -> None:
        while not self._stopping.is_set():
            await self._available.wait()
            try:
                worked = await run_once(
                    self._session_factory,
                    self._settings,
                    self._worker_id,
                    self._checkpointer,
                    created_after=self._created_after,
                )
            except asyncio.CancelledError:
                raise
            except Exception:
                # 单轮失败不能让轮询器死掉
                logger.exception("worker 轮询异常，稍后重试")
                worked = False
            if not worked:
                try:
                    await asyncio.wait_for(
                        self._stopping.wait(),
                        timeout=self._settings.worker_poll_seconds,
                    )
                except TimeoutError:
                    pass
