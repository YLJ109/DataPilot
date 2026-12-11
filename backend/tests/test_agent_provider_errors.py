import asyncio
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from openai import APIConnectionError, APITimeoutError

from app.core.config import Settings
from app.modules.agents.contracts import Proposal
from app.modules.agents.errors import AgentFailed
from app.modules.agents.runtime import run_role


@pytest.mark.parametrize("timeout", [True, False])
def test_real_agent_framework_classifies_provider_failure_without_sensitive_logs(monkeypatch, caplog, timeout):
    calls = []
    request = httpx.Request("POST", "https://private-provider.invalid/private-path", headers={"Authorization": "private-secret"})
    error = APITimeoutError(request=request) if timeout else APIConnectionError(request=request)
    if timeout:
        error.__cause__ = httpx.ReadTimeout("private-network-detail", request=request)

    class Model(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

        async def _agenerate(self, *args, **kwargs):
            raise error

    monkeypatch.setattr("app.modules.agents.runtime.create_model", lambda settings: Model(responses=[]))

    @asynccontextmanager
    async def sessions():
        yield object()

    async def reserve(kind):
        calls.append(kind)

    with pytest.raises(AgentFailed) as failure:
        asyncio.run(run_role(Settings(), sessions, None, task_id=uuid4(), owner_id=uuid4(), dataset_id=uuid4(),
            dataset_version_id=uuid4(), role="planner", revision=1, attempt=1, payload={}, schema=Proposal, reserve_call=reserve))
    assert failure.value.code == ("model_timeout" if timeout else "model_unavailable")
    assert calls == ["model"]
    assert type(error).__name__ in caplog.text
    if timeout:
        assert "type_chain=APITimeoutError->ReadTimeout" in caplog.text
    assert "private-" not in caplog.text and "private-" not in failure.value.message
