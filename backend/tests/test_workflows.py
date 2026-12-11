import asyncio
import os
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import func, select
from task_support import PLAN, harness, new_task

from app.modules.agents.contracts import parse_plan
from app.modules.datasets.models import DatasetVersion
from app.modules.reports.service import publish_report
from app.modules.tasks.models import AnalysisTask
from app.modules.workflows import service
from app.modules.workflows.models import AnalysisWorkflow, WorkflowRun

pytestmark = pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1",
    reason="真实PostgreSQL隔离测试，不执行模型",
)


async def source_fixture(owner, factory, dataset, version, plan):
    """受控的已发布来源，只验证编排契约，不冒充真实Agent质量验收。"""
    created = await new_task(owner, dataset, version)
    me = (await owner.get("/api/v1/auth/me")).json()
    async with factory() as session, session.begin():
        row = await session.get(AnalysisTask, UUID(created["id"]))
        row.plan, row.approved_revision, row.status = plan, 1, "succeeded"
        report = await publish_report(
            session,
            owner_id=UUID(me["id"]),
            task_id=row.id,
            revision=1,
            content={
                "dataset_id": str(dataset.id),
                "knowledge_version_ids": [],
                "validation": {"passed": True},
                "verification": {"status": "passed"},
                "analysis": {"title": "受控测试来源"},
            },
        )
        row.result = {"report_id": str(report.id)}
    return created


