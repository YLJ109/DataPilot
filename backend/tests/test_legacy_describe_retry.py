import asyncio
import copy
import os
from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from task_support import CSV, harness

from app.modules.analytics import service
from app.modules.tasks.models import AnalysisTask, TaskStep
from app.modules.tasks.worker import run_once


@pytest.mark.skipif(os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="真实隔离PostgreSQL重试回归")
@pytest.mark.parametrize("operation", ["describe", "correlation"])
def test_explicit_retry_upgrades_only_legacy_describe_cache_and_keeps_history(tmp_path, monkeypatch, operation):
    rows = [dict(zip(CSV.splitlines()[0].split(","), line.split(","))) for line in CSV.splitlines()[1:]]
    parameters = {"columns": ["金额"]} if operation == "describe" else {"x_column": "金额", "y_column": "金额"}
    plan = {"analysis_kind": "analytics", "operation": operation, "parameters": parameters}
    legacy = getattr(service, operation)(rows, parameters)
    if operation == "describe":
        for column in legacy["columns"].values():
            for key in ("sum", "non_empty_count", "distinct_count"):
                del column[key]
    old_validation = {"passed": True, "method": "analytics-invariants-v1", "checks": {"legacy": True}}
    old_snapshot = copy.deepcopy(legacy)

    async def role(*args, **kwargs):
        if kwargs["role"] == "analyst":
            if operation == "describe":
                assert kwargs["payload"]["calculation"]["columns"]["金额"]["sum"] == "500.00"
            executed = await kwargs["execute_analytics"]()
            return {"data": {"title": "受控重试", "claims": [{"text": "记录{{sample_count}}", "kind": "observation",
                "result_refs": ["sample_count"], "evidence_ids": []}]}, "model": "controlled-test", "tool_calls": [{"tool": "execute_analytics", "result": executed}]}
        assert kwargs["role"] == "verifier"
        return {"data": {"status": "passed", "issues": []}}

    monkeypatch.setattr("app.modules.tasks.pipeline.run_role", role)

    async def scenario():
        async with harness(tmp_path) as (owner, _, factory, settings, dataset, version):
            created = await owner.post("/api/v1/tasks", json={"question": "查看字段基础统计", "dataset_id": str(dataset.id),
                "dataset_version_id": str(version.id)}, headers={"Idempotency-Key": uuid4().hex})
            assert created.status_code == 201
            task_id = UUID(created.json()["id"])
            endpoint = "/api/v1/tasks/" + str(task_id)
            now = datetime.now(timezone.utc)
            async with factory() as session, session.begin():
                task = await session.get(AnalysisTask, task_id)
                task.plan, task.status = plan, "awaiting_approval"
            assert (await owner.post(endpoint + "/approve", json={"revision": 1})).status_code == 200
            async with factory() as session, session.begin():
                task = await session.get(AnalysisTask, task_id)
                task.status, task.error_code, task.finished_at = "failed", "verification_failed", now
                old_steps = [TaskStep(task_id=task_id, step_no=number, kind=kind, status="succeeded", attempt_no=1,
                    input_payload={"revision": 1, "retry_generation": 0}, output_payload=output, started_at=now, finished_at=now)
                    for number, kind, output in [(103, "calculation", legacy), (104, "validation", old_validation)]]
                session.add_all(old_steps)
                await session.flush()
                old_ids = [step.id for step in old_steps]
            assert (await owner.post(endpoint + "/retry")).status_code == 200
            assert await run_once(factory, settings, "legacy-describe-controlled")
            final = (await owner.get(endpoint)).json()
            assert final["status"] == "succeeded", final
            assert final["plan_revision"] == final["approved_revision"] == 1
            async with factory() as session:
                historical = [await session.get(TaskStep, identifier) for identifier in old_ids]
                assert historical[0].output_payload == old_snapshot
                assert historical[1].output_payload == old_validation
                assert all(step.status == "succeeded" and step.attempt_no == 1 for step in historical)
                steps = list(await session.scalars(select(TaskStep).where(TaskStep.task_id == task_id, TaskStep.step_no.in_([103, 104]))))
                assert len(steps) == (4 if operation == "describe" else 2)
                if operation == "describe":
                    fresh = next(step for step in steps if step.step_no == 103 and step.attempt_no == 2)
                    assert fresh.output_payload["columns"]["金额"]["sum"] == "500.00"

    asyncio.run(scenario())
