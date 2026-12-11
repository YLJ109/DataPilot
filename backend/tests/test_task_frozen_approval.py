"""自动授权在任务行锁内绑定原计划/版本/输入；普通显式人工批准仍兼容。"""

import asyncio
import os
from uuid import UUID, uuid4

import pytest
from task_support import PLAN, harness

from app.core.exception_handlers import ApiError
from app.modules.agents.contracts import parse_plan
from app.modules.tasks.schemas import PlanUpdate, TaskCreate, TaskOutput
from app.modules.tasks.service import approve_task, create_task, update_plan

pytestmark = pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1",
    reason="真实PG锁内授权检查，不调用模型",
)


def test_frozen_approval_checks_every_input_and_original_revision(tmp_path):
    async def scenario():
        async with harness(tmp_path) as (
            owner,
            other,
            factory,
            settings,
            dataset,
            version,
        ):
            owner_id = UUID((await owner.get("/api/v1/auth/me")).json()["id"])
            data = TaskCreate(
                question="固定自动授权",
                dataset_id=dataset.id,
                dataset_version_id=version.id,
            )
            plan = parse_plan(PLAN)
            async with factory() as session:
                created, _ = await create_task(
                    session,
                    owner_id,
                    data,
                    "frozen-approval-contract",
                    evaluation_plan=plan,
                )
            assert set(TaskCreate.model_fields) <= set(TaskOutput.model_fields)
            alternatives = {
                "question": "不同问题",
                "dataset_id": uuid4(),
                "dataset_version_id": uuid4(),
                "source_id": uuid4(),
                "knowledge_version_ids": [uuid4()],
                "related_inputs": [{"dataset_id": uuid4(), "version_id": uuid4()}],
                "budget_cents": 1,
                "review_mode": "single",
            }
            for field, changed in alternatives.items():
                expected = TaskCreate(**{**data.model_dump(), field: changed})
                async with factory() as session:
                    with pytest.raises(ApiError) as denied:
                        await approve_task(
                            session,
                            owner_id,
                            created.id,
                            1,
                            expected_plan=plan,
                            expected_input=expected,
                        )
                assert denied.value.code == "task_approval_changed", field
            edited_plan = parse_plan(
                {**plan.model_dump(mode="json"), "definition": "人工改过的口径"}
            )
            async with factory() as session:
                await update_plan(
                    session,
                    owner_id,
                    created.id,
                    PlanUpdate(revision=1, plan=edited_plan),
                )
                restored = await update_plan(
                    session, owner_id, created.id, PlanUpdate(revision=2, plan=plan)
                )
                assert restored.plan_revision == 3 and restored.plan == plan.model_dump(
                    mode="json"
                )
                with pytest.raises(ApiError) as denied:
                    await approve_task(
                        session,
                        owner_id,
                        created.id,
                        1,
                        expected_plan=plan,
                        expected_input=data,
                    )
                assert denied.value.code == "task_approval_changed"
                manual = await approve_task(session, owner_id, created.id, 3)
                assert manual.approved_revision == 3 and manual.status == "pending"

    asyncio.run(scenario())