@pytest.mark.parametrize("analytics", [False, True])
def test_pinned_workflow_authorization_idempotency_lease_recovery_and_limits(
    tmp_path, analytics
):
    async def scenario():
        async with harness(tmp_path) as (
            owner,
            other,
            factory,
            settings,
            dataset,
            version,
        ):
            plan = (
                {
                    "analysis_kind": "analytics",
                    "operation": "describe",
                    "parameters": {"columns": ["金额"]},
                    "evidence_ids": [],
                    "limitations": [],
                }
                if analytics
                else PLAN
            )
            source = await source_fixture(owner, factory, dataset, version, plan)
            data = {
                "name": "固定版本模板",
                "source_task_id": source["id"],
                "interval_minutes": 15,
                "max_runs": 3,
            }
            assert (await other.post("/api/v1/workflows", json=data)).status_code == 404
            if not analytics:
                unsupported = await owner.post(
                    "/api/v1/workflows", json={**data, "version_policy": "latest_ready"}
                )
                assert unsupported.status_code == 422
                assert (
                    unsupported.json()["error"]["code"]
                    == "workflow_version_policy_unsupported"
                )
            created = await owner.post("/api/v1/workflows", json=data)
            assert created.status_code == 201, created.text
            workflow = created.json()
            assert (
                workflow["status"] == "paused"
                and workflow["version_policy"] == "pinned"
            )
            endpoint = "/api/v1/workflows/" + workflow["id"]
            assert (await other.get(endpoint)).status_code == 404
            assert (await owner.post(endpoint + "/resume", json={})).status_code == 422
            assert (
                await owner.post(
                    endpoint + "/resume", json={"execution_authorized": False}
                )
            ).status_code == 422
            now = datetime.now(UTC)
            assert await service.schedule_due(factory, now + timedelta(days=1)) == 0
            authorization = {"execution_authorized": True}
            first = await owner.post(
                endpoint + "/run-now",
                json=authorization,
                headers={"Idempotency-Key": "manual-one"},
            )
            assert first.status_code == 202
            replay = await owner.post(
                endpoint + "/run-now",
                json=authorization,
                headers={"Idempotency-Key": "manual-one"},
            )
            assert replay.json()["id"] == first.json()["id"]
            assert (await owner.post(endpoint + "/pause")).status_code == 200
            claim1 = await service.claim_dispatch(
                factory, "first", now + timedelta(seconds=1)
            )
            assert claim1 is not None
            assert (
                await service.claim_dispatch(
                    factory, "peer", now + timedelta(seconds=2)
                )
                is None
            )
            claim2 = await service.claim_dispatch(
                factory, "recovered", now + timedelta(seconds=62)
            )
            assert claim2["token"] > claim1["token"]
            # 过期派发者和接管者都使用同一tasks幂等键，不重复形成任务或批准。
            await service.dispatch(factory, settings, claim1)
            await service.dispatch(factory, settings, claim2)
            runs = (await owner.get(endpoint + "/runs")).json()
            assert len(runs) == 1 and runs[0]["status"] == "dispatched"
            task_id = runs[0]["task_id"]
            task = (await owner.get("/api/v1/tasks/" + task_id)).json()
            assert task["status"] == "pending" and task["approved_revision"] == 1
            assert task["dataset_version_id"] == str(version.id) and task[
                "plan"
            ] == parse_plan(plan).model_dump(mode="json")
            resumed = await owner.post(endpoint + "/resume", json=authorization)
            assert resumed.json()["status"] == "active"
            due = now - timedelta(hours=1)
            async with factory() as session, session.begin():
                row = await session.get(AnalysisWorkflow, UUID(workflow["id"]))
                row.next_run_at = due
            assert await service.schedule_due(factory, now) == 1
            assert await service.schedule_due(factory, now) == 0
            assert await service.run_once(factory, settings, "scheduled", now)
            third = await owner.post(
                endpoint + "/run-now",
                json=authorization,
                headers={"Idempotency-Key": "manual-three"},
            )
            assert third.status_code == 202
            final = (await owner.get(endpoint)).json()
            assert final["run_count"] == 3 and final["status"] == "exhausted"
            assert (
                await owner.post(
                    endpoint + "/run-now",
                    json=authorization,
                    headers={"Idempotency-Key": "over-limit"},
                )
            ).status_code == 409
            assert (
                await owner.post(endpoint + "/resume", json=authorization)
            ).status_code == 409
            assert (
                await owner.post(
                    endpoint + "/run-now",
                    json=authorization,
                    headers={"Idempotency-Key": "manual-one"},
                )
            ).json()["id"] == first.json()["id"]
            async with factory() as session:
                assert (
                    await session.scalar(select(func.count()).select_from(AnalysisTask))
                    == 3
                )  # 来源+两条已派发，第三条仍排队
                assert (
                    await session.scalar(select(func.count()).select_from(WorkflowRun))
                    == 3
                )
            assert (
                await owner.patch(endpoint, json={"max_runs": 4, "budget_cents": 0})
            ).json()["status"] == "paused"
            assert (await owner.get(endpoint)).json()["revision"] == 2
            assert (await other.delete(endpoint)).status_code == 404
            assert (await owner.delete(endpoint)).status_code == 204
            assert (await owner.get("/api/v1/workflows")).json() == []
            assert len((await owner.get(endpoint + "/runs")).json()) == 3

    asyncio.run(scenario())


