"""Verify the actual agent request uses one appropriate evidence contract."""

import asyncio
import json
from contextlib import asynccontextmanager
from uuid import uuid4

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.core.config import Settings
from app.modules.agents.contracts import VerificationResult
from app.modules.agents.runtime import run_role


@pytest.mark.parametrize("operation", ["describe", "correlation", "anomalies", "forecast", None])
@pytest.mark.parametrize("status", ["passed", "failed", "unknown"])
def test_verifier_request_has_only_the_matching_evidence_contract(monkeypatch, operation, status):
    requests = []

    class Model(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

        async def _agenerate(self, messages, *args, **kwargs):
            requests.append(messages)
            return await super()._agenerate(messages, *args, **kwargs)

    issues = [] if status == "passed" else [{"category": "unsupported", "message": "无法支持该结论"}]
    model = Model(responses=[AIMessage(content="", tool_calls=[{
        "name": "VerificationResult", "args": {"status": status, "issues": issues}, "id": "review",
    }])])
    monkeypatch.setattr("app.modules.agents.runtime.create_model", lambda _: model)

    @asynccontextmanager
    async def sessions():
        yield object()

    async def reserve(kind):
        assert kind == "model"

    plan = {"analysis_kind": "analytics", "operation": operation} if operation else {"metric_kind": "sales"}
    output = asyncio.run(run_role(
        Settings(), sessions, None, task_id=uuid4(), owner_id=uuid4(),
        dataset_id=uuid4(), dataset_version_id=uuid4(), role="verifier", revision=1,
        attempt=1, payload={"plan": plan, "question": "统计订单数和均值。\n用户补充：按非空编号去重，均值按有效数值记录，缺失不填零。"}, schema=VerificationResult, reserve_call=reserve,
    ))
    system = next(message.content for message in requests[0] if isinstance(message, SystemMessage))
    if operation:
        assert "有限程序检查" in system
        assert "不是独立重算统计公式" in system
        assert "对完整原始输入按整数分独立汇总" not in system
        assert "不要求销售基期" in system
        assert "distinct_count不需要源列唯一" in system
        assert "不再要求完整客单价" in system
        assert "仍返回unknown并指出冲突" in system
    else:
        assert "对完整原始输入按整数分独立汇总" in system
        assert "有限程序检查" not in system
    user = next(message for message in requests[0] if isinstance(message, HumanMessage))
    received = json.loads(user.content)
    assert received["question"] == "统计订单数和均值。\n用户补充：按非空编号去重，均值按有效数值记录，缺失不填零。"
    assert received["plan"] == plan
    assert "unknown，不默认通过" in system
    assert output["data"] == {"status": status, "issues": [dict(item, claim_index=None) for item in issues]}
