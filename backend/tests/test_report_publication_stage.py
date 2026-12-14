"""发布与任务终态/步骤共事务；受控角色，不调用供应商。"""

import asyncio
import os
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from task_support import harness

from app.core.exception_handlers import ApiError
from app.modules.tasks import pipeline
from app.modules.tasks.models import TaskStep
from app.modules.tasks.worker import run_once

pytestmark = pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="真实隔离PG"
)


@pytest.mark.parametrize("business_error", [False, True])
def test_publication_failure_rolls_back_and_retry_publishes_once(
    tmp_path, monkeypatch, caplog, business_error
):
    roles = []
    plan = {
        "analysis_kind": "analytics",
        "operation": "describe",
        "parameters": {"columns": ["金额"]},
        "evidence_ids": [],
        "limitations": [],
    }

    async def role(*args, **kwargs):
        roles.append(kwargs["role"])
        output = {
            "model": "controlled-test",
            "tool_calls": [],
            "usage": [{"input_tokens": 1, "output_tokens": 1}],
            "cost_cents": None,
        }
        if kwargs["role"] == "planner":
            output["data"] = {
                "status": "ready",
                "plan": plan,
                "questions": [],
                "conflicts": [],
            }
        elif kwargs["role"] == "analyst":
            execution = await kwargs["execute_analytics"]()
            output["data"] = {
                "title": "真实结构发布回归",
                "claims": [
                    {
                        "text": "样本{{sample_count}}",
                        "kind": "observation",
                        "result_refs": ["sample_count"],
                        "evidence_ids": [],
                    }
                ],
            }
            output["tool_calls"] = [
                {"tool": "execute_analytics", "arguments": {}, "result": execution}
            ]
        else:
            output["data"] = {"status": "passed", "issues": []}
        return output

    monkeypatch.setattr(pipeline, "run_role", role)
    original = pipeline.publish_report

    async def fail_after_flush(*args, **kwargs):
        await original(*args, **kwargs)
        if business_error:
            raise ApiError(409, "report_not_verified", "发布条件不满足")
        raise RuntimeError("PRIVATE-BODY-SQL-AND-RAW-DATA")

    monkeypatch.setattr(pipeline, "publish_report", fail_after_flush)

    async def scenario():
        async with harness(tmp_path) as (owner, _, factory, settings, dataset, version):
            result = await owner.post(
                "/api/v1/tasks",
                json={
                    "question": "描述金额分布",
                    "dataset_id": str(dataset.id),
                    "dataset_version_id": str(version.id),
                },
                headers={"Idempotency-Key": uuid4().hex},
            )
            identifier = result.json()["id"]
            endpoint = "/api/v1/tasks/" + identifier
            assert await run_once(factory, settings, "publication-test")
            assert (
                await owner.post(endpoint + "/approve", json={"revision": 1})
            ).status_code == 200
            assert await run_once(factory, settings, "publication-test")
            failed = (await owner.get(endpoint)).json()
            expected = (
                "report_not_verified" if business_error else "report_publish_failed"
            )
            assert (
                failed["status"] == "failed"
                and failed["phase"] == "publishing"
                and failed["error_code"] == expected
            )
            assert (await owner.get("/api/v1/reports")).json()["total"] == 0
            async with factory() as session:
                steps = list(
                    await session.scalars(
                        select(TaskStep).where(TaskStep.task_id == UUID(identifier))
                    )
                )
                assert all(
                    step.status == "succeeded"
                    for step in steps
                    if step.kind in {"analysis", "verification"}
                )
                publication = [step for step in steps if step.kind == "publication"]
                assert (
                    len(publication) == 1
                    and publication[0].status == "failed"
                    and publication[0].error_code == expected
                )
            assert not any(message.get("report_id") for message in failed["messages"])
            monkeypatch.setattr(pipeline, "publish_report", original)
            assert (await owner.post(endpoint + "/retry")).status_code == 200
            assert await run_once(factory, settings, "publication-test")
            final = (await owner.get(endpoint)).json()
            assert final["status"] == "succeeded"
            reports = (await owner.get("/api/v1/reports")).json()
            assert reports["total"] == 1
            report_id = reports["items"][0]["id"]
            async with factory() as session:
                steps = list(
                    await session.scalars(
                        select(TaskStep)
                        .where(
                            TaskStep.task_id == UUID(identifier),
                            TaskStep.kind == "publication",
                        )
                        .order_by(TaskStep.attempt_no)
                    )
                )
                assert [step.status for step in steps] == ["failed", "succeeded"]
                assert steps[-1].output_payload == {"report_id": report_id}
            assert not await run_once(factory, settings, "publication-test")
            assert (await owner.get("/api/v1/reports")).json()["total"] == 1

    asyncio.run(scenario())
    assert "PRIVATE-BODY-SQL-AND-RAW-DATA" not in caplog.text
    assert "publication_failed type_chain=" in caplog.text
