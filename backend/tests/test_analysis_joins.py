import pytest
from task_support import PLAN

from app.modules.agents.contracts import AnalysisPlan
from app.modules.execution.calculator import calculate
from app.modules.execution.joins import prepare_rows
from app.modules.validation.checks import independent_check
from app.modules.validation.plan import validate_plan_columns


def test_refunds_aggregate_before_join_and_preserve_totals():
    base = [
        {"订单": "A", "日期": "2026-04-01", "金额": "100", "区域": "华东"},
        {"订单": "B", "日期": "2026-07-01", "金额": "100", "区域": "华东"},
    ]
    refunds = {
        "version": [
            {"订单": "A", "退款": "10"},
            {"订单": "A", "退款": "20"},
            {"订单": "B", "退款": "50"},
        ]
    }
    joins = [
        {
            "version_id": "version",
            "kind": "refund",
            "alias": "refund",
            "left_key": "订单",
            "right_key": "订单",
            "amount_column": "退款",
        }
    ]
    rows, checks = prepare_rows(base, refunds, joins)
    assert len(rows) == 2
    assert rows[0]["refund.退款"] == "30"
    plan = {**PLAN, "subtract_columns": ["refund.退款"]}
    result = calculate(rows, plan)
    assert result["baseline_total"] == "70.00"
    assert result["comparison_total"] == "50.00"
    assert independent_check(rows, plan, result)["passed"]
    assert checks[0]["result_rows"] == checks[0]["base_rows"]


def test_duplicate_dimension_key_cannot_inflate_amounts():
    with pytest.raises(ValueError, match="不唯一"):
        prepare_rows(
            [{"产品": "A"}],
            {"v": [{"产品": "A"}, {"产品": "A"}]},
            [
                {
                    "kind": "lookup",
                    "version_id": "v",
                    "alias": "product",
                    "left_key": "产品",
                    "right_key": "产品",
                }
            ],
        )


def test_refund_order_line_ambiguity_is_rejected():
    with pytest.raises(ValueError, match="只有一行"):
        prepare_rows(
            [{"订单": "A"}, {"订单": "A"}],
            {"v": [{"订单": "A", "退款": "10"}]},
            [
                {
                    "kind": "refund",
                    "version_id": "v",
                    "alias": "refund",
                    "left_key": "订单",
                    "right_key": "订单",
                    "amount_column": "退款",
                }
            ],
        )


@pytest.mark.parametrize("kind", ["lookup", "refund"])
def test_join_cannot_overwrite_existing_amount_column(kind):
    base = [{"订单": "A", "日期": "2026-04-01", "dim.金额": "100"}]
    related = [{"订单": "A", "金额": "1"}]
    join = {
        "version_id": "version", "alias": "dim", "kind": kind,
        "left_key": "订单", "right_key": "订单",
        **({"amount_column": "金额"} if kind == "refund" else {}),
    }
    plan = AnalysisPlan.model_validate({**PLAN, "amount_column": "dim.金额", "joins": [join]})
    with pytest.raises(ValueError, match="重名"):
        validate_plan_columns(plan, {"columns": list(base[0])}, {"version": {"columns": list(related[0])}})
    with pytest.raises(ValueError, match="重名"):
        prepare_rows(base, {"version": related}, [join])
    assert base[0]["dim.金额"] == "100"
