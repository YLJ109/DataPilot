from copy import deepcopy

import pytest
from task_support import PLAN

from app.modules.agents.contracts import AnalysisPlan
from app.modules.execution.calculator import calculate
from app.modules.validation.checks import independent_check

DATA = [
    {
        "日期": "2026-04-01",
        "金额": "100.00",
        "退款": "10.00",
        "优惠": "5.00",
        "订单": "A",
        "区域": "华东",
        "产品": "P",
    },
    {
        "日期": "2026-04-01",
        "金额": "100.00",
        "退款": "0.00",
        "优惠": "0.00",
        "订单": "A",
        "区域": "华东",
        "产品": "P",
    },
    {
        "日期": "2026-05-01",
        "金额": "100.00",
        "退款": "20.00",
        "优惠": "0.00",
        "订单": "B",
        "区域": "华西",
        "产品": "Q",
    },
    {
        "日期": "2026-07-01",
        "金额": "200.00",
        "退款": "50.00",
        "优惠": "0.00",
        "订单": "C",
        "区域": "华西",
        "产品": "Q",
    },
]


def plan(kind):
    return AnalysisPlan.model_validate(
        {
            **PLAN,
            "metric_kind": kind,
            "order_column": "订单",
            "refund_column": "退款",
            "subtract_columns": ["优惠"],
            "dimension_columns": ["区域", "产品"],
            "trend": "month",
        }
    ).model_dump(mode="json")


@pytest.mark.parametrize("invalid", [None, {"groups": None}, {"groups": [1]}, {"statistics": {"baseline": []}}, {"trend": [{"period": []}]}])
def test_malformed_candidate_output_is_rejected(invalid):
    assert not independent_check(DATA, plan("sales"), invalid)["passed"]


@pytest.mark.parametrize(
    ("kind", "baseline", "comparison"),
    [
        ("sales", "300.00", "200.00"),
        ("net_sales", "265.00", "150.00"),
        ("orders", "2", "1"),
        ("average_order", "132.50", "150.00"),
        ("refunds", "30.00", "50.00"),
        ("refund_rate", "0.1", "0.25"),
    ],
)
def test_supported_metrics_are_independently_checked(kind, baseline, comparison):
    configured = plan(kind)
    result = calculate(DATA, configured)
    assert result["baseline_total"] == baseline
    assert result["comparison_total"] == comparison
    assert independent_check(DATA, configured, result)["passed"]
    if kind in {"average_order", "refund_rate"}:
        assert all(group["contribution"] is None for group in result["groups"])
    tampered = deepcopy(result)
    tampered["statistics"]["baseline"]["orders"] += 1
    assert not independent_check(DATA, configured, tampered)["passed"]
    tampered = deepcopy(result)
    tampered["trend"][0]["value"] = "9999"
    assert not independent_check(DATA, configured, tampered)["passed"]


def test_zero_sales_refund_rate_is_unknown_and_not_fabricated_zero():
    data = deepcopy(DATA)
    for row in data[:3]:
        row["金额"], row["退款"] = "0.00", "0.00"
    configured = plan("refund_rate")
    result = calculate(data, configured)
    assert result["baseline_total"] is None
    assert result["delta"] is None
    assert independent_check(data, configured, result)["passed"]


@pytest.mark.parametrize("field", ["日期", "区域", "产品"])
def test_one_order_cannot_silently_span_dates_or_dimensions(field):
    data = deepcopy(DATA)
    data[1][field] = "2026-04-02" if field == "日期" else "另一分组"
    with pytest.raises(ValueError, match="订单"):
        calculate(data, plan("orders"))


def test_plan_rejects_double_refund_deduction_and_missing_order_identity():
    with pytest.raises(ValueError, match="重复扣除"):
        AnalysisPlan.model_validate({**plan("net_sales"), "subtract_columns": ["退款"]})
    with pytest.raises(ValueError, match="订单标识"):
        AnalysisPlan.model_validate({**PLAN, "metric_kind": "orders"})
