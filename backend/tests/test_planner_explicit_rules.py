import asyncio
from contextlib import asynccontextmanager
from uuid import uuid4

from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, SystemMessage

from app.core.config import Settings
from app.modules.agents.contracts import Proposal
from app.modules.agents.runtime import run_role
from app.modules.analytics.service import describe
from app.modules.validation.plan import validate_plan_columns


def test_planner_request_and_describe_contract_keep_explicit_rules_without_extra_prerequisites(monkeypatch):
    requests = []
    plan = {"analysis_kind": "analytics", "operation": "describe", "parameters": {"columns": ["编号", "数值"]}}

    class Model(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

        async def _agenerate(self, messages, *args, **kwargs):
            requests.append(messages)
            return await super()._agenerate(messages, *args, **kwargs)

    monkeypatch.setattr("app.modules.agents.runtime.create_model", lambda _: Model(responses=[
        AIMessage(content="", tool_calls=[{"name": "Proposal", "id": "explicit", "args": {"status": "ready", "plan": plan, "questions": []}}]),
    ]))

    @asynccontextmanager
    async def sessions():
        yield object()

    async def reserve(kind):
        assert kind == "model"

    payload = {"question": "编号按非空文本去重；均值按有效数值记录计算，其他记录保留原状。", "profile": {"columns": ["编号", "数值", "状态"]}}
    result = asyncio.run(run_role(Settings(), sessions, None, task_id=uuid4(), owner_id=uuid4(), dataset_id=uuid4(),
        dataset_version_id=uuid4(), role="planner", revision=1, attempt=1, payload=payload, schema=Proposal, reserve_call=reserve))
    parsed = Proposal.model_validate(result["data"])
    assert parsed.status == "ready" and parsed.questions == []
    validate_plan_columns(parsed.plan, payload["profile"], {})
    system = next(message.content for message in requests[0] if isinstance(message, SystemMessage))
    assert "不要求整列原本唯一" in system and "零是有效值" in system
    assert "不擅自增加过滤" in system and "不将缺失填成零" in system
    assert "不猜测币种" in system
    rows = [{"编号": "a", "数值": "0", "状态": "退款"}, {"编号": "a", "数值": "20", "状态": "正常"},
            {"编号": "b", "数值": "", "状态": "正常"}, {"编号": " ", "数值": "10", "状态": "异常"}]
    statistics = describe(rows, plan["parameters"])
    assert statistics["columns"]["编号"]["distinct_count"] == 2
    assert statistics["columns"]["数值"]["numeric_count"] == 3
    assert statistics["columns"]["数值"]["mean"] == 10
    assert statistics["columns"]["数值"]["excluded"]["missing"] == 1
