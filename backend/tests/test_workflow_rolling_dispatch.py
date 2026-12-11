"""滚动期间API及真实持久派发，只生成待执行任务。"""

import asyncio
import os
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from task_support import PLAN, harness
from test_workflows import source_fixture

from app.modules.agents.contracts import parse_plan
from app.modules.tasks.models import AnalysisTask
from app.modules.workflows import service
from app.modules.workflows.models import AnalysisWorkflow

pytestmark = pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1",
    reason="需要隔离PostgreSQL，不调用模型",
)


def test_rolling_api_freezes_acceptance_time_and_updates_require_reauthorization(
    tmp_path,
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
            source = await source_fixture(owner, factory, dataset, version, PLAN)
            base = {
                "name": "滚动月份",
                "source_task_id": source["id"],
                "interval_minutes": 15,
                "max_runs": 3,
            }
            missing = await owner.post(
                "/api/v1/workflows", json={**base, "version_policy": "refresh_source"}
            )
            assert (
                missing.status_code == 422
                and missing.json()["error"]["code"]
                == "workflow_source_refresh_unavailable"
            )
            created = await owner.post(
                "/api/v1/workflows",
                json={
                    **base,
                    "version_policy": "latest_ready",
                    "rolling_period": {
                        "unit": "month",
                        "count": 1,
                        "timezone": "Asia/Shanghai",
                    },
                    "execution_authorized": True,
                },
            )
            assert created.status_code == 201, created.text
            identifier = UUID(created.json()["id"])
            endpoint = "/api/v1/workflows/" + str(identifier)
            anchor = datetime(2027, 1, 1, tzinfo=UTC)
            async with factory() as session, session.begin():
                row = await session.get(AnalysisWorkflow, identifier)
                row.next_run_at = anchor - timedelta(days=60)
            assert await service.schedule_due(factory, anchor) == 1
            first = (await owner.get(endpoint + "/runs")).json()[0]
            frozen = first["template"]
            assert datetime.fromisoformat(frozen["period_anchor"]) == anchor
            assert frozen["plan"]["comparison"] == {
                "start": "2026-12-01",
                "end": "2026-12-31",
            }
            assert frozen["plan"]["baseline"] == {
                "start": "2026-11-01",
                "end": "2026-11-30",
            }
            assert frozen["source_question"] == "2026年第三季度较第二季度销售额变化"
            assert "2026-12-01" in frozen["question"]
            first_claim = await service.claim_dispatch(factory, "first", anchor)
            retry_claim = await service.claim_dispatch(
                factory, "recover-next-month", datetime(2027, 2, 1, tzinfo=UTC)
            )
            assert retry_claim["template"]["period_anchor"] == frozen["period_anchor"]
            assert retry_claim["template"]["plan"] == frozen["plan"]
            await service.dispatch(factory, settings, first_claim)
            await service.dispatch(factory, settings, retry_claim)
            runs = (await owner.get(endpoint + "/runs")).json()
            assert runs[0]["status"] == "dispatched"
            task = (await owner.get("/api/v1/tasks/" + runs[0]["task_id"])).json()
            assert (
                task["plan"] == parse_plan(frozen["plan"]).model_dump(mode="json")
                and task["question"] == frozen["question"]
            )
            cleared = await owner.patch(
                endpoint, json={"version_policy": "pinned", "rolling_period": None}
            )
            assert cleared.status_code == 200
            assert cleared.json()["template"]["rolling_period"] is None
            assert cleared.json()["template"]["plan"]["baseline"] == PLAN["baseline"]
            assert (
                cleared.json()["status"] == "paused"
                and cleared.json()["execution_authorized"] is False
            )
            async with factory() as session, session.begin():
                row = await session.get(AnalysisTask, UUID(source["id"]))
                row.question = "长" * 1990
            rejected = await owner.post(
                "/api/v1/workflows",
                json={**base, "rolling_period": {"unit": "day", "count": 1}},
            )
            assert rejected.status_code == 422
            assert rejected.json()["error"]["code"] == "workflow_period_invalid"

    asyncio.run(scenario())
