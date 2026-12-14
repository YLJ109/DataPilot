import asyncio
import os
from uuid import UUID, uuid4

import pytest
from task_support import harness, new_task

from app.modules.tasks.models import AnalysisTask


@pytest.mark.skipif(os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="真实隔离PG对话预算边界")
@pytest.mark.parametrize("endpoint", ["messages", "supplement"])
@pytest.mark.parametrize("counter", ["model", "tool"])
@pytest.mark.parametrize("at_limit", [True, False])
def test_followup_entrypoints_enforce_same_budget_without_mutating_rejected_task(tmp_path, endpoint, counter, at_limit):
    async def scenario():
        async with harness(tmp_path) as (owner, _, factory, settings, dataset, version):
            created = await new_task(owner, dataset, version)
            identifier = UUID(created["id"])
            path = "/api/v1/tasks/" + str(identifier)
            maximum = getattr(settings, f"task_max_{counter}_calls")
            async with factory() as session, session.begin():
                task = await session.get(AnalysisTask, identifier)
                task.status = "awaiting_input"
                setattr(task, f"{counter}_call_count", maximum if at_limit else maximum - 1)
            before = (await owner.get(path)).json()
            payload = ({"revision": 1, "content": "按非空标识去重并计算有效数值记录均值", "client_id": str(uuid4())}
                       if endpoint == "messages" else {"revision": 1, "answer": "按非空标识去重并计算有效数值记录均值"})
            response = await owner.post(path + "/" + endpoint, json=payload)
            after = (await owner.get(path)).json()
            assert after[f"{counter}_call_count"] == (maximum if at_limit else maximum - 1)
            if at_limit:
                assert response.status_code == 409 and response.json()["error"]["code"] == "call_budget_exceeded"
                assert after["status"] == before["status"] == "awaiting_input"
                assert after["plan_revision"] == before["plan_revision"] == 1
                assert after["question"] == before["question"]
                assert after["messages"] == before["messages"]
            else:
                assert response.status_code == 200
                assert after["status"] == "pending" and after["plan_revision"] == 2
                assert len(after["messages"]) == len(before["messages"]) + 1

    asyncio.run(scenario())
