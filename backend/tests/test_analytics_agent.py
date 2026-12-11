import asyncio
import hashlib
import os
from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import uuid4

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from pydantic import ValidationError
from task_support import harness

from app.core.config import Settings
from app.modules.agents.contracts import AnalysisResult, AnalyticsPlan, Proposal
from app.modules.agents.runtime import run_role
from app.modules.analytics import service
from app.modules.analytics.validation import validate_result
from app.modules.artifacts.models import Artifact
from app.modules.datasets.models import DatasetVersion
from app.modules.datasets.parser import inspect_csv
from app.modules.reports.rendering import render_export
from app.modules.tasks.models import AnalysisTask
from app.modules.tasks.worker import run_once
from app.modules.validation.checks import check_claims, render_claims


def test_analytics_plan_and_parameters_are_strict_and_sales_shape_is_unchanged():
    value = {"analysis_kind": "analytics", "operation": "describe", "parameters": {"columns": ["净额.CNY"]}}
    assert isinstance(Proposal(status="ready", plan=value).plan, AnalyticsPlan)
    with pytest.raises(ValidationError):
        AnalyticsPlan.model_validate({**value, "operation": "forecast"})
    with pytest.raises(ValidationError):
        AnalyticsPlan.model_validate({**value, "parameters": {"columns": ["a"], "sql": "select"}})


def test_generic_references_support_json_pointer_and_export_without_sales_fields():
    result = {"columns": {"净额.CNY": {"mean": 0}}, "sample_count": 3, "limitations": ["=unsafe"]}
    candidate = {"title": "统计", "claims": [{"text": "平均值{{/columns/净额.CNY/mean}}", "kind": "observation",
                                               "result_refs": ["/columns/净额.CNY/mean"], "evidence_ids": []}]}
    assert check_claims(candidate, result, []) == []
    rendered = render_claims(candidate, result)
    assert rendered["claims"][0]["text"] == "平均值0"
    content = {"analysis_kind": "analytics", "calculation": result, "plan": {"operation": "describe"},
               "analysis": rendered, "validation": {"method": "analytics-invariants-v1"}}
    html, _ = render_export("<script>bad</script>", content, "html")
    assert "<script>bad</script>" not in html and "&lt;script&gt;" in html
    assert "基期" not in html
    csv, _ = render_export("统计", content, "csv")
    assert "'=unsafe" in csv


def test_analytics_invariants_reject_bad_counts_and_claim_limited_coverage():
    rows = [{"x": "0"}, {"x": "1"}, {"x": "2"}]
    plan = {"operation": "describe", "parameters": {"columns": ["x"]}}
    result = service.describe(rows, plan["parameters"])
    checks = validate_result(rows, plan, result)
    assert checks["passed"] and checks["method"] == "analytics-invariants-v1"
    assert "未独立重算" in checks["limitations"][0]
    result["columns"]["x"]["numeric_count"] += 1
    assert not validate_result(rows, plan, result)["passed"]


