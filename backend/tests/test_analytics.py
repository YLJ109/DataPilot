import asyncio
import os
from datetime import date, timedelta
from decimal import Decimal

import pytest
from task_support import harness

from app.modules.analytics.service import anomalies, correlation, describe, forecast


def test_describe_keeps_zero_and_counts_each_exclusion():
    result = describe([{"x": value} for value in ["0", "2", "4", "", "bad", "NaN"]], {"columns": ["x"]})
    column = result["columns"]["x"]
    assert column["min"] == 0 and column["mean"] == column["median"] == 2
    assert column["std"] == 2 and column["q1"] == 1 and column["q3"] == 3
    assert column["numeric_count"] == 3
    assert column["excluded"] == {"missing": 1, "non_numeric": 1, "non_finite": 1}


def test_correlation_uses_complete_pairs_and_reports_constants():
    rows = [{"a": str(index), "b": str(index * 2)} for index in range(4)]
    rows.extend([{"a": "", "b": "100"}, {"a": "nan", "b": "bad"}])
    result = correlation(rows, {"x_column": "a", "y_column": "b"})
    assert result["pearson_r"] == pytest.approx(1)
    assert result["sample_count"] == 4 and result["excluded"]["missing"] == 1
    constant = correlation([{"a": "0", "b": str(index)} for index in range(4)], {"x_column": "a", "y_column": "b"})
    assert constant["pearson_r"] is None and constant["reason"] == "constant_column"
    assert correlation(rows[:2], {"x_column": "a", "y_column": "b"})["reason"] == "insufficient_pairs"


@pytest.mark.parametrize("scale", ["1e-200", "1", "1e149"])
@pytest.mark.parametrize("sign", [-1, 1])
def test_correlation_is_invariant_under_supported_scales(scale, sign):
    xs, ys = [-3, -1, 0, 2, 4], [2, -2, 1, 3, 5]
    parameters = {"x_column": "a", "y_column": "b"}
    expected = correlation([{"a": str(x), "b": str(y * sign)} for x, y in zip(xs, ys)], parameters)
    factor = Decimal(scale)
    rows = [{"a": str(Decimal(x) * factor), "b": str(Decimal(y * sign) * factor)} for x, y in zip(xs, ys)]
    result = correlation(rows, parameters)
    assert result["status"] == "computed"
    assert result["pearson_r"] == pytest.approx(expected["pearson_r"])
    constant = correlation([{**row, "a": str(factor)} for row in rows], parameters)
    assert constant["status"] == "not_computable" and constant["reason"] == "constant_column"


def test_correlation_preserves_variation_before_float_conversion():
    # These distinct source values all collapse to the same binary float.
    rows = [{"a": str(10**25 + index), "b": str(-10**25 - index)} for index in range(4)]
    result = correlation(rows, {"x_column": "a", "y_column": "b"})
    assert result["pearson_r"] == pytest.approx(-1)
    for value in ("1e200", "-1e200"):
        with pytest.raises(ValueError, match="1e150"):
            correlation([{"a": value, "b": str(index)} for index in range(4)], {"x_column": "a", "y_column": "b"})


def test_iqr_returns_true_source_rows_and_caps_samples():
    rows = [{"x": "0"} for _ in range(1000)] + [{"x": "100"} for _ in range(101)]
    result = anomalies(rows, {"column": "x"})
    assert result["total"] == 101 and len(result["items"]) == 100
    assert result["items"][0] == {"row_number": 1002, "value": "100"}
    assert result["thresholds"]["lower"] == result["thresholds"]["upper"] == 0
    assert anomalies(rows[:3], {"column": "x"})["reason"] == "insufficient_samples"


def series(count=10):
    return [{"date": (date(2026, 1, 1) + timedelta(days=index)).isoformat(), "value": str(2 * index + 3)} for index in range(count)]


