import asyncio
import os
import selectors
import sys
from decimal import Decimal
from uuid import UUID

import pytest
from task_support import harness, new_task

from app.modules.tasks.billing import amount, reserve, settle, summarize_cost
from app.modules.tasks.errors import StepFailed
from app.modules.tasks.models import AnalysisTask


def test_money_uses_integer_units_not_per_call_cent_rounding():
    assert amount(1000, 1000, Decimal("0.8"), Decimal("2")) == 280000


@pytest.mark.skipif(
    os.getenv("DATAPILOT_TEST_DATABASE") != "1", reason="真实数据库需显式启用"
)
def test_reservation_settlement_retry_unknown_and_budget(tmp_path):
    async def scenario():
        async with harness(tmp_path) as (owner, _, factory, settings, dataset, version):
            data = await new_task(owner, dataset, version)
            settings = settings.model_copy(
                update={
                    "chat_input_price": Decimal("1"),
                    "chat_output_price": Decimal("2"),
                    "model_max_input_tokens": 10000,
                    "model_max_output_tokens": 1000,
                }
            )
            task_id = UUID(data["id"])
            async with factory() as session, session.begin():
                task = await session.get(AnalysisTask, task_id, with_for_update=True)
                task.budget_cents = 2
                identifier = await reserve(
                    session, task, settings, role="planner", revision=1
                )
                task.model_call_count += 1
            async with factory() as session, session.begin():
                task = await session.get(AnalysisTask, task_id, with_for_update=True)
                with pytest.raises(StepFailed) as error:
                    await reserve(session, task, settings, role="planner", revision=2)
                assert error.value.code == "cost_budget_exceeded"
                await settle(
                    session, task_id, identifier, None, settings.bailian_chat_model
                )
                unknown = await summarize_cost(session, task_id, 1)
                assert unknown["cost_cents"] is None
                assert unknown["reserved_cost_cents"] == 2
                usage = {"input_tokens": 1000, "output_tokens": 100}
                await settle(
                    session, task_id, identifier, usage, settings.bailian_chat_model
                )
                await session.flush()
                await settle(
                    session, task_id, identifier, usage, settings.bailian_chat_model
                )
            async with factory() as session, session.begin():
                summary = await summarize_cost(session, task_id, 1)
                assert summary["cost_complete"]
                assert summary["cost_cents"] == 1
                task = await session.get(AnalysisTask, task_id, with_for_update=True)
                # 实际结算释放多余预留，下一轮沿用累计账本。
                await reserve(session, task, settings, role="analyst", revision=2)

    if sys.platform == "win32":
        with asyncio.Runner(
            loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector())
        ) as runner:
            runner.run(scenario())
    else:
        asyncio.run(scenario())
