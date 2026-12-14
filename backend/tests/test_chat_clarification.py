"""无目标澄清的契约与真实Agent框架/PG流程；受控模型，无供应商请求。"""

import asyncio
import os
from uuid import uuid4

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from pydantic import ValidationError
from task_support import PLAN, harness

from app.modules.agents.contracts import Proposal, SourceQueryProposal
from app.modules.tasks.worker import run_once


@pytest.mark.parametrize(
    "schema,plan",
    [
        (Proposal, PLAN),
        (
            SourceQueryProposal,
            {
                "analysis_kind": "source_query",
                "sql": "SELECT amount FROM approved.sales",
                "tables": [{"schema_name": "approved", "table_name": "sales"}],
                "definition": "读取金额",
            },
        ),
    ],
)
def test_clarification_cannot_carry_an_approval_plan(schema, plan):
    assert schema(status="needs_input", questions=["你想了解什么？"]).plan is None
    with pytest.raises(ValidationError, match="待澄清"):
        schema(status="needs_input", questions=["你想了解什么？"], plan=plan)
    assert schema(status="ready", plan=plan).plan is not None


@pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="需要真实独立PG schema"
)
def test_greeting_clarification_continues_in_same_task_without_inventing_plan(
    tmp_path, monkeypatch
):
    captured = []

    class Model(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            captured.append(messages)
            return super()._generate(
                messages, stop=stop, run_manager=run_manager, **kwargs
            )

    model = Model(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "clarify",
                        "name": "Proposal",
                        "args": {
                            "status": "needs_input",
                            "plan": None,
                            "questions": ["你好！你想从这份数据中了解什么？"],
                            "conflicts": [],
                        },
                    }
                ],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "plan",
                        "name": "Proposal",
                        "args": {
                            "status": "ready",
                            "plan": PLAN,
                            "questions": [],
                            "conflicts": [],
                        },
                    }
                ],
            ),
        ]
    )
    monkeypatch.setattr("app.modules.agents.runtime.create_model", lambda _: model)

    async def scenario():
        async with harness(tmp_path) as (
            owner,
            other,
            factory,
            settings,
            dataset,
            version,
        ):
            created = await owner.post(
                "/api/v1/tasks",
                json={
                    "question": "你能做什么",
                    "dataset_id": str(dataset.id),
                    "dataset_version_id": str(version.id),
                },
                headers={"Idempotency-Key": uuid4().hex},
            )
            assert created.status_code == 201, created.text
            endpoint = "/api/v1/tasks/" + created.json()["id"]
            assert await run_once(factory, settings, "clarification-only")
            response = (await owner.get(endpoint)).json()
            assert (
                response["status"] == "awaiting_input"
                and response["phase"] == "clarification"
            )
            assert response["plan"] is None and response["approved_revision"] is None
            assert any(
                "你想从这份数据" in item["content"] for item in response["messages"]
            )
            assert (
                await owner.post(endpoint + "/approve", json={"revision": 1})
            ).status_code == 409
            assert (await other.get(endpoint)).status_code == 404
            followup = (
                "比较2026年第二季度与第三季度人民币销售额，按区域拆分，不扣退款与折扣"
            )
            answer = await owner.post(
                endpoint + "/messages",
                json={"revision": 1, "content": followup, "client_id": str(uuid4())},
            )
            assert answer.status_code == 200, answer.text
            assert answer.json()["plan_revision"] == 2
            assert await run_once(factory, settings, "clarification-only")
            response = (await owner.get(endpoint)).json()
            assert (
                response["status"] == "awaiting_approval"
                and response["approved_revision"] is None
            )
            assert response["plan"]["amount_column"] == "金额"
            assert (
                "你能做什么" in response["question"]
                and followup in response["question"]
            )
            assert response["usage"]["model_calls"] == 2

    asyncio.run(scenario())
    assert len(captured) == 2
    system = str(captured[0][0].content)
    assert "plan=null" in system and "完整conversation" in system
    assert "按区域呢" in system
    assert any("比较2026年" in str(message.content) for message in captured[1])


