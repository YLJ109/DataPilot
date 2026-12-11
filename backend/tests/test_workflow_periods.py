from copy import deepcopy
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError
from task_support import PLAN

from app.modules.workflows.periods import freeze_periods
from app.modules.workflows.schemas import RollingPeriod, WorkflowCreate, WorkflowUpdate


def template(unit="month", count=1, timezone="Asia/Shanghai"):
    return {"question": "2026年第三季度较第二季度销售额变化", "plan": deepcopy(PLAN), "related_inputs": [],
            "rolling_period": {"unit": unit, "count": count, "timezone": timezone}}


@pytest.mark.parametrize("unit,count,anchor,baseline,comparison", [
    ("day", 1, "2026-03-01T00:00:00+08:00", ("2026-02-27", "2026-02-27"), ("2026-02-28", "2026-02-28")),
    ("day", 2, "2024-03-02T12:00:00+08:00", ("2024-02-27", "2024-02-28"), ("2024-02-29", "2024-03-01")),
    ("week", 1, "2026-01-01T12:00:00+08:00", ("2025-12-15", "2025-12-21"), ("2025-12-22", "2025-12-28")),
    ("week", 2, "2026-01-05T00:00:00+08:00", ("2025-12-08", "2025-12-21"), ("2025-12-22", "2026-01-04")),
    ("month", 1, "2024-03-31T23:59:59+08:00", ("2024-01-01", "2024-01-31"), ("2024-02-01", "2024-02-29")),
    ("month", 1, "2025-03-01T00:00:00+08:00", ("2025-01-01", "2025-01-31"), ("2025-02-01", "2025-02-28")),
    ("month", 2, "2026-01-01T00:00:00+08:00", ("2025-09-01", "2025-10-31"), ("2025-11-01", "2025-12-31")),
    ("month", 24, "2026-01-01T00:00:00+08:00", ("2022-01-01", "2023-12-31"), ("2024-01-01", "2025-12-31")),
])
def test_periods_use_complete_calendar_units(unit, count, anchor, baseline, comparison):
    original = template(unit, count)
    before = deepcopy(original)
    frozen = freeze_periods(original, datetime.fromisoformat(anchor))
    assert frozen["plan"]["baseline"] == dict(zip(("start", "end"), baseline, strict=True))
    assert frozen["plan"]["comparison"] == dict(zip(("start", "end"), comparison, strict=True))
    assert frozen["period_anchor"] == anchor
    assert original == before
    assert frozen["plan"]["filters"] == original["plan"]["filters"]
    assert {key: value for key, value in frozen["plan"].items() if key not in {"baseline", "comparison"}} == {
        key: value for key, value in original["plan"].items() if key not in {"baseline", "comparison"}
    }


def test_business_timezone_midnight_changes_period_without_including_partial_units():
    anchor = datetime(2026, 1, 1, 16, tzinfo=UTC)
    shanghai = freeze_periods(template("day"), anchor)
    utc = freeze_periods(template("day", timezone="UTC"), anchor)
    assert shanghai["plan"]["comparison"] == {"start": "2026-01-01", "end": "2026-01-01"}
    assert utc["plan"]["comparison"] == {"start": "2025-12-31", "end": "2025-12-31"}
    assert freeze_periods(template(), datetime(2024, 2, 29, 16, tzinfo=UTC))["plan"]["comparison"]["end"] == "2024-02-29"


def test_retry_preserves_anchor_and_effective_question_without_prefix_accumulation():
    original = template()
    first = freeze_periods(original, datetime(2026, 1, 1, tzinfo=UTC))
    retried = freeze_periods(first, datetime(2026, 4, 1, tzinfo=UTC))
    assert retried == first
    assert first["source_question"] == original["question"]
    assert first["question"].startswith("本次滚动分析以以下冻结日期为准：基期2025-11-01至2025-11-30；对比期2025-12-01至2025-12-31。")
    assert first["question"].count(original["question"]) == 1
    assert "历史期间仅用于模板背景" in first["question"]
    first["plan"]["filters"]["区域"] = ["华东"]
    assert original["plan"]["filters"] == {}


def test_fixed_template_is_copied_without_changing_question_or_periods():
    original = template()
    original["rolling_period"] = None
    frozen = freeze_periods(original, datetime.now(UTC))
    assert frozen == original and frozen is not original and frozen["plan"] is not original["plan"]
    assert "period_anchor" not in frozen and "source_question" not in frozen


@pytest.mark.parametrize("count", [0, 25, True, 1.0, "1"])
def test_invalid_rolling_count_rejected(count):
    with pytest.raises(ValidationError):
        RollingPeriod(unit="day", count=count)


def test_workflow_schema_supports_refresh_source_and_explicit_null_reset():
    created = WorkflowCreate(name="滚动工作流", source_task_id=uuid4(), version_policy="refresh_source",
                             rolling_period={"unit": "month", "count": 1}, interval_minutes=60, max_runs=3)
    assert created.rolling_period.timezone == "Asia/Shanghai"
    assert WorkflowUpdate().model_dump(exclude_unset=True) == {}
    assert WorkflowUpdate(rolling_period=None).model_dump(exclude_unset=True) == {"rolling_period": None}
    with pytest.raises(ValidationError):
        RollingPeriod(unit="quarter", count=1)
    with pytest.raises(ValidationError):
        RollingPeriod(unit="day", count=1, timezone="Europe/London")


@pytest.mark.parametrize("kind", ["analytics", "source_query", "related", "join"])
def test_rolling_rejects_generic_and_related_plans(kind):
    value = template()
    if kind in {"analytics", "source_query"}:
        value["plan"] = {"analysis_kind": kind}
    elif kind == "related":
        value["related_inputs"] = [{"dataset_id": str(uuid4()), "version_id": str(uuid4())}]
    else:
        value["plan"]["joins"] = [{"version_id": str(uuid4()), "alias": "lookup", "kind": "lookup", "left_key": "id", "right_key": "id"}]
    with pytest.raises(ValueError, match="无关联表"):
        freeze_periods(value, datetime.now(UTC))


def test_naive_invalid_saved_anchor_and_overlong_question_fail_without_truncation():
    with pytest.raises(ValueError, match="含时区"):
        freeze_periods(template(), datetime(2026, 1, 1))
    for anchor in ("invalid", "2026-01-01T00:00:00", None):
        value = {**template(), "period_anchor": anchor}
        with pytest.raises(ValueError, match="锚点"):
            freeze_periods(value, datetime.now(UTC))
    value = template()
    value["question"] = "长" * 2000
    with pytest.raises(ValueError, match="2000"):
        freeze_periods(value, datetime.now(UTC))
    assert len(value["question"]) == 2000


def test_calendar_underflow_is_a_controlled_error():
    with pytest.raises(ValueError, match="日历日期范围"):
        freeze_periods(template(timezone="UTC"), datetime(1, 1, 1, tzinfo=UTC))
