import copy
from decimal import Decimal

import pytest

from app.modules.analytics.service import describe
from app.modules.analytics.validation import validate_result

ROWS = [
    {"订单编号": " A ", "销售额": "10"},
    {"订单编号": "A", "销售额": ""},
    {"订单编号": "B", "销售额": "20.50"},
    {"订单编号": "", "销售额": "NaN"},
    {"订单编号": "C", "销售额": "bad"},
]
PLAN = {"analysis_kind": "analytics", "operation": "describe", "parameters": {"columns": ["订单编号", "销售额"]}}


def test_text_identifiers_missing_amounts_and_different_mean_denominators():
    result = describe(ROWS, PLAN["parameters"])
    identifier, amount = result["columns"]["订单编号"], result["columns"]["销售额"]
    assert identifier["row_count"] == 5
    assert identifier["non_empty_count"] == 4 and identifier["distinct_count"] == 3
    assert identifier["numeric_count"] == 0 and identifier["sum"] is None and identifier["mean"] is None
    assert amount["non_empty_count"] == 4 and amount["distinct_count"] == 4
    assert amount["numeric_count"] == 2 and amount["excluded"] == {"missing": 1, "non_numeric": 1, "non_finite": 1}
    assert amount["sum"] == "30.50" and amount["mean"] == 15.25
    assert amount["mean"] != float(Decimal(amount["sum"]) / identifier["distinct_count"])
    checks = validate_result(ROWS, PLAN, result)
    assert checks["passed"] and checks["checks"]["describe_numeric_sum"]
    assert "未独立重算全部统计公式" in checks["limitations"][0]


def test_hundred_rows_with_ten_missing_amounts_do_not_treat_mean_as_per_identifier():
    rows = [{"订单编号": f"ORDER-{index}", "销售额": "902.355" if index < 90 else ""} for index in range(100)]
    result = describe(rows, PLAN["parameters"])
    identifier, amount = result["columns"]["订单编号"], result["columns"]["销售额"]
    assert identifier["distinct_count"] == 100
    assert amount["numeric_count"] == 90 and amount["excluded"]["missing"] == 10
    assert Decimal(amount["sum"]) == Decimal("81211.950")
    assert amount["mean"] == 902.355
    assert Decimal(amount["sum"]) / identifier["distinct_count"] != Decimal(str(amount["mean"]))
    assert validate_result(rows, PLAN, result)["passed"]


def test_describe_preserves_exact_decimal_sum_across_magnitudes_and_cancellation():
    rows = [{"x": value} for value in ["1e150", "-1e150", "0.1", "0.2", "1e-200"]]
    plan = {"operation": "describe", "parameters": {"columns": ["x"]}}
    result = describe(rows, plan["parameters"])
    exact = Decimal("0.3" + "0" * 198 + "1")
    assert Decimal(result["columns"]["x"]["sum"]) == exact
    assert validate_result(rows, plan, result)["passed"]


def test_non_empty_identifier_count_preserves_case_and_leading_zeroes():
    result = describe([{"id": value} for value in ["001", "1", "a", "A", " a ", " "]], {"columns": ["id"]})
    assert result["columns"]["id"]["non_empty_count"] == 5
    assert result["columns"]["id"]["distinct_count"] == 4


@pytest.mark.parametrize("values,expected", [(["0e-999999999", "1"], "1"), (["0e-999999999", "0"], "0")])
def test_zero_exponent_does_not_expand_decimal_precision(values, expected):
    rows = [{"x": value} for value in values]
    plan = {"operation": "describe", "parameters": {"columns": ["x"]}}
    result = describe(rows, plan["parameters"])
    assert result["columns"]["x"]["sum"] == expected
    assert validate_result(rows, plan, result)["passed"]


@pytest.mark.parametrize("field,value", [
    ("non_empty_count", 5), ("distinct_count", 5), ("numeric_count", 5),
    ("sum", "30.51"), ("sum", "NaN"), ("sum", 30.5), ("mean", 13.0),
])
def test_source_validation_rejects_forged_counts_sum_and_wrong_mean_denominator(field, value):
    result = describe(ROWS, PLAN["parameters"])
    result["columns"]["销售额"][field] = value
    checks = validate_result(ROWS, PLAN, result)
    assert not checks["passed"]
    if field == "mean":
        assert checks["checks"]["ordered_statistics"]
        assert not checks["checks"]["describe_mean_denominator"]


def test_source_validation_rejects_omitted_requested_column():
    result = copy.deepcopy(describe(ROWS, PLAN["parameters"]))
    del result["columns"]["销售额"]
    assert not validate_result(ROWS, PLAN, result)["passed"]
