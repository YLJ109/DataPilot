import asyncio
import os
from contextlib import asynccontextmanager
from uuid import UUID, uuid4

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, ToolMessage
from pydantic import ValidationError
from sqlalchemy import select
from task_support import harness

from app.core.config import Settings
from app.modules.agents.contracts import AnalysisResult, Claim
from app.modules.agents.errors import AgentFailed
from app.modules.agents.runtime import run_role
from app.modules.tasks.models import AnalysisTask, TaskStep
from app.modules.tasks.worker import run_once
from app.modules.validation.checks import check_claims


def answer(text, identifier):
    return AIMessage(content="", tool_calls=[{"name": "AnalysisResult", "id": identifier, "args": {
        "title": "基础统计", "claims": [{"text": text, "kind": "observation", "result_refs": ["sample_count"]}],
    }}])


@pytest.mark.parametrize("repair", [True, False])
def test_actual_agent_rejects_literal_counts_before_returning_structured_result(monkeypatch, repair):
    requests, calls = [], []

    class Model(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

        async def _agenerate(self, messages, *args, **kwargs):
            requests.append(messages)
            return await super()._agenerate(messages, *args, **kwargs)

    execution = AIMessage(content="", tool_calls=[{"name": "execute_analytics", "args": {}, "id": "execute"}])
    invalid = answer("共100行", "invalid")
    responses = [execution, invalid, answer("共{{sample_count}}行", "corrected")] if repair else [execution, *[answer("共100行", f"bad-{i}") for i in range(10)]]
    monkeypatch.setattr("app.modules.agents.runtime.create_model", lambda _: Model(responses=responses))

    @asynccontextmanager
    async def sessions():
        yield object()

    async def reserve(kind):
        calls.append(kind)

    async def execute():
        return {"verified": True, "calculation": {"sample_count": 100}}

    async def scenario():
        return await run_role(Settings(), sessions, None, task_id=uuid4(), owner_id=uuid4(), dataset_id=uuid4(),
            dataset_version_id=uuid4(), role="analyst", revision=1, attempt=1,
            payload={"plan": {"analysis_kind": "analytics", "operation": "describe"}}, schema=AnalysisResult,
            reserve_call=reserve, execute_analytics=execute)

    if repair:
        result = asyncio.run(scenario())
        assert result["data"]["claims"][0]["text"] == "共{{sample_count}}行"
        assert calls.count("model") == 3 and calls.count("tool") == 1
    else:
        with pytest.raises(AgentFailed) as failure:
            asyncio.run(scenario())
        assert failure.value.code == "role_model_budget_exceeded"
    assert any(isinstance(message, ToolMessage) and "数字必须使用结果字段占位符" in message.content
               for messages in requests for message in messages)


def test_contract_and_publication_checks_share_the_same_rejection():
    invalid = {"text": "共100行", "kind": "observation", "result_refs": ["sample_count"], "evidence_ids": []}
    with pytest.raises(ValidationError, match="数字必须使用结果字段占位符"):
        Claim.model_validate(invalid)
    assert "数字必须使用结果字段占位符" in check_claims({"claims": [invalid]}, {"sample_count": 100}, [])[0]


@pytest.mark.skipif(os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="真实隔离PostgreSQL发布边界")
def test_invalid_structured_numbers_never_reach_verifier_or_publish_report(tmp_path, monkeypatch):
    class Model(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    execution = AIMessage(content="", tool_calls=[{"name": "execute_analytics", "args": {}, "id": "execute"}])
    monkeypatch.setattr("app.modules.agents.runtime.create_model", lambda _: Model(responses=[
        execution, *[answer("共100行", f"invalid-{i}") for i in range(10)],
    ]))

    async def scenario():
        async with harness(tmp_path) as (owner, _, factory, settings, dataset, version):
            created = await owner.post("/api/v1/tasks", json={"question": "查看基础统计", "dataset_id": str(dataset.id),
                "dataset_version_id": str(version.id)}, headers={"Idempotency-Key": uuid4().hex})
            assert created.status_code == 201
            task_id = UUID(created.json()["id"])
            endpoint = "/api/v1/tasks/" + str(task_id)
            async with factory() as session, session.begin():
                task = await session.get(AnalysisTask, task_id)
                task.plan = {"analysis_kind": "analytics", "operation": "describe", "parameters": {"columns": ["金额"]}}
                task.status = "awaiting_approval"
            assert (await owner.post(endpoint + "/approve", json={"revision": 1})).status_code == 200
            assert await run_once(factory, settings, "invalid-structured-controlled")
            final = (await owner.get(endpoint)).json()
            assert final["status"] == "failed" and final["error_code"] == "role_model_budget_exceeded"
            assert (await owner.get("/api/v1/reports")).json()["total"] == 0
            async with factory() as session:
                steps = list(await session.scalars(select(TaskStep).where(TaskStep.task_id == task_id)))
                assert not any(step.kind in {"verification", "publication"} for step in steps)

    asyncio.run(scenario())