def test_latest_ready_workflow_resolves_once_and_rejects_changed_columns(tmp_path):
    async def scenario():
        async with harness(tmp_path) as (
            owner,
            other,
            factory,
            settings,
            dataset,
            version,
        ):
            plan = {
                "analysis_kind": "analytics",
                "operation": "describe",
                "parameters": {"columns": ["金额"]},
                "evidence_ids": [],
                "limitations": [],
            }
            source = await source_fixture(owner, factory, dataset, version, plan)
            response = await owner.post(
                "/api/v1/workflows",
                json={
                    "name": "最新已解析版本",
                    "source_task_id": source["id"],
                    "version_policy": "latest_ready",
                    "interval_minutes": 15,
                    "max_runs": 4,
                },
            )
            assert response.status_code == 201, response.text
            endpoint = "/api/v1/workflows/" + response.json()["id"]
            authorization = {"execution_authorized": True}
            first = await owner.post(
                endpoint + "/run-now",
                json=authorization,
                headers={"Idempotency-Key": "latest-first"},
            )
            assert first.status_code == 202
            async with factory() as session, session.begin():
                newer = DatasetVersion(
                    dataset_id=dataset.id,
                    artifact_id=version.artifact_id,
                    version_no=2,
                    status="ready",
                    profile=version.profile,
                )
                session.add(newer)
                await session.flush()
            now = datetime.now(UTC)
            claim = await service.claim_dispatch(factory, "first", now)
            assert claim["template"]["resolved_version_id"] == str(newer.id)
            async with factory() as session, session.begin():
                third = DatasetVersion(
                    dataset_id=dataset.id,
                    artifact_id=version.artifact_id,
                    version_no=3,
                    status="ready",
                    profile=version.profile,
                )
                session.add(third)
            retry = await service.claim_dispatch(
                factory, "recovered", now + timedelta(seconds=61)
            )
            assert retry["template"]["dataset_version_id"] == str(newer.id)
            await service.dispatch(factory, settings, retry)
            runs = (await owner.get(endpoint + "/runs")).json()
            task = (await owner.get("/api/v1/tasks/" + runs[0]["task_id"])).json()
            assert (
                task["dataset_version_id"] == str(newer.id)
                and task["status"] == "pending"
            )
            changed = await owner.patch(endpoint, json={"version_policy": "pinned"})
            assert (
                changed.json()["status"] == "paused"
                and changed.json()["execution_authorized"] is False
            )
            changed = await owner.patch(
                endpoint, json={"version_policy": "latest_ready"}
            )
            assert changed.json()["status"] == "paused"
            async with factory() as session, session.begin():
                invalid = DatasetVersion(
                    dataset_id=dataset.id,
                    artifact_id=version.artifact_id,
                    version_no=4,
                    status="ready",
                    profile={"columns": ["other"]},
                )
                session.add(invalid)
            second = await owner.post(
                endpoint + "/run-now",
                json=authorization,
                headers={"Idempotency-Key": "latest-invalid"},
            )
            assert second.status_code == 202
            assert (
                await service.claim_dispatch(
                    factory, "reject-changed", now + timedelta(minutes=2)
                )
                is None
            )
            runs = (await owner.get(endpoint + "/runs")).json()
            failed = next(item for item in runs if item["id"] == second.json()["id"])
            assert failed["status"] == "failed" and failed["task_id"] is None
            assert failed["error_code"] == "workflow_columns_changed"
            assert failed["template"]["resolved_version_id"] == str(invalid.id)

    asyncio.run(scenario())


def test_unverified_source_and_dispatch_queue_failure_are_recorded(tmp_path):
    async def scenario():
        async with harness(tmp_path) as (
            owner,
            other,
            factory,
            settings,
            dataset,
            version,
        ):
            unverified = await new_task(owner, dataset, version)
            data = {
                "name": "失败边界",
                "source_task_id": unverified["id"],
                "interval_minutes": 15,
                "max_runs": 1,
            }
            assert (await owner.post("/api/v1/workflows", json=data)).status_code == 409
            source = await source_fixture(owner, factory, dataset, version, PLAN)
            data["source_task_id"] = source["id"]
            created = await owner.post("/api/v1/workflows", json=data)
            endpoint = "/api/v1/workflows/" + created.json()["id"]
            accepted = await owner.post(
                endpoint + "/run-now",
                json={"execution_authorized": True},
                headers={"Idempotency-Key": "queue-failure"},
            )
            assert accepted.status_code == 202
            settings.user_max_open_tasks = 1
            assert await service.run_once(factory, settings, "quota")
            run = (await owner.get(endpoint + "/runs")).json()[0]
            assert run["status"] == "failed" and run["error_code"] == "task_queue_full"
            assert run["task_id"] is None
            assert (await owner.get(endpoint)).json()["run_count"] == 1

    asyncio.run(scenario())
