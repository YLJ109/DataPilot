import argparse
import asyncio
import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from uuid import UUID

import pytest
from sqlalchemy import func, select
from task_support import harness, new_task

from app.core.config import Settings
from app.modules.tasks.models import AnalysisTask, WorkerHeartbeat
from app.modules.tasks.repository import (
    claim_next_task,
    record_worker_heartbeat,
    remove_worker_heartbeat,
)
from app.modules.tasks.worker import WorkerLoop
from app.worker import created_after_argument


@pytest.mark.skipif(os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="需要真实PostgreSQL隔离测试")
def test_service_status_uses_database_expiry_and_preserves_other_workers(tmp_path):
    async def scenario():
        async with harness(tmp_path) as (owner, other, factory, settings, dataset, version):
            path = "/api/v1/tasks/service-status"
            assert not settings.worker_enabled
            assert (await owner.get(path)).json() == {"available": False, "reason": "worker_offline"}
            async with factory() as session:
                await record_worker_heartbeat(session, "first", 60)
            response = await owner.get(path)
            assert response.status_code == 200
            assert response.json() == {"available": True, "reason": None}
            assert response.headers["Cache-Control"] == "no-store"
            async with factory() as session, session.begin():
                row = await session.get(WorkerHeartbeat, "first")
                row.expires_at = func.clock_timestamp() - timedelta(seconds=1)
            assert (await owner.get(path)).json()["available"] is False
            async with factory() as session:
                await record_worker_heartbeat(session, "second", 60)
            async with factory() as session:
                await remove_worker_heartbeat(session, "first")
            assert (await owner.get(path)).json()["available"] is True
            async with factory() as session:
                await remove_worker_heartbeat(session, "second")
            assert (await owner.get(path)).json()["available"] is False
            assert (await owner.post("/api/v1/auth/logout")).status_code == 204
            assert (await owner.get(path)).status_code == 401

    asyncio.run(scenario())


@pytest.mark.skipif(os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="需要真实PostgreSQL隔离测试")
def test_scoped_claim_keeps_old_pending_and_global_concurrency_limits(tmp_path):
    async def scenario():
        async with harness(tmp_path) as (owner, other, factory, settings, dataset, version):
            old = await new_task(owner, dataset, version)
            fresh = await new_task(owner, dataset, version)
            cutoff = datetime.now(timezone.utc)
            async with factory() as session, session.begin():
                old_row = await session.get(AnalysisTask, UUID(old["id"]))
                old_row.created_at = cutoff - timedelta(days=1)
                fresh_row = await session.get(AnalysisTask, UUID(fresh["id"]))
                fresh_row.created_at = cutoff + timedelta(seconds=1)
            async with factory() as session:
                claim = await claim_next_task(session, "scoped", cutoff, cutoff + timedelta(seconds=60), created_after=cutoff)
            assert str(claim.id) == fresh["id"]
            async with factory() as session:
                preserved = await session.get(AnalysisTask, UUID(old["id"]))
                assert preserved.status == "pending" and preserved.fencing_token == 0
            async with factory() as session, session.begin():
                running = await session.get(AnalysisTask, claim.id)
                running.created_at = cutoff - timedelta(days=1)
            another = await new_task(owner, dataset, version)
            async with factory() as session, session.begin():
                row = await session.get(AnalysisTask, UUID(another["id"]))
                row.created_at = cutoff + timedelta(seconds=2)
            async with factory() as session:
                assert await claim_next_task(session, "scoped-second", cutoff, cutoff + timedelta(seconds=60),
                    max_per_owner=1, created_after=cutoff) is None
            # 无过滤器的生产语义仍可领取旧队列；本测试仅在独立schema内执行。
            async with factory() as session:
                unscoped = await claim_next_task(session, "ordinary", cutoff, cutoff + timedelta(seconds=60))
            assert str(unscoped.id) == old["id"]
            async with factory() as session:
                assert await session.scalar(select(func.count()).select_from(AnalysisTask)) == 3

    asyncio.run(scenario())


def test_heartbeat_runs_while_busy_and_stop_cleans_only_own_record(monkeypatch):
    async def scenario():
        beats = []
        removed = []
        busy = asyncio.Event()
        refreshed = asyncio.Event()

        @asynccontextmanager
        async def sessions():
            yield object()

        async def heartbeat(session, worker_id, ttl):
            beats.append(worker_id)
            if len(beats) >= 2:
                refreshed.set()

        async def remove(session, worker_id):
            removed.append(worker_id)

        async def work(*args, **kwargs):
            busy.set()
            await asyncio.Event().wait()

        monkeypatch.setattr("app.modules.tasks.worker.record_worker_heartbeat", heartbeat)
        monkeypatch.setattr("app.modules.tasks.worker.remove_worker_heartbeat", remove)
        monkeypatch.setattr("app.modules.tasks.worker.run_once", work)
        settings = Settings().model_copy(update={"worker_heartbeat_seconds": .01})
        worker = WorkerLoop(sessions, settings)
        worker.start()
        try:
            await asyncio.wait_for(busy.wait(), timeout=1)
            await asyncio.wait_for(refreshed.wait(), timeout=1)
        finally:
            await worker.stop()
        assert beats == [worker.worker_id] * len(beats)
        assert removed == [worker.worker_id]

    asyncio.run(scenario())


def test_failed_initial_heartbeat_never_claims_work(monkeypatch):
    async def scenario():
        failed = asyncio.Event()
        calls = []

        @asynccontextmanager
        async def sessions():
            yield object()

        async def heartbeat(*args):
            failed.set()
            raise RuntimeError("synthetic-heartbeat-failure")

        async def remove(*args):
            return None

        async def work(*args, **kwargs):
            calls.append(True)

        monkeypatch.setattr("app.modules.tasks.worker.record_worker_heartbeat", heartbeat)
        monkeypatch.setattr("app.modules.tasks.worker.remove_worker_heartbeat", remove)
        monkeypatch.setattr("app.modules.tasks.worker.run_once", work)
        worker = WorkerLoop(sessions, Settings())
        worker.start()
        try:
            await asyncio.wait_for(failed.wait(), timeout=1)
            await asyncio.sleep(0)
            assert not worker._available.is_set()
        finally:
            await worker.stop()
        assert calls == []

    asyncio.run(scenario())


def test_created_after_cli_requires_timezone():
    assert created_after_argument("2026-12-11T10:00:00+08:00").utcoffset() == timedelta(hours=8)
    assert created_after_argument("2026-12-11T02:00:00Z").tzinfo is not None
    with pytest.raises(argparse.ArgumentTypeError):
        created_after_argument("2026-12-11T10:00:00")
    with pytest.raises(argparse.ArgumentTypeError):
        created_after_argument("yesterday")
