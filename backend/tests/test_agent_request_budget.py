import asyncio
import json
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx2
import pytest
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import SecretStr

from app.core.config import Settings
from app.modules.agents import runtime
from app.modules.agents.contracts import AnalysisResult, Proposal
from app.modules.agents.errors import AgentFailed


@asynccontextmanager
async def sessions():
    yield object()


def settings():
    return Settings(dashscope_api_key=SecretStr("synthetic-test-key"),
                    bailian_base_url="https://provider.invalid/v1", model_tls_group="default")


def options(reserve):
    return dict(task_id=uuid4(), owner_id=uuid4(), dataset_id=uuid4(), dataset_version_id=uuid4(),
                role="planner", revision=1, attempt=1, payload={"question": "请明确分析目标"}, schema=Proposal, reserve_call=reserve)


def test_actual_chat_adapter_sends_expected_schema_and_parameters_to_memory_transport(monkeypatch):
    captured, reservations, estimates = [], [], []
    original = runtime.model_input_bytes

    def measure(request):
        amount = original(request)
        estimates.append((amount, [convert_to_openai_tool(item) for item in request.tools]))
        return amount

    monkeypatch.setattr(runtime, "model_input_bytes", measure)

    async def scenario():
        async def transport(request):
            body = json.loads(request.content)
            # 仅内存核对结构，不落盘或输出请求正文。
            assert request.url.path == "/v1/chat/completions"
            assert body["enable_thinking"] is False and body["tool_choice"] == "required"
            assert body.get("stream") in (None, False)
            assert body["tools"] == [*estimates[0][1], convert_to_openai_tool(Proposal)]
            assert estimates[0][0] + 4096 >= len(request.content)
            assert request.extensions["timeout"]["read"] == 60.0
            captured.append(True)
            return httpx2.Response(200, json={"id": "offline", "object": "chat.completion", "created": 0,
                "model": "qwen-plus", "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
                    "role": "assistant", "content": None, "tool_calls": [{"id": "proposal", "type": "function",
                        "function": {"name": "Proposal", "arguments": json.dumps({"status": "needs_input", "plan": None,
                            "questions": ["请明确分析目标"], "conflicts": []}, ensure_ascii=False)}}]}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20}})

        async with httpx2.AsyncClient(transport=httpx2.MockTransport(transport)) as client:
            monkeypatch.setattr(runtime, "provider_client_options", lambda _: {"http_async_client": client})

            async def reserve(kind):
                reservations.append(kind)

            result = await runtime.run_role(settings(), sessions, None, **options(reserve))
            assert result["data"]["status"] == "needs_input"

    asyncio.run(scenario())
    assert captured == [True] and reservations == ["model"]


def test_structured_schema_pushes_input_over_limit_before_reservation_or_transport(monkeypatch):
    configuration = settings()
    original = runtime.model_input_bytes
    measurements = []

    def exact_boundary(request):
        without_schema = original(request.override(response_format=None))
        with_schema = original(request)
        assert with_schema - without_schema > 5000
        configuration.model_max_input_tokens = without_schema + 4096
        measurements.append((with_schema, without_schema))
        return with_schema

    monkeypatch.setattr(runtime, "model_input_bytes", exact_boundary)

    async def scenario():
        async def forbidden_transport(request):
            pytest.fail("预算超限不能发送请求")

        async def forbidden_reserve(kind):
            pytest.fail("预算超限不能预留供应商调用")

        async with httpx2.AsyncClient(transport=httpx2.MockTransport(forbidden_transport)) as client:
            monkeypatch.setattr(runtime, "provider_client_options", lambda _: {"http_async_client": client})
            with pytest.raises(AgentFailed) as failure:
                await runtime.run_role(configuration, sessions, None, **options(forbidden_reserve))
            assert failure.value.code == "model_input_limit"

    asyncio.run(scenario())
    assert len(measurements) == 1


def test_each_analyst_turn_budgets_only_effective_execution_or_structured_tools(monkeypatch):
    expected_names, reservations = [], []
    original = runtime.model_input_bytes

    def measure(request):
        names = [item.name for item in request.tools]
        if request.response_format is not None:
            names += [spec.name for spec in request.response_format.schema_specs]
        expected_names.append(names)
        return original(request)

    monkeypatch.setattr(runtime, "model_input_bytes", measure)

    async def scenario():
        async def transport(request):
            body = json.loads(request.content)
            turn = len(expected_names)
            names = [item["function"]["name"] for item in body["tools"]]
            assert names == expected_names[-1] == (["execute_analytics"] if turn == 1 else ["AnalysisResult"])
            if turn == 1:
                assert body["tool_choice"] == {"type": "function", "function": {"name": "execute_analytics"}}
                name, arguments = "execute_analytics", {}
            else:
                name, arguments = "AnalysisResult", {"title": "实际样本", "claims": [{"text": "样本{{sample_count}}",
                    "kind": "observation", "result_refs": ["sample_count"], "evidence_ids": []}]}
            return httpx2.Response(200, json={"id": f"offline-{turn}", "object": "chat.completion", "created": 0,
                "model": "qwen-plus", "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
                    "role": "assistant", "content": None, "tool_calls": [{"id": f"call-{turn}", "type": "function",
                        "function": {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)}}]}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20}})

        async def reserve(kind):
            reservations.append(kind)

        async def execute():
            return {"verified": True, "calculation": {"sample_count": 3}}

        async with httpx2.AsyncClient(transport=httpx2.MockTransport(transport)) as client:
            monkeypatch.setattr(runtime, "provider_client_options", lambda _: {"http_async_client": client})
            arguments = {**options(reserve), "role": "analyst", "schema": AnalysisResult, "execute_analytics": execute}
            result = await runtime.run_role(settings(), sessions, None, **arguments)
            assert result["tool_calls"][0]["tool"] == "execute_analytics"

    asyncio.run(scenario())
    assert expected_names == [["execute_analytics"], ["AnalysisResult"]]
    assert reservations == ["model", "tool", "model"]


def test_real_adapter_timeout_chain_is_bounded_and_contains_no_exception_text(monkeypatch, caplog):
    sent, reserved = [], []

    async def scenario():
        async def transport(request):
            sent.append(True)
            raise httpx2.ReadTimeout("private-network-secret", request=request)

        async def reserve(kind):
            reserved.append(kind)

        async with httpx2.AsyncClient(transport=httpx2.MockTransport(transport)) as client:
            monkeypatch.setattr(runtime, "provider_client_options", lambda _: {"http_async_client": client})
            with pytest.raises(AgentFailed) as failure:
                await runtime.run_role(settings(), sessions, None, **options(reserve))
            assert failure.value.code == "model_timeout"

    asyncio.run(scenario())
    assert "OpenAITimeoutError->APITimeoutError->ReadTimeout" in caplog.text
    assert "private-network-secret" not in caplog.text and "provider.invalid" not in caplog.text
    assert sent == [True] and reserved == ["model"]
    errors = [RuntimeError("private") for _ in range(8)]
    for left, right in zip(errors, errors[1:]):
        left.__cause__ = right
    assert len(runtime.exception_type_chain(errors[0])) == 6
    errors[1].__cause__ = errors[0]
    assert len(runtime.exception_type_chain(errors[0])) == 2
