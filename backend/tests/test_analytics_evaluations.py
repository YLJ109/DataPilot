import asyncio
import hashlib
import os
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from task_support import PLAN, harness

from app.modules.artifacts.models import Artifact
from app.modules.datasets.models import DatasetVersion
from app.modules.datasets.parser import inspect_csv
from app.modules.evaluations.schemas import EvaluationCase
from app.modules.tasks.models import AnalysisTask
from app.modules.tasks.worker import run_once


def test_analytics_evaluation_requires_matching_standards_and_preserves_booleans():
    common = {"question": "描述金额", "dataset_id": uuid4(), "dataset_version_id": uuid4()}
    plan = {"analysis_kind": "analytics", "operation": "describe", "parameters": {"columns": ["金额"]}}
    with pytest.raises(ValidationError, match="expected_results"):
        EvaluationCase(**common, plan=plan)
    with pytest.raises(ValidationError, match="销售基期"):
        EvaluationCase(**common, plan=plan, expected_baseline=1, expected_results={"sample_count": 0})
    case = EvaluationCase(**common, plan=plan, expected_results={"sample_count": 0, "flag": False})
    assert case.expected_baseline is None and case.expected_comparison is None
    assert case.expected_results["flag"] is False and type(case.expected_results["sample_count"]) is int
    related = [{"dataset_id": uuid4(), "version_id": uuid4()}]
    with pytest.raises(ValidationError, match="关联表"):
        EvaluationCase(**common, plan=plan, related_inputs=related, expected_results={"sample_count": 0})
    rejected = EvaluationCase(**common, plan=plan, expected_error_code="analytics_not_computable")
    assert rejected.expected_results == {}
    with pytest.raises(ValidationError, match="基期"):
        EvaluationCase(**common, plan=PLAN)
    assert EvaluationCase(**common, plan=PLAN, related_inputs=related, expected_baseline=None, expected_comparison=None).plan.metric == PLAN["metric"]


@pytest.mark.skipif(os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="需要真实PG隔离评测")
@pytest.mark.parametrize("operation", ["describe", "correlation", "anomalies", "forecast", "insufficient_forecast"])
def test_generic_evaluation_uses_existing_single_dual_tasks_and_frozen_standards(tmp_path, monkeypatch, operation):
    rejection = operation == "insufficient_forecast"
    operation = "forecast" if rejection else operation
    parameters = {"describe": {"columns": ["金额"]}, "correlation": {"x_column": "金额", "y_column": "对应值"},
        "anomalies": {"column": "金额"}, "forecast": {"date_column": "日期", "value_column": "金额", "frequency": "day", "horizon": 2}}[operation]
    standards = {"describe": {"/columns/金额/mean": "5.5"}, "correlation": {"pearson_r": "1"},
        "anomalies": {"total": 0}, "forecast": {"forecast.0.value": "11", "forecast.1.value": "12"}}[operation]
    role_payloads = []

    async def controlled_role(*args, **kwargs):
        assert "expected_results" not in kwargs["payload"] and "expected_baseline" not in kwargs["payload"]
        role_payloads.append(kwargs["role"])
        await kwargs["reserve_call"]("model")
        if kwargs["role"] == "analyst":
            execution = await kwargs["execute_analytics"]()
            return {"data": {"title": "通用评测受控输出", "claims": [{"text": "样本{{sample_count}}", "kind": "observation",
                "result_refs": ["sample_count"], "evidence_ids": []}]}, "model": "controlled-test",
                "tool_calls": [{"tool": "execute_analytics", "result": execution}]}
        assert kwargs["role"] == "verifier"
        return {"data": {"status": "passed", "issues": []}}

    monkeypatch.setattr("app.modules.tasks.pipeline.run_role", controlled_role)

    async def scenario():
        async with harness(tmp_path) as (owner, other, factory, settings, dataset, version):
            source = next(path for path in tmp_path.iterdir() if path.is_file())
            source.write_text("日期,金额,对应值\n" + "\n".join(f"2026-01-{index:02},{index},{index * 2}" for index in range(1, 5 if rejection else 11)), encoding="utf-8")
            raw = source.read_bytes()
            async with factory() as session, session.begin():
                current = await session.get(DatasetVersion, version.id)
                current.profile = inspect_csv(source)
                artifact = await session.get(Artifact, current.artifact_id)
                artifact.size_bytes, artifact.sha256 = len(raw), hashlib.sha256(raw).hexdigest()
            expected = {} if rejection else standards
            case = {"question": "请按冻结方法分析实际数据", "dataset_id": str(dataset.id), "dataset_version_id": str(version.id),
                "plan": {"analysis_kind": "analytics", "operation": operation, "parameters": parameters}, "expected_results": expected}
            if rejection:
                case["expected_error_code"] = "analytics_not_computable"
                case["expected_error_message"] = "线性趋势预测至少需要8个连续观测期"
            assert (await other.post("/api/v1/evaluations", json={"name": "越权", "cases": [case]})).status_code == 422
            bad = {**case, "plan": {"analysis_kind": "analytics", "operation": "anomalies", "parameters": {"column": "不存在"}}}
            assert (await owner.post("/api/v1/evaluations", json={"name": "无效列", "cases": [bad]})).status_code == 422
            created = await owner.post("/api/v1/evaluations", json={"name": "通用冻结题集", "cases": [case]})
            assert created.status_code == 201, created.text
            endpoint = "/api/v1/evaluations/" + created.json()["id"]
            frozen = (await owner.get(endpoint)).json()["cases"][0]
            assert frozen["expected_results"] == expected and frozen["plan"]["operation"] == operation
            assert (await other.get(endpoint)).status_code == 404
            headers = {"Idempotency-Key": uuid4().hex}
            assert (await other.post(endpoint + "/runs", headers=headers)).status_code == 404
            run = await owner.post(endpoint + "/runs", headers=headers)
            assert run.status_code == 200, run.text
            jobs = run.json()["jobs"]
            assert len(jobs) == 2 and {job["mode"] for job in jobs} == {"single", "dual"}
            repeated = await owner.post(endpoint + "/runs", headers=headers)
            assert repeated.json()["jobs"] == jobs
            async with factory() as session:
                for job in jobs:
                    task = await session.get(AnalysisTask, UUID(job["task_id"]))
                    assert task.approved_revision == task.plan_revision == 1
                    assert task.plan["analysis_kind"] == "analytics" and task.dataset_version_id == version.id
                    assert "expected_results" not in task.plan and task.model_call_count == 0
            for _ in jobs:
                assert await run_once(factory, settings, "analytics-evaluation-test")
            result = await owner.get("/api/v1/evaluations/runs/" + run.json()["id"])
            assert result.status_code == 200, result.text
            assert (await other.get("/api/v1/evaluations/runs/" + run.json()["id"])).status_code == 404
            scored = result.json()
            assert len(scored["scores"]) == 2 and all(row["correct"] is True for row in scored["scores"]), scored
            assert scored["summary"]["single"]["correct"] == scored["summary"]["dual"]["correct"] == 1
            assert {row["mode"]: row["model_calls"] for row in scored["scores"]} == ({"single": 0, "dual": 0} if rejection else {"single": 1, "dual": 2})
            assert role_payloads.count("analyst") == (0 if rejection else 2)
            assert role_payloads.count("verifier") == (0 if rejection else 1)

    asyncio.run(scenario())
