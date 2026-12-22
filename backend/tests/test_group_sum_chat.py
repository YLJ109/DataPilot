import asyncio
import os
from uuid import uuid4

import pytest
from task_support import harness

from app.modules.analytics.service import explicit_group_sum, group_sum
from app.modules.analytics.validation import validate_result
from app.modules.tasks.worker import run_once


def test_grouped_decimal_order_and_missing_values():
    rows = [
        {"组": key, "金额": value}
        for key, value in [
            (None, "99"),
            ("乙", "0.1"),
            ("乙", "0.2"),
            ("丙", "0"),
            ("甲", "-3"),
            ("", "2"),
            ("甲", "NaN"),
        ]
    ]
    params = {"group_column": "组", "value_column": "金额", "order": "desc"}
    plan = {"operation": "group_sum", "parameters": params}
    result = group_sum(rows, params)
    assert [item["sum"] for item in result["groups"]] == ["0.3", "0", "-3"]
    assert result["excluded_count"] == 3
    assert validate_result(rows, plan, result)["passed"]
    result["groups"].reverse()
    assert not validate_result(rows, plan, result)["passed"]
    params["order"] = "asc"
    assert not validate_result(rows, plan, result)["passed"]
    result = group_sum(rows, params)
    assert validate_result(rows, plan, result)["passed"]
    result["groups"][0]["sum"] = "0"
    assert not validate_result(rows, plan, result)["passed"]
    with pytest.raises(ValueError):
        group_sum(rows[-2:], params)
    assert (
        explicit_group_sum("按组分组，统计上个月的金额总和降序", ["组", "金额"]) is None
    )


@pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="需要独立数据库测试模式"
)
def test_rank_publish_and_delete_chat(tmp_path, monkeypatch):
    async def role(*args, **kwargs):
        if kwargs["role"] == "analyst":
            result = await kwargs["execute_analytics"]()
            assert result["verified"]
            assert result["calculation"]["groups"][0] == {
                "name": "华西",
                "count": 2,
                "sum": "320.00",
            }
            return {
                "model": "controlled",
                "tool_calls": [{"tool": "execute_analytics", "result": result}],
                "data": {
                    "title": "分组",
                    "claims": [
                        {
                            "kind": "observation",
                            "text": "{{groups.0.name}}合计{{groups.0.sum}}",
                            "result_refs": ["groups.0.name", "groups.0.sum"],
                            "evidence_ids": [],
                        }
                    ],
                },
            }
        assert kwargs["role"] == "verifier"
        assert kwargs["payload"]["independent_validation"]["checks"]["group_sums"]
        return {"data": {"status": "passed", "issues": []}}

    monkeypatch.setattr("app.modules.tasks.pipeline.run_role", role)

    async def scenario():
        async with harness(tmp_path) as (
            owner,
            other,
            factory,
            settings,
            dataset,
            version,
        ):
            url = "/api/v1/tasks"
            response = await owner.post(
                url,
                json={
                    "question": "按区域分组，统计每个区域的金额总和，并按金额从高到低排序。",
                    "dataset_id": str(dataset.id),
                    "dataset_version_id": str(version.id),
                },
                headers={"Idempotency-Key": uuid4().hex},
            )
            endpoint = url + "/" + response.json()["id"]
            assert await run_once(factory, settings, "group-test")
            detail = (await owner.get(endpoint)).json()
            assert detail["status"] == "awaiting_approval"
            assert detail["plan"]["operation"] == "group_sum"
            assert (
                await owner.post(endpoint + "/approve", json={"revision": 1})
            ).status_code == 200
            assert await run_once(factory, settings, "group-test")
            assert (await owner.get(endpoint)).json()["status"] == "succeeded"
            assert (await other.delete(endpoint + "/conversation")).status_code == 404
            for _ in range(2):
                assert (
                    await owner.delete(endpoint + "/conversation")
                ).status_code == 204
            assert (await owner.get(url + "?chat_only=true")).json()["total"] == 0
            assert (await owner.get(url)).json()["total"] == 1
            reports = (await owner.get("/api/v1/reports")).json()
            assert reports["total"] == 1
            report = "/api/v1/reports/" + reports["items"][0]["id"]
            for fmt in ("csv", "html", "json"):
                assert (
                    await owner.get(report + "/export?format=" + fmt)
                ).status_code == 200

    asyncio.run(scenario())


@pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="需要独立数据库测试模式"
)
def test_retry_wrong_description_requires_new_approval(tmp_path):
    from datetime import UTC, datetime
    from uuid import UUID

    from app.modules.tasks.models import AnalysisTask

    async def scenario():
        async with harness(tmp_path) as (
            owner,
            other,
            factory,
            settings,
            dataset,
            version,
        ):
            response = await owner.post(
                "/api/v1/tasks",
                json={
                    "question": "按区域分组，统计每个区域的金额总和，并按金额从高到低排序。",
                    "dataset_id": str(dataset.id),
                    "dataset_version_id": str(version.id),
                },
                headers={"Idempotency-Key": uuid4().hex},
            )
            task_id = response.json()["id"]
            endpoint = "/api/v1/tasks/" + task_id
            async with factory() as session, session.begin():
                task = await session.get(AnalysisTask, UUID(task_id))
                task.status = "failed"
                task.approved_revision = 1
                task.plan = {
                    "analysis_kind": "analytics",
                    "operation": "describe",
                    "parameters": {"columns": ["区域", "金额"]},
                }
            since = datetime.now(UTC)
            assert (await owner.post(endpoint + "/retry")).status_code == 200
            assert await run_once(factory, settings, "retry-test", created_after=since)
            detail = (await owner.get(endpoint)).json()
            assert detail["status"] == "awaiting_approval"
            assert detail["plan_revision"] == 2 and detail["approved_revision"] is None
            assert detail["plan"]["operation"] == "group_sum"

    asyncio.run(scenario())
