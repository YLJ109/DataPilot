import asyncio
import os
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from task_support import PLAN, harness, new_task

from app.modules.tasks.models import AnalysisTask
from app.modules.tasks.schemas import TaskCreate


@pytest.mark.parametrize("value", ["", " ", "x" * 2001])
def test_invalid_question(value):
    with pytest.raises(ValidationError):
        TaskCreate(question=value)


@pytest.mark.skipif(os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="需要显式启用数据库回滚测试")
def test_task_contract_permissions_idempotency_and_revisions(tmp_path):
    async def scenario():
        async with harness(tmp_path) as (owner, other, factory, settings, dataset, version):
            key = uuid4().hex
            task = await new_task(owner, dataset, version, key)
            identifier = task["id"]
            endpoint = f"/api/v1/tasks/{identifier}"
            payload = {"question": task["question"], "dataset_id": str(dataset.id), "dataset_version_id": str(version.id)}
            replay = await owner.post("/api/v1/tasks", json=payload, headers={"Idempotency-Key": key})
            assert replay.status_code == 200 and replay.json()["id"] == identifier
            changed = await owner.post("/api/v1/tasks", json={**payload, "question": "different"}, headers={"Idempotency-Key": key})
            assert changed.status_code == 409
            foreign = await other.post("/api/v1/tasks", json=payload, headers={"Idempotency-Key": uuid4().hex})
            assert foreign.status_code == 422
            for suffix in ("", "/events"):
                assert (await other.get(endpoint + suffix)).status_code == 404
            assert (await other.post(endpoint + "/cancel")).status_code == 404
            assert (await owner.get("/api/v1/tasks")).json()["total"] == 1
            assert (await other.get("/api/v1/tasks")).json()["total"] == 0
            async with factory() as session, session.begin():
                record = await session.get(AnalysisTask, UUID(identifier))
                record.status = "awaiting_approval"
                record.plan = PLAN
            stale = await owner.post(endpoint + "/approve", json={"revision": 9})
            assert stale.status_code == 409
            invalid = await owner.put(endpoint + "/plan", json={"revision": 1, "plan": {**PLAN, "amount_column": "不存在"}})
            assert invalid.status_code == 422
            edit = await owner.put(endpoint + "/plan", json={"revision": 1, "plan": PLAN})
            assert edit.status_code == 200 and edit.json()["plan_revision"] == 2
            approval = await owner.post(endpoint + "/approve", json={"revision": 2})
            assert approval.status_code == 200 and approval.json()["approved_revision"] == 2
            assert (await owner.post(endpoint + "/approve", json={"revision": 2})).status_code == 200
            events = (await owner.get(endpoint + "/events")).json()
            assert len([event for event in events if event["type"] == "plan_approved"]) == 1
            cursor = events[-1]["id"]
            cancelled = await owner.post(endpoint + "/cancel")
            assert cancelled.json()["status"] == "cancelled"
            assert (await owner.post(endpoint + "/cancel")).status_code == 200
            assert len((await owner.get(endpoint + "/events", params={"after": cursor})).json()) == 1
            assert (await owner.post(endpoint + "/retry")).status_code == 409
    asyncio.run(scenario())

@pytest.mark.skipif(os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="需要显式启用数据库回滚测试")
@pytest.mark.parametrize("command", ["retry", "plan"])
def test_reopening_failed_task_respects_queue_limit(tmp_path, command):
    async def scenario():
        async with harness(tmp_path) as (owner, other, factory, settings, dataset, version):
            settings.user_max_open_tasks = 1
            failed = await new_task(owner, dataset, version)
            async with factory() as session, session.begin():
                record = await session.get(AnalysisTask, UUID(failed["id"]))
                record.status = "failed"
                record.plan = PLAN
            active = await new_task(owner, dataset, version)
            endpoint = f'/api/v1/tasks/{failed["id"]}'

            async def reopen():
                if command == "retry":
                    return await owner.post(endpoint + "/retry")
                return await owner.put(endpoint + "/plan", json={"revision": 1, "plan": PLAN})

            rejected = await reopen()
            assert rejected.status_code == 429, rejected.text
            assert (await owner.get(endpoint)).json()["status"] == "failed"
            await owner.post(f'/api/v1/tasks/{active["id"]}/cancel')
            accepted = await reopen()
            assert accepted.status_code == 200, accepted.text
            assert accepted.json()["status"] == ("pending" if command == "retry" else "awaiting_approval")

    asyncio.run(scenario())


@pytest.mark.skipif(os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="需要显式启用数据库回滚测试")
def test_concurrent_retries_cannot_exceed_queue_capacity(tmp_path):
    async def scenario():
        async with harness(tmp_path) as (owner, other, factory, settings, dataset, version):
            settings.user_max_open_tasks = 1
            tasks = []
            for _ in range(2):
                task = await new_task(owner, dataset, version)
                tasks.append(task)
                async with factory() as session, session.begin():
                    record = await session.get(AnalysisTask, UUID(task["id"]))
                    record.status = "failed"
            responses = await asyncio.gather(*(
                owner.post(f'/api/v1/tasks/{task["id"]}/retry') for task in tasks
            ))
            assert sorted(response.status_code for response in responses) == [200, 429]
            assert (await owner.get('/api/v1/tasks', params={"status": "pending"})).json()["total"] == 1

    asyncio.run(scenario())
