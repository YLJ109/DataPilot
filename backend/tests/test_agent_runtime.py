import asyncio
import json
import os
import selectors
import sys
from contextlib import asynccontextmanager
from uuid import uuid4

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from task_support import PLAN

from app.core.checkpoint import open_checkpointer
from app.core.config import Settings
from app.modules.agents.contracts import AnalysisResult, Proposal
from app.modules.agents.runtime import run_role


class ToolModel(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def test_analyst_must_execute_before_structured_completion(monkeypatch):
    choices = []

    class CapturingModel(ToolModel):
        def bind_tools(self, tools, **kwargs):
            choices.append(kwargs.get("tool_choice"))
            return self

    model = CapturingModel(responses=[
        AIMessage(content="", tool_calls=[{"name": "execute_analysis", "args": {"code": "test"}, "id": "exec"}]),
        AIMessage(content="", tool_calls=[{"name": "AnalysisResult", "args": {
            "title": "验收", "claims": [{"text": "销售额{{baseline_total}}", "kind": "observation", "result_refs": ["baseline_total"]}],
        }, "id": "answer"}]),
    ])
    monkeypatch.setattr("app.modules.agents.runtime.create_model", lambda _: model)

    async def scenario():
        async def reserve(kind):
            return None

        async def execute(code):
            return {"verified": True}

        await run_role(Settings(), sessions, None, task_id=uuid4(), owner_id=uuid4(),
            dataset_id=uuid4(), dataset_version_id=uuid4(), role="analyst", revision=1,
            attempt=1, payload={}, schema=AnalysisResult, reserve_call=reserve, execute_code=execute)
    asyncio.run(scenario())
    assert choices[0] == {"type": "function", "function": {"name": "execute_analysis"}}
    assert choices[1] != choices[0]


@asynccontextmanager
async def sessions():
    yield object()


async def scenario(saver, settings, monkeypatch):
    model = ToolModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {"name": "dataset_overview", "args": {}, "id": "call-data"}
                ],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "Proposal",
                        "args": {"status": "ready", "plan": PLAN, "questions": []},
                        "id": "call-plan",
                    }
                ],
            ),
        ]
    )
    monkeypatch.setattr("app.modules.agents.runtime.create_model", lambda _: model)

    async def fake_tool(*args):
        return {"columns": ["日期", "金额", "区域"]}

    monkeypatch.setattr("app.modules.agents.runtime.execute_tool", fake_tool)
    counts = {"model": 0, "tool": 0}

    async def reserve(kind):
        counts[kind] += 1

    task_id = uuid4()
    options = dict(
        task_id=task_id,
        owner_id=uuid4(),
        dataset_id=uuid4(),
        dataset_version_id=uuid4(),
        role="planner",
        revision=1,
        attempt=1,
        payload={"question": "test"},
        schema=Proposal,
        reserve_call=reserve,
    )
    first = await run_role(settings, sessions, saver, **options)
    assert first["data"]["plan"]["amount_column"] == "金额"
    assert counts["model"] == 2
    assert counts["tool"] >= 1
    before = dict(counts)
    second = await run_role(settings, sessions, saver, **options)
    assert second == first
    assert counts == before
    return f"task:{task_id}:r1:planner:a1"


def test_real_create_agent_tool_loop_and_completed_checkpoint_reuse(monkeypatch):
    asyncio.run(scenario(InMemorySaver(), Settings(), monkeypatch))


def test_invalid_tool_json_is_not_executed_and_gets_one_correction(monkeypatch):
    class CheckingModel(ToolModel):
        async def _agenerate(self, messages, **kwargs):
            # 百炼拒绝历史消息中损坏的 function.arguments；重发前必须移除。
            assert not any(
                getattr(message, "invalid_tool_calls", []) for message in messages
            )
            return await super()._agenerate(messages, **kwargs)

    async def run():
        model = CheckingModel(
            responses=[
                AIMessage(
                    content="",
                    invalid_tool_calls=[
                        {
                            "name": "Proposal",
                            "args": '{"status":',
                            "id": "broken",
                            "error": "invalid JSON",
                        }
                    ],
                ),
                AIMessage(content=json.dumps({"status": "ready", "plan": PLAN, "questions": []})),
            ]
        )
        monkeypatch.setattr("app.modules.agents.runtime.create_model", lambda _: model)
        counts = []

        async def reserve(kind):
            counts.append(kind)

        result = await run_role(
            Settings(),
            sessions,
            InMemorySaver(),
            task_id=uuid4(),
            owner_id=uuid4(),
            dataset_id=uuid4(),
            dataset_version_id=uuid4(),
            role="planner",
            revision=1,
            attempt=1,
            payload={"question": "test"},
            schema=Proposal,
            reserve_call=reserve,
        )
        assert result["data"]["status"] == "ready"
        assert counts.count("model") == 2
        assert not any(item["tool"] == "broken" for item in result["tool_calls"])

    asyncio.run(run())


@pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1",
    reason="需要真实 PostgreSQL checkpoint",
)
def test_postgres_checkpoint_serialization_and_reuse(monkeypatch):
    async def run():
        async with open_checkpointer(Settings()) as saver:
            thread = await scenario(saver, Settings(), monkeypatch)
            await saver.adelete_thread(thread)

    asyncio.run(
        run(),
        loop_factory=(lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()))
        if sys.platform == "win32"
        else None,
    )
