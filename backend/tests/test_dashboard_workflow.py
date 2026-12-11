"""真实PG看板跟随权限与状态解析；报告为受控夹具，不执行模型。"""

import asyncio
import os
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from task_support import PLAN, harness
from test_workflows import source_fixture

from app.modules.reports.models import Report
from app.modules.reports.service import publish_report
from app.modules.tasks.models import AnalysisTask
from app.modules.workflows import service
from app.modules.workflows.models import WorkflowRun

pytestmark = pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1",
    reason="真实PG权限及派发状态，不调用模型",
)


def test_dashboard_follows_latest_verified_workflow_report_without_fallback(tmp_path):
    async def scenario():
        async with harness(tmp_path) as (
            owner,
            other,
            factory,
            settings,
            dataset,
            version,
        ):
            source = await source_fixture(owner, factory, dataset, version, PLAN)
            async with factory() as session:
                source_task = await session.get(AnalysisTask, UUID(source["id"]))
                seed_id = source_task.result["report_id"]
            async with factory() as session, session.begin():
                seed = await session.get(Report, UUID(seed_id))
                seed.content = {
                    **seed.content,
                    "calculation": {
                        "baseline_total": "300.00",
                        "comparison_total": "200.00",
                        "trend": [{"period": "2026-04", "total": "300.00"}],
                    },
                }
            workflow = (
                await owner.post(
                    "/api/v1/workflows",
                    json={
                        "name": "经营刷新",
                        "source_task_id": source["id"],
                        "interval_minutes": 15,
                        "max_runs": 10,
                    },
                )
            ).json()
            flow_id = workflow["id"]
            widget = {
                "id": str(uuid4()),
                "report_id": seed_id,
                "report_policy": "workflow_latest",
                "workflow_id": flow_id,
                "kind": "trend",
                "span": 1,
            }
            pinned = {
                "id": str(uuid4()),
                "report_id": seed_id,
                "kind": "result",
                "span": 1,
            }
            created = await owner.post(
                "/api/v1/dashboards",
                json={"name": "持续经营看板", "widgets": [widget, pinned]},
            )
            assert created.status_code == 201, created.text
            endpoint = "/api/v1/dashboards/" + created.json()["id"]

            async def resolved():
                response = await owner.get(endpoint)
                assert response.status_code == 200
                return response.json()["resolved_widgets"]

            current = (await resolved())[0]
            assert (
                current["status"] == "unavailable"
                and current["reason"] == "workflow_no_success"
            )
            assert current["report"] is None and current["resolved_report_id"] is None
            assert (await other.get(endpoint)).status_code == 404
            assert (
                await other.post(
                    "/api/v1/dashboards", json={"name": "越权", "widgets": [widget]}
                )
            ).status_code == 404
            assert (
                await owner.post(
                    "/api/v1/dashboards",
                    json={
                        "name": "遗留绑定",
                        "widgets": [{**widget, "report_policy": "pinned"}],
                    },
                )
            ).status_code == 422
            assert (
                await owner.post(
                    "/api/v1/dashboards",
                    json={
                        "name": "缺绑定",
                        "widgets": [{**widget, "workflow_id": None}],
                    },
                )
            ).status_code == 422
            index = 0

            async def accepted():
                nonlocal index
                index += 1
                response = await owner.post(
                    f"/api/v1/workflows/{flow_id}/run-now",
                    json={"execution_authorized": True},
                    headers={"Idempotency-Key": f"dashboard-run-{index}"},
                )
                assert response.status_code == 202
                identifier = UUID(response.json()["id"])
                async with factory() as session, session.begin():
                    row = await session.get(WorkflowRun, identifier)
                    row.created_at = datetime(2026, 12, 11, tzinfo=UTC) + timedelta(
                        seconds=index
                    )
                return identifier

            async def dispatched():
                claim = await service.claim_dispatch(
                    factory, "controlled-dashboard", datetime.now(UTC)
                )
                assert claim is not None
                await service.dispatch(factory, settings, claim)
                async with factory() as session:
                    run = await session.get(WorkflowRun, claim["id"])
                    assert run.status == "dispatched"
                    return run.task_id

            async def succeed(task_id, amount):
                async with factory() as session, session.begin():
                    task = await session.get(AnalysisTask, task_id)
                    task.status = "succeeded"
                    report = await publish_report(
                        session,
                        owner_id=dataset.owner_id,
                        task_id=task.id,
                        revision=task.plan_revision,
                        content={
                            "dataset_id": str(dataset.id),
                            "dataset_version_id": str(version.id),
                            "knowledge_version_ids": [],
                            "calculation": {
                                "baseline_total": "300.00",
                                "comparison_total": amount,
                                "trend": [{"period": "2026-07", "total": amount}],
                            },
                            "validation": {"passed": True},
                            "verification": {"status": "passed"},
                            "analysis": {"title": "受控发布结果", "claims": []},
                        },
                    )
                    task.result = {"report_id": str(report.id)}
                    return report.id

            first_run = await accepted()
            first_task = await dispatched()
            first_report = await succeed(first_task, "250.00")
            current, fixed = await resolved()
            assert current["status"] == "ready" and current[
                "resolved_report_id"
            ] == str(first_report)
            assert (
                current["workflow_run_id"] == str(first_run)
                and current["workflow_revision"] == 1
            )
            assert (
                current["latest_run_status"] == "succeeded"
                and current["reason"] is None
            )
            assert fixed["report"]["id"] == seed_id
            mismatch = await owner.put(
                endpoint,
                json={
                    "name": "篡改绑定",
                    "revision": 1,
                    "widgets": [{**widget, "report_id": str(first_report)}],
                },
            )
            assert (
                mismatch.status_code == 422
                and mismatch.json()["error"]["code"] == "dashboard_workflow_mismatch"
            )
            await accepted()
            failed_task = await dispatched()
            async with factory() as session, session.begin():
                failed = await session.get(AnalysisTask, failed_task)
                failed.status, failed.error_code = "failed", "calculation_failed"
            current = (await resolved())[0]
            assert current["status"] == "ready" and current[
                "resolved_report_id"
            ] == str(first_report)
            assert current["latest_run_status"] == "failed" and current[
                "workflow_run_id"
            ] == str(first_run)
            latest_run = await accepted()
            current = (await resolved())[0]
            assert (
                current["status"] == "ready"
                and current["latest_run_status"] == "queued"
            )
            assert current["resolved_report_id"] == str(first_report)
            latest_task = await dispatched()
            latest_report = await succeed(latest_task, "275.00")
            current = (await resolved())[0]
            assert current["workflow_run_id"] == str(latest_run) and current[
                "resolved_report_id"
            ] == str(latest_report)
            async with factory() as session, session.begin():
                report = await session.get(Report, latest_report)
                report.status = "invalidated"
            current, fixed = await resolved()
            assert (
                current["status"] == "unavailable"
                and current["reason"] == "report_unavailable"
            )
            assert (
                current["resolved_report_id"] == str(latest_report)
                and current["report"] is None
            )
            assert (
                fixed["report"]["id"] == seed_id
                and fixed["report"]["content"]["calculation"]["comparison_total"]
                == "200.00"
            )
            async with factory() as session:
                valid_content = (await session.get(Report, latest_report)).content
            for invalid in ("single", "unapproved", "validation", "verification"):
                async with factory() as session, session.begin():
                    report = await session.get(Report, latest_report)
                    task = await session.get(AnalysisTask, latest_task)
                    task.review_mode = "single" if invalid == "single" else "dual"
                    task.approved_revision = (
                        None if invalid == "unapproved" else task.plan_revision
                    )
                    report.status = "published"
                    report.content = {
                        **valid_content,
                        "validation": {"passed": invalid != "validation"},
                        "verification": {
                            "status": "failed"
                            if invalid == "verification"
                            else "passed"
                        },
                    }
                current = (await resolved())[0]
                assert (
                    current["status"] == "unavailable"
                    and current["reason"] == "report_unavailable"
                ), invalid
                assert current["report"] is None
            async with factory() as session, session.begin():
                report = await session.get(Report, latest_report)
                task = await session.get(AnalysisTask, latest_task)
                task.review_mode, task.approved_revision = "dual", task.plan_revision
                report.status = "published"
                report.content = {
                    **valid_content,
                    "calculation": {
                        "baseline_total": "300.00",
                        "comparison_total": "275.00",
                    },
                }
            current = (await resolved())[0]
            assert (
                current["status"] == "unavailable"
                and current["reason"] == "dashboard_trend_unavailable"
            )
            async with factory() as session, session.begin():
                report = await session.get(Report, latest_report)
                report.content = {**report.content, "validation": {"passed": False}}
            current = (await resolved())[0]
            assert (
                current["status"] == "unavailable"
                and current["reason"] == "report_unavailable"
            )
            assert (
                await owner.delete(f"/api/v1/workflows/{flow_id}")
            ).status_code == 204
            current = (await resolved())[0]
            assert (
                current["reason"] == "workflow_unavailable"
                and current["report"] is None
            )

    asyncio.run(scenario())
