import asyncio
import os
from uuid import UUID, uuid4

import pytest
from task_support import harness, new_task

from app.modules.reports.models import Report

pytestmark = pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="需要显式启用真实数据库"
)


def test_dashboard_ownership_revision_and_real_report_snapshots(tmp_path):
    async def scenario():
        async with harness(tmp_path) as (
            owner,
            other,
            factory,
            settings,
            dataset,
            version,
        ):
            task = await new_task(owner, dataset, version)
            async with factory() as session, session.begin():
                report = Report(
                    owner_id=dataset.owner_id,
                    task_id=UUID(task["id"]),
                    plan_revision=1,
                    title="真实合成报告快照",
                    content={
                        "dataset_id": str(dataset.id),
                        "knowledge_version_ids": [],
                        "calculation": {
                            "baseline_total": "0",
                            "comparison_total": "10",
                        },
                        "analysis": {"title": "合成统计", "claims": []},
                    },
                )
                session.add(report)
                await session.flush()
                report_id = str(report.id)
            spec = {
                "id": str(uuid4()),
                "report_id": report_id,
                "kind": "result",
                "span": 1,
            }
            payload = {"name": "经营看板", "widgets": [spec]}
            response = await owner.post("/api/v1/dashboards", json=payload)
            assert response.status_code == 201, response.text
            endpoint = "/api/v1/dashboards/" + response.json()["id"]
            result = await owner.get(endpoint)
            assert (
                result.status_code == 200
                and result.headers["cache-control"] == "no-store"
            )
            widget = result.json()["resolved_widgets"][0]
            assert widget["report"]["content"]["calculation"]["baseline_total"] == "0"
            assert (await other.get(endpoint)).status_code == 404
            assert (
                await other.post("/api/v1/dashboards", json=payload)
            ).status_code == 404
            assert (await owner.put(endpoint, json={**payload, "revision": 1})).json()[
                "revision"
            ] == 2
            assert (
                await owner.put(endpoint, json={**payload, "revision": 1})
            ).status_code == 409
            assert (await other.delete(endpoint)).status_code == 404
            assert (
                await owner.post(
                    "/api/v1/dashboards", json={"name": "重复", "widgets": [spec, spec]}
                )
            ).status_code == 422
            assert (
                await owner.post(
                    "/api/v1/dashboards",
                    json={"name": "无趋势", "widgets": [{**spec, "kind": "trend"}]},
                )
            ).status_code == 422
            async with factory() as session, session.begin():
                stored = await session.get(Report, UUID(report_id))
                stored.status = "invalidated"
            resolved = (await owner.get(endpoint)).json()["resolved_widgets"][0]
            assert resolved["status"] == "unavailable" and resolved["report"] is None
            assert (await owner.delete(endpoint)).status_code == 204
            assert (await owner.get(endpoint)).status_code == 404
            assert (await owner.get("/api/v1/reports/" + report_id)).status_code == 200

    asyncio.run(scenario())
