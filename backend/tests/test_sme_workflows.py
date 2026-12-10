import asyncio
import os
from datetime import datetime, timedelta, timezone

import pytest
from task_support import PLAN, harness, new_task

from app.modules.tasks.models import AnalysisTask
from app.modules.tasks.repository import claim_next_task, retry_generation

pytestmark = pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="需要数据库事务回滚测试"
)


def test_manual_retry_changes_checkpoint_generation_without_resetting_budget(tmp_path):
    async def scenario():
        async with harness(tmp_path) as (owner, other, factory, settings, dataset, version):
            created = await new_task(owner, dataset, version)
            from uuid import UUID

            task_id = UUID(created["id"])
            async with factory() as session, session.begin():
                task = await session.get(AnalysisTask, task_id)
                task.status = "failed"
                task.model_call_count = 7
                task.tool_call_count = 4
            response = await owner.post(f"/api/v1/tasks/{task_id}/retry")
            assert response.status_code == 200
            async with factory() as session:
                assert await retry_generation(session, task_id) == 1
                task = await session.get(AnalysisTask, task_id)
                assert (task.model_call_count, task.tool_call_count) == (7, 4)
            # 获取新租约不等于用户再次重试。
            async with factory() as session:
                now = datetime.now(timezone.utc)
                await claim_next_task(session, "retry-worker", now, now + timedelta(minutes=1))
            async with factory() as session:
                assert await retry_generation(session, task_id) == 1

    asyncio.run(scenario())


def test_queue_limit_idempotency_and_worker_concurrency(tmp_path):
    async def scenario():
        async with harness(tmp_path) as (
            owner,
            other,
            factory,
            settings,
            dataset,
            version,
        ):
            settings.user_max_open_tasks = 2
            first = await new_task(owner, dataset, version)
            second = await new_task(owner, dataset, version)
            denied = await owner.post(
                "/api/v1/tasks",
                headers={"Idempotency-Key": "queue-limit-third"},
                json={
                    "question": "第三个任务",
                    "dataset_id": str(dataset.id),
                    "dataset_version_id": str(version.id),
                },
            )
            assert denied.status_code == 429
            now = datetime.now(timezone.utc)
            async with factory() as session:
                one = await claim_next_task(
                    session, "one", now, now + timedelta(minutes=1), max_per_owner=1
                )
            async with factory() as session:
                assert (
                    await claim_next_task(
                        session, "two", now, now + timedelta(minutes=1), max_per_owner=1
                    )
                    is None
                )
            async with factory() as session, session.begin():
                task = await session.get(AnalysisTask, one.id)
                task.status = "failed"
                task.error_code = "test_failure"
                task.plan = PLAN
            edit = await owner.put(
                f"/api/v1/tasks/{one.id}/plan", json={"revision": 1, "plan": PLAN}
            )
            assert edit.status_code == 200, edit.text
            assert edit.json()["status"] == "awaiting_approval"
            assert edit.json()["error_code"] is None
            results = await owner.get(
                "/api/v1/tasks", params={"q": first["question"], "status": "pending"}
            )
            assert results.json()["total"] == 1
            pending_id = results.json()["items"][0]["id"]
            assert pending_id in {first["id"], second["id"]}
            assert pending_id != str(one.id)

    asyncio.run(scenario())


def test_archive_stops_access_and_restore_keeps_original_versions(tmp_path):
    async def scenario():
        async with harness(tmp_path) as (
            owner,
            other,
            factory,
            settings,
            dataset,
            version,
        ):
            uploaded = await owner.post(
                "/api/v1/knowledge/documents",
                data={
                    "title": "企业销售口径",
                    "source_description": "测试规范",
                    "business_scope": "销售",
                    "valid_from": "2026-01-01T00:00:00Z",
                },
                files={
                    "file": (
                        "rules.md",
                        "# 口径\n金额按人民币统计。".encode(),
                        "text/markdown",
                    )
                },
            )
            assert uploaded.status_code == 201, uploaded.text
            document_id, version_id = (
                uploaded.json()["document_id"],
                uploaded.json()["version_id"],
            )
            endpoint = f"/api/v1/knowledge/documents/{document_id}"
            assert (await other.delete(endpoint)).status_code == 404
            assert (
                await owner.put(endpoint, json={"title": "净销售额口径"})
            ).status_code == 204
            assert (
                await owner.get("/api/v1/knowledge/documents", params={"q": "净销售额"})
            ).json()["total"] == 1
            assert (await owner.delete(endpoint)).status_code == 204
            assert (await owner.get("/api/v1/knowledge/documents")).json()["total"] == 0
            archived = (
                await owner.get(
                    "/api/v1/knowledge/documents", params={"archived": True}
                )
            ).json()
            assert archived["items"][0]["versions"][0]["id"] == version_id
            assert (
                await owner.get(f"/api/v1/knowledge/versions/{version_id}/chunks")
            ).status_code == 404
            assert (await other.post(endpoint + "/restore")).status_code == 404
            assert (await owner.post(endpoint + "/restore")).status_code == 204
            assert (
                await owner.get(f"/api/v1/knowledge/versions/{version_id}/chunks")
            ).status_code == 200

    asyncio.run(scenario())
