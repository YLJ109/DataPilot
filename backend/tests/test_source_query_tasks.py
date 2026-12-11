import asyncio
import os
from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from task_support import harness

from app.core.config import Settings
from app.core.exception_handlers import ApiError
from app.modules.agents.contracts import SourceQueryProposal
from app.modules.agents.runtime import run_role
from app.modules.sources.models import DataSource
from app.modules.tasks.models import AnalysisTask
from app.modules.tasks.source_query import validate_query_plan
from app.modules.tasks.worker import run_once

TABLES = [{"schema_name": "public", "table_name": "orders"}]
QUERY = {"analysis_kind": "source_query", "sql": "SELECT amount FROM public.orders", "tables": TABLES,
         "definition": "读取订单金额明细", "limitations": ["不推断未读取的数据"]}


def test_source_query_declared_physical_tables_cannot_hide_ast_references():
    assert validate_query_plan(QUERY, TABLES).sql == QUERY["sql"]
    with pytest.raises(ApiError, match="query_table_mismatch"):
        validate_query_plan({**QUERY, "tables": [{"schema_name": "public", "table_name": "other"}]}, TABLES)
    with pytest.raises(ApiError):
        validate_query_plan({**QUERY, "sql": "DELETE FROM public.orders"}, TABLES)


def test_source_planner_runs_existing_agent_framework_and_budget(monkeypatch):
    calls = []

    class Model(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    model = Model(responses=[AIMessage(content="", tool_calls=[{
        "name": "SourceQueryProposal", "id": "proposal",
        "args": {"status": "ready", "plan": QUERY, "questions": []},
    }])])
    monkeypatch.setattr("app.modules.agents.runtime.create_model", lambda settings: model)

    @asynccontextmanager
    async def sessions():
        yield SimpleNamespace()

    async def reserve(kind):
        calls.append(kind)

    result = asyncio.run(run_role(Settings(), sessions, None, task_id=uuid4(), owner_id=uuid4(),
        dataset_id=uuid4(), dataset_version_id=None, role="source_planner", revision=1, attempt=1,
        payload={"question": "读取订单金额", "tables": TABLES}, schema=SourceQueryProposal, reserve_call=reserve))
    assert result["data"]["plan"] == QUERY and calls == ["model"]


@pytest.mark.skipif(os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="需要隔离PostgreSQL")
@pytest.mark.parametrize("mode", ["ready", "revoked", "cancelled", "budget"])
def test_source_task_requires_sql_confirmation_then_frozen_analysis_confirmation(tmp_path, monkeypatch, mode):
    snapshots, roles, metadata_reads = [], [], []
    frozen_version = None

    async def metadata(session, owner_id, source_id, settings):
        from app.modules.sources.service import owned

        async with session.begin():
            source = await owned(session, owner_id, source_id)
        metadata_reads.append(source.id)
        return [{**table, "columns": [{"column_name": "amount", "data_type": "numeric", "is_nullable": "YES"}]} for table in source.allowed_tables]

    async def freeze(session, owner_id, source_id, dataset_id, sql, tables, settings, *, idempotency_key):
        snapshots.append((sql, tables, idempotency_key))
        return frozen_version

    async def role(*args, **kwargs):
        roles.append(kwargs["role"])
        await kwargs["reserve_call"]("model")
        if kwargs["role"] == "source_planner":
            assert set(kwargs["payload"]) == {"question", "conversation", "tables"}
            assert kwargs["payload"]["tables"][0]["columns"][0]["column_name"] == "amount"
            return {"data": {"status": "ready", "plan": QUERY, "questions": []}}
        if kwargs["role"] == "planner":
            return {"data": {"status": "ready", "plan": {"analysis_kind": "analytics", "operation": "describe",
                "parameters": {"columns": ["金额"]}, "evidence_ids": [], "limitations": []}, "questions": []}}
        if kwargs["role"] == "analyst":
            result = await kwargs["execute_analytics"]()
            return {"data": {"title": "查询快照描述", "claims": [{"text": "样本{{sample_count}}", "kind": "observation",
                "result_refs": ["sample_count"], "evidence_ids": []}]}, "model": "controlled",
                "tool_calls": [{"tool": "execute_analytics", "result": result}]}
        return {"data": {"status": "passed", "issues": []}}

    monkeypatch.setattr("app.modules.tasks.source_query.owned_metadata", metadata)
    monkeypatch.setattr("app.modules.sources.query.freeze_query", freeze)
    monkeypatch.setattr("app.modules.tasks.pipeline.run_role", role)
    async def forbidden_cleanup(*args, **kwargs):
        raise AssertionError("只读源查询取消不能要求销售容器清理")
    monkeypatch.setattr("app.modules.execution.client.stop_task_executions", forbidden_cleanup)

    async def scenario():
        nonlocal frozen_version
        async with harness(tmp_path) as (owner, other, factory, settings, dataset, version):
            frozen_version = version
            if mode == "budget":
                settings.task_max_model_calls = 0
            async with factory() as session, session.begin():
                source = DataSource(owner_id=dataset.owner_id, name="受控来源", host="private-host", port=5432,
                    database="private-db", username="private-user", encrypted_password="private-secret", ssl_mode="require", allowed_tables=TABLES)
                session.add(source)
                await session.flush()
                source_id = source.id
            payload = {"question": "请描述订单金额", "dataset_id": str(dataset.id), "source_id": str(source_id)}
            headers = {"Idempotency-Key": uuid4().hex}
            assert (await other.post("/api/v1/tasks", json=payload, headers=headers)).status_code == 404
            assert (await owner.post("/api/v1/tasks", json={**payload, "dataset_version_id": str(version.id)}, headers=headers)).status_code == 422
            created = await owner.post("/api/v1/tasks", json=payload, headers=headers)
            assert created.status_code == 201, created.text
            assert created.json()["dataset_version_id"] is None
            endpoint = "/api/v1/tasks/" + created.json()["id"]
            assert (await owner.post("/api/v1/tasks", json=payload, headers=headers)).status_code == 200
            assert await run_once(factory, settings, "source-test")
            pending = (await owner.get(endpoint)).json()
            if mode == "budget":
                assert pending["status"] == "failed" and pending["error_code"] == "call_budget_exceeded"
                assert snapshots == []
                return
            assert pending["phase"] == "query_approval" and pending["plan"] == QUERY
            assert snapshots == []
            edited = await owner.put(endpoint + "/plan", json={"revision": 1, "plan": QUERY})
            assert edited.status_code == 200 and edited.json()["plan_revision"] == 2
            assert (await owner.post(endpoint + "/approve", json={"revision": 1})).status_code == 409
            assert (await owner.post(endpoint + "/approve", json={"revision": 2})).status_code == 200
            if mode in {"revoked", "cancelled"}:
                async with factory() as session, session.begin():
                    if mode == "revoked":
                        source = await session.get(DataSource, source_id)
                        source.allowed_tables = []
                    else:
                        task = await session.get(AnalysisTask, UUID(created.json()["id"]))
                        task.status = "cancelling"
            assert await run_once(factory, settings, "source-test")
            frozen = (await owner.get(endpoint)).json()
            if mode in {"revoked", "cancelled"}:
                assert frozen["status"] == ("failed" if mode == "revoked" else "cancelled"), frozen
                assert snapshots == [] and frozen["dataset_version_id"] is None
                return
            assert frozen["status"] == "pending" and frozen["dataset_version_id"] == str(version.id)
            assert frozen["plan_revision"] == 3 and frozen["approved_revision"] is None and frozen["plan"] is None
            assert len(snapshots) == 1 and snapshots[0][2].endswith(":query:r2")
            assert len(metadata_reads) == 2
            assert await run_once(factory, settings, "source-test")
            pending = (await owner.get(endpoint)).json()
            assert pending["status"] == "awaiting_approval" and pending["plan"]["analysis_kind"] == "analytics"
            assert (await owner.get("/api/v1/reports")).json()["total"] == 0
            assert (await owner.post(endpoint + "/approve", json={"revision": 3})).status_code == 200
            assert await run_once(factory, settings, "source-test")
            final = (await owner.get(endpoint)).json()
            assert final["status"] == "succeeded", final
            assert final["model_call_count"] == 4 and len(snapshots) == 1
            assert roles == ["source_planner", "planner", "analyst", "verifier"]
            assert "private-secret" not in str(final) and "private-host" not in str(final)
            async with factory() as session:
                stored = await session.get(AnalysisTask, UUID(final["id"]))
                assert stored.source_id == source_id

    asyncio.run(scenario())
