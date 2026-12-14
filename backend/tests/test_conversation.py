import asyncio
import os
from uuid import UUID, uuid4

import pytest
from task_support import PLAN, harness, new_task

from app.modules.tasks.models import AnalysisTask

pytestmark = pytest.mark.skipif(os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="需要真实数据库回滚测试")


def test_conversation_ownership_replay_and_revision(tmp_path):
    async def scenario():
        async with harness(tmp_path) as (owner, other, factory, settings, dataset, version):
            task = await new_task(owner, dataset, version)
            endpoint = f'/api/v1/tasks/{task["id"]}'
            message = {"revision": 1, "content": "请改为按月趋势", "client_id": str(uuid4())}
            assert (await other.post(endpoint + "/messages", json=message)).status_code == 404
            assert (await owner.post(endpoint + "/messages", json=message)).status_code == 409
            async with factory() as session, session.begin():
                row = await session.get(AnalysisTask, UUID(task["id"]))
                row.status = "awaiting_approval"
                row.plan = PLAN
                row.approved_revision = 1
            response = await owner.post(endpoint + "/messages", json=message)
            assert response.status_code == 200, response.text
            assert response.json()["plan_revision"] == 2
            assert response.json()["approved_revision"] is None
            assert response.json()["plan"] is None
            async with factory() as session, session.begin():
                row = await session.get(AnalysisTask, UUID(task["id"]))
                row.model_call_count = settings.task_max_model_calls
                row.tool_call_count = settings.task_max_tool_calls
            assert (await owner.post(endpoint + "/messages", json=message)).status_code == 200
            conflict = await owner.post(endpoint + "/messages", json={**message, "content": "不同内容"})
            assert conflict.status_code == 409
            stale = await owner.post(endpoint + "/messages", json={**message, "client_id": str(uuid4())})
            assert stale.status_code == 409
            detail = (await owner.get(endpoint)).json()
            assert [item["content"] for item in detail["messages"] if item["role"] == "user"] == [task["question"], message["content"]]
            assert any(item.get("plan") == PLAN for item in detail["messages"])
            assert (await other.get(endpoint)).status_code == 404
            assert (await owner.post(endpoint + "/approve", json={"revision": 1})).status_code == 409
    asyncio.run(scenario())


def test_followup_preserves_budget_and_report_history(tmp_path):
    async def scenario():
        from app.modules.tasks.conversation import append_message
        async with harness(tmp_path) as (owner, other, factory, settings, dataset, version):
            task = await new_task(owner, dataset, version)
            endpoint = f'/api/v1/tasks/{task["id"]}'
            async with factory() as session, session.begin():
                row = await session.get(AnalysisTask, UUID(task["id"]))
                row.status = "succeeded"
                row.model_call_count = 3
                row.tool_call_count = 2
                row.result = {"report_id": "old-report"}
                await append_message(session, row.id, "assistant", "已验证的结论", 1, report_id="old-report")
            message = {"revision": 1, "content": "继续分析区域差异", "client_id": str(uuid4())}
            result = await owner.post(endpoint + "/messages", json=message)
            assert result.status_code == 200, result.text
            assert result.json()["model_call_count"] == 3
            assert result.json()["tool_call_count"] == 2
            detail = (await owner.get(endpoint)).json()
            assert detail["messages"][1]["report_id"] == "old-report"
            assert detail["messages"][-1]["content"] == message["content"]
            assert detail["status"] == "pending" and detail["result"] is None
            async with factory() as session, session.begin():
                row = await session.get(AnalysisTask, UUID(task["id"]))
                row.status = "succeeded"
                row.model_call_count = settings.task_max_model_calls
            message.update(revision=2, client_id=str(uuid4()))
            assert (await owner.post(endpoint + "/messages", json=message)).status_code == 409
    asyncio.run(scenario())


@pytest.mark.parametrize("content", ["  ", "bad\x00message"])
def test_message_validation(tmp_path, content):
    async def scenario():
        async with harness(tmp_path) as (owner, other, factory, settings, dataset, version):
            task = await new_task(owner, dataset, version)
            response = await owner.post(f'/api/v1/tasks/{task["id"]}/messages', json={
                "revision": 1, "content": content, "client_id": str(uuid4()),
            })
            assert response.status_code == 422
    asyncio.run(scenario())