def test_real_agent_framework_forces_controlled_analytics_tool(monkeypatch):
    choices, executions = [], []

    class Model(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            choices.append(kwargs.get("tool_choice"))
            return self

    model = Model(responses=[
        AIMessage(content="", tool_calls=[{"name": "execute_analytics", "args": {}, "id": "run"}]),
        AIMessage(content="", tool_calls=[{"name": "AnalysisResult", "args": {"title": "统计", "claims": [
            {"text": "样本{{sample_count}}", "kind": "observation", "result_refs": ["sample_count"]},
        ]}, "id": "finish"}]),
    ])
    monkeypatch.setattr("app.modules.agents.runtime.create_model", lambda settings: model)

    @asynccontextmanager
    async def sessions():
        yield SimpleNamespace()

    async def reserve(kind):
        return None

    async def controlled():
        executions.append(True)
        return {"verified": True, "calculation": {"sample_count": 3}}

    result = asyncio.run(run_role(Settings(), sessions, None, task_id=uuid4(), owner_id=uuid4(), dataset_id=uuid4(),
        dataset_version_id=uuid4(), role="analyst", revision=1, attempt=1, payload={}, schema=AnalysisResult,
        reserve_call=reserve, execute_analytics=controlled))
    assert executions == [True]
    assert choices[0] == {"type": "function", "function": {"name": "execute_analytics"}}
    assert result["tool_calls"][0]["tool"] == "execute_analytics"


@pytest.mark.skipif(os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="需要真实PostgreSQL隔离任务测试")
@pytest.mark.parametrize("operation", ["describe", "correlation", "anomalies", "forecast", "unexecuted", "wrong_tool", "unknown", "repair", "repair_unexecuted", "cancel"])
def test_generic_task_uses_existing_confirmation_review_and_publication(tmp_path, monkeypatch, operation):
    actual = operation if operation in {"describe", "correlation", "anomalies", "forecast"} else "describe"
    parameters = {"describe": {"columns": ["x"]}, "correlation": {"x_column": "x", "y_column": "y"},
                  "anomalies": {"column": "x"}, "forecast": {"date_column": "date", "value_column": "x", "frequency": "day", "horizon": 2}}[actual]
    plan = AnalyticsPlan(operation=actual, parameters=parameters).model_dump(mode="json")
    roles = []

    async def role(*args, **kwargs):
        roles.append(kwargs["role"])
        if kwargs["role"] == "planner":
            return {"data": {"status": "ready", "plan": plan, "questions": []}}
        if kwargs["role"] == "analyst":
            assert kwargs["execute_code"] is None
            execution = await kwargs["execute_analytics"]()
            return {"data": {"title": "通用统计", "claims": [{"text": "实际样本{{sample_count}}", "kind": "observation",
                "result_refs": ["sample_count"], "evidence_ids": []}]}, "model": "controlled-test",
                "tool_calls": [] if operation == "unexecuted" or (operation == "repair_unexecuted" and kwargs["attempt"] == 2)
                else [{"tool": "execute_analysis" if operation == "wrong_tool" else "execute_analytics", "result": execution}]}
        assert kwargs["payload"]["independent_validation"]["method"] == "analytics-invariants-v1"
        assert "previous_tool_calls" not in kwargs["payload"]
        failed = operation == "unknown" or (operation in {"repair", "repair_unexecuted"} and kwargs["attempt"] == 1)
        return {"data": {"status": "unknown" if failed else "passed", "issues": []}}

    async def forbidden_sandbox(*args, **kwargs):
        raise AssertionError("通用程序工具不应调用销售沙箱或执行器租约")

    monkeypatch.setattr("app.modules.tasks.pipeline.run_role", role)
    monkeypatch.setattr("app.modules.tasks.pipeline.execute", forbidden_sandbox)
    monkeypatch.setattr("app.modules.tasks.pipeline.claim_execution_lease", forbidden_sandbox)

    async def scenario():
        async with harness(tmp_path) as (owner, other, factory, settings, dataset, version):
            source = next(path for path in tmp_path.iterdir() if path.is_file())
            source.write_text("date,x,y\n" + "\n".join(f"2026-01-{index:02}, {index}, {index * 2}" for index in range(1, 11)), encoding="utf-8")
            raw = source.read_bytes()
            async with factory() as session, session.begin():
                current = await session.get(DatasetVersion, version.id)
                current.profile = inspect_csv(source)
                artifact = await session.get(Artifact, current.artifact_id)
                artifact.size_bytes, artifact.sha256 = len(raw), hashlib.sha256(raw).hexdigest()
            response = await owner.post("/api/v1/tasks", json={"question": "请按明确字段分析数据", "dataset_id": str(dataset.id),
                "dataset_version_id": str(version.id)}, headers={"Idempotency-Key": uuid4().hex})
            assert response.status_code == 201, response.text
            endpoint = "/api/v1/tasks/" + response.json()["id"]
            assert await run_once(factory, settings, "generic-controlled")
            pending = (await owner.get(endpoint)).json()
            assert pending["status"] == "awaiting_approval" and pending["plan"]["analysis_kind"] == "analytics"
            assert pending["result"]["analysis_kind"] == "analytics"
            assert (await owner.get("/api/v1/reports")).json()["total"] == 0
            revision = 1
            if operation == "describe":
                edited = await owner.put(endpoint + "/plan", json={"revision": 1, "plan": plan})
                assert edited.status_code == 200, edited.text
                revision = edited.json()["plan_revision"]
                assert revision == 2
            assert (await owner.post(endpoint + "/approve", json={"revision": revision})).status_code == 200
            if operation == "cancel":
                from uuid import UUID

                async with factory() as session, session.begin():
                    current = await session.get(AnalysisTask, UUID(response.json()["id"]))
                    current.status = "cancelling"
            assert await run_once(factory, settings, "generic-controlled")
            final = (await owner.get(endpoint)).json()
            if operation == "cancel":
                assert final["status"] == "cancelled"
                assert roles == ["planner"]
                assert (await owner.get("/api/v1/reports")).json()["total"] == 0
                return
            if operation in {"unexecuted", "wrong_tool", "unknown", "repair_unexecuted"}:
                assert final["status"] == "failed", final
                assert (await owner.get("/api/v1/reports")).json()["total"] == 0
                return
            assert final["status"] == "succeeded", final
            reports = (await owner.get("/api/v1/reports")).json()
            assert reports["total"] == 1
            identifier = reports["items"][0]["id"]
            content = (await owner.get("/api/v1/reports/" + identifier)).json()["content"]
            assert content["analysis_kind"] == "analytics"
            assert "baseline_total" not in content["calculation"]
            assert content["validation"]["method"] == "analytics-invariants-v1"
            assert (await other.get("/api/v1/reports/" + identifier)).status_code == 404
            for format in ("csv", "html", "json"):
                assert (await owner.get(f"/api/v1/reports/{identifier}/export?format={format}")).status_code == 200
            if operation == "repair":
                assert roles.count("analyst") == roles.count("verifier") == 2

    asyncio.run(scenario())