@pytest.mark.parametrize(
    "question, expected",
    [
        ("你好", True),
        (" 您好！ ", True),
        ("ＨＩ!", True),
        ("hello.", True),
        ("你好，帮我分析销售额", False),
        ("hi, compare revenue", False),
        ("按区域呢", False),
        ("你好世界", False),
        ("hello world", False),
    ],
)
def test_only_exact_standalone_greetings_are_short_circuited(question, expected):
    from app.modules.tasks.service import standalone_greeting

    assert standalone_greeting(question) is expected


@pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="真实隔离PG"
)
def test_standalone_greeting_is_immediate_idempotent_and_keeps_authorization_and_limits(
    tmp_path, monkeypatch
):
    from app.modules.tasks import pipeline

    async def scenario():
        async with harness(tmp_path) as (
            owner,
            other,
            factory,
            settings,
            dataset,
            version,
        ):
            key = uuid4().hex
            payload = {
                "question": "你好！",
                "dataset_id": str(dataset.id),
                "dataset_version_id": str(version.id),
            }
            created = await owner.post(
                "/api/v1/tasks", json=payload, headers={"Idempotency-Key": key}
            )
            assert created.status_code == 201, created.text
            endpoint = "/api/v1/tasks/" + created.json()["id"]
            current = (await owner.get(endpoint)).json()
            assert (
                current["status"] == "awaiting_input"
                and current["phase"] == "clarification"
            )
            assert current["plan"] is None and current["approved_revision"] is None
            assert current["usage"]["model_calls"] == 0 and current["steps"] == []
            assert (
                len(current["messages"]) == 2
                and "你想从这份数据" in current["messages"][1]["content"]
            )
            assert not await run_once(factory, settings, "no-greeting-queue")
            replay = await owner.post(
                "/api/v1/tasks", json=payload, headers={"Idempotency-Key": key}
            )
            assert (
                replay.status_code == 200
                and replay.json()["id"] == created.json()["id"]
            )
            assert len((await owner.get(endpoint)).json()["messages"]) == 2
            assert (
                await owner.post(endpoint + "/approve", json={"revision": 1})
            ).status_code == 409
            assert (await other.get(endpoint)).status_code == 404
            foreign = await other.post(
                "/api/v1/tasks", json=payload, headers={"Idempotency-Key": uuid4().hex}
            )
            assert foreign.status_code == 422
            calls = []

            async def planner(*args, **kwargs):
                calls.append(kwargs)
                return {
                    "data": {
                        "status": "ready",
                        "plan": PLAN,
                        "questions": [],
                        "conflicts": [],
                    }
                }

            monkeypatch.setattr(pipeline, "run_role", planner)
            followup = "比较2026年第二季度和第三季度销售额，人民币，按区域"
            sent = await owner.post(
                endpoint + "/messages",
                json={"revision": 1, "content": followup, "client_id": str(uuid4())},
            )
            assert sent.status_code == 200 and sent.json()["status"] == "pending"
            assert await run_once(factory, settings, "greeting-followup")
            current = (await owner.get(endpoint)).json()
            assert (
                current["status"] == "awaiting_approval"
                and current["plan_revision"] == 2
            )
            assert len(calls) == 1 and followup in calls[0]["payload"]["question"]
            assert "你好" in calls[0]["payload"]["question"]
            # The exact matcher is not applied to an existing conversation turn.
            sent = await owner.post(
                endpoint + "/messages",
                json={"revision": 2, "content": "你好", "client_id": str(uuid4())},
            )
            assert sent.status_code == 200 and sent.json()["status"] == "pending"
            settings.user_max_open_tasks = 1
            limited = await owner.post(
                "/api/v1/tasks", json=payload, headers={"Idempotency-Key": uuid4().hex}
            )
            assert limited.status_code == 429

    asyncio.run(scenario())