def test_forecast_uses_time_holdout_and_naive_baseline():
    parameters = {"date_column": "date", "value_column": "value", "frequency": "day", "horizon": 2}
    result = forecast(series(), parameters)
    assert result["validation"]["train_count"] == 8
    assert result["validation"]["holdout_count"] == 2
    assert result["validation"]["ols"]["mae"] == result["validation"]["ols"]["rmse"] == 0
    assert result["validation"]["naive_last_value"]["mae"] == 3
    assert result["forecast"] == [{"period": "2026-01-11", "value": 23}, {"period": "2026-01-12", "value": 25}]
    changed = series()
    changed[-1]["value"] = "1000"
    assert forecast(changed, parameters)["validation"]["ols"]["mae"] > 400


@pytest.mark.parametrize("frequency", ["week", "month"])
def test_forecast_aggregates_decimal_and_handles_calendar_boundaries(frequency):
    periods = ([date(2025, 6 + index, 1) for index in range(7)] + [date(2026, 1, 1)]
               if frequency == "month" else [date(2026, 1, 1) + timedelta(weeks=index) for index in range(8)])
    rows = [{"date": period.isoformat(), "value": value} for period in periods for value in ("0.1", "0.2")]
    result = forecast(rows, {"date_column": "date", "value_column": "value", "frequency": frequency, "horizon": 1})
    assert result["period_count"] == 8 and result["sample_count"] == 16
    assert all(item["value"] == "0.3" for item in result["observed"])
    assert result["forecast"][0]["value"] == pytest.approx(.3)
    assert result["forecast"][0]["period"] == ("2026-02-01" if frequency == "month" else "2026-02-23")
    assert result["validation"]["naive_last_value"]["mae"] == 0


def test_zero_forecast_and_unrepresentable_values_are_explicit():
    rows = [{**row, "value": "0"} for row in series(8)]
    result = forecast(rows, {"date_column": "date", "value_column": "value", "frequency": "day", "horizon": 1})
    assert result["forecast"][0]["value"] == 0
    assert result["validation"]["ols"]["mae"] == 0
    with pytest.raises(ValueError):
        describe([{"x": "1e151"}], {"columns": ["x"]})
    with pytest.raises(ValueError):
        describe([{"x": "1e-10000"}], {"columns": ["x"]})


@pytest.mark.parametrize("mutation", ["missing_period", "ambiguous_date", "missing_value", "too_short"])
def test_forecast_refuses_unsupported_observations(mutation):
    rows = series()
    if mutation == "missing_period":
        rows.pop(3)
    elif mutation == "ambiguous_date":
        rows[0]["date"] = "01/02/2026"
    elif mutation == "missing_value":
        rows[0]["value"] = ""
    else:
        rows = rows[:7]
    with pytest.raises(ValueError):
        forecast(rows, {"date_column": "date", "value_column": "value", "frequency": "day", "horizon": 2})


@pytest.mark.skipif(os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="需要真实PostgreSQL隔离API测试")
def test_analytics_api_authorization_frozen_version_and_integrity(tmp_path):
    async def scenario():
        async with harness(tmp_path) as (owner, other, factory, settings, dataset, version):
            root = f"/api/v1/analytics/{dataset.id}/versions/{version.id}"
            result = await owner.post(root + "/describe", json={"columns": ["金额"]})
            assert result.status_code == 200, result.text
            assert result.json()["columns"]["金额"]["mean"] == 125
            assert result.json()["version_id"] == str(version.id)
            assert result.headers["Cache-Control"] == "no-store"
            assert (await other.post(root + "/describe", json={})).status_code == 422
            assert (await owner.post(root + "/describe", json={"columns": ["invented"]})).status_code == 422
            assert (await owner.post(root + "/forecast", json={"date_column": "日期", "value_column": "金额", "frequency": "day", "horizon": 13})).status_code == 422
            missing = await owner.post(root + "/correlation", json={"x_column": "金额", "y_column": "金额"})
            assert missing.status_code == 200 and missing.json()["pearson_r"] == pytest.approx(1)
            assert (await owner.post(root + "/anomalies", json={"column": "金额"})).status_code == 200
            # 实际变更固定版本文件内容，必须拒绝SHA不一致，不读取成另一版本。
            stored = next(path for path in tmp_path.iterdir() if path.is_file())
            stored.write_bytes(b"tampered")
            damaged = await owner.post(root + "/describe", json={})
            assert damaged.status_code == 422 and damaged.json()["error"]["code"] == "analytics_not_computable"

    asyncio.run(scenario())
