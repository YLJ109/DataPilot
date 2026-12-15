from types import SimpleNamespace

import pytest

from app.modules.tasks.schemas import TaskDetail


@pytest.mark.parametrize("model,tool,remaining,exhausted", [
    (3, 4, (4, 7), False),
    (7, 4, (0, 7), True),
    (3, 11, (4, 0), True),
    (9, 12, (0, 0), True),
])
def test_task_detail_budget_uses_actual_limits(model, tool, remaining, exhausted):
    detail = TaskDetail.model_construct(model_call_count=model, tool_call_count=tool)
    detail.set_conversation_budget(SimpleNamespace(task_max_model_calls=7, task_max_tool_calls=11))
    output = detail.model_dump()
    assert (output["model_calls_remaining"], output["tool_calls_remaining"]) == remaining
    assert output["conversation_budget_exhausted"] is exhausted
    assert detail.model_call_count == model and detail.tool_call_count == tool
