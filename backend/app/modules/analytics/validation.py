"""有限程序不变量检查，不重新调用统计函数，也不冒充独立重算。"""

import math
from decimal import Decimal, InvalidOperation
from fractions import Fraction


def validate_result(rows, plan, result):
    checks = {}

    def finite(value):
        if isinstance(value, float):
            return math.isfinite(value)
        if isinstance(value, dict):
            return all(finite(item) for item in value.values())
        if isinstance(value, list):
            return all(finite(item) for item in value)
        return True

    try:
        checks["finite_statistics"] = finite(result)
        checks["sample_bounds"] = 0 <= result["sample_count"] <= len(rows)
        checks["limitations_present"] = bool(result["limitations"])
        operation = plan["operation"]
        if operation == "group_sum":
            params = plan["parameters"]
            group, value = params["group_column"], params["value_column"]
            order = params.get("order", "desc")
            sums, counts = {}, {}
            for row in rows:
                label = "" if row[group] is None else str(row[group]).strip()
                try:
                    number = Decimal(str(row[value]).strip())
                except InvalidOperation:
                    continue
                if not label or not number.is_finite():
                    continue
                sums[label] = sums.get(label, Fraction()) + Fraction(number)
                counts[label] = counts.get(label, 0) + 1
            ranked = sorted(sorted(sums), key=sums.get, reverse=order == "desc")
            items = result["groups"]
            checks["group_fields"] = (result["group_column"], result["value_column"], result["order"]) == (group, value, order)
            checks["group_order"] = bool(ranked) and [item["name"] for item in items] == ranked
            checks["group_sums"] = all(
                Fraction(Decimal(item["sum"])) == sums[item["name"]] and item["count"] == counts[item["name"]]
                for item in items
            )
            checks["group_total"] = Fraction(Decimal(result["total"])) == sum(sums.values())
            checks["group_counts"] = (result["sample_count"] == sum(counts.values())
                                      and result["excluded_count"] == len(rows) - sum(counts.values()))
            return {"passed": all(checks.values()), "checks": checks, "method": "group-sum-rational-v1",
                    "coverage": "从原始记录按有理数独立重算各组与整体合计、样本数、排除数及排序。",
                    "limitations": ["计算核对只覆盖已确认的分组字段和求和字段。"]}
        elif operation == "describe":
            expected_columns = plan["parameters"].get("columns") or list(rows[0])
            checks["describe_columns"] = set(result["columns"]) == set(expected_columns)
            checks["describe_source_counts"] = type(result["sample_count"]) is int and result["sample_count"] == len(rows)
            checks["describe_numeric_sum"] = True
            checks["describe_mean_denominator"] = True
            for name in expected_columns:
                column = result["columns"][name]
                texts = [str(row[name]).strip() for row in rows]
                non_empty = [text for text in texts if text]
                numbers, excluded = [], {"missing": 0, "non_numeric": 0, "non_finite": 0}
                for text in texts:
                    if not text:
                        excluded["missing"] += 1
                        continue
                    try:
                        value = Decimal(text)
                    except InvalidOperation:
                        excluded["non_numeric"] += 1
                        continue
                    if not value.is_finite():
                        excluded["non_finite"] += 1
                        continue
                    if abs(value) > Decimal("1e150") or (value and not float(value)):
                        raise ValueError("源数值超过统计支持范围")
                    numbers.append(Fraction(value) if value else Fraction(0))
                counts = {"row_count": len(rows), "non_empty_count": len(non_empty),
                          "distinct_count": len(set(non_empty)), "numeric_count": len(numbers)}
                checks["describe_source_counts"] &= all(
                    type(column[key]) is int and column[key] == expected for key, expected in counts.items()
                ) and column["excluded"] == excluded
                total = sum(numbers, Fraction(0))
                actual_sum = column["sum"]
                checks["describe_numeric_sum"] &= (
                    actual_sum is None if not numbers else
                    isinstance(actual_sum, str) and Decimal(actual_sum).is_finite() and Fraction(Decimal(actual_sum)) == total
                )
                checks["describe_mean_denominator"] &= (
                    column["mean"] is None if not numbers else
                    math.isclose(column["mean"], float(total / len(numbers)), rel_tol=1e-12, abs_tol=0.0)
                )
            checks["row_counts"] = all(
                column["row_count"] == len(rows)
                and column["numeric_count"] + sum(column["excluded"].values()) == len(rows)
                for column in result["columns"].values()
            )
            checks["ordered_statistics"] = all(
                column["numeric_count"] == 0 or (
                    column["min"] <= column["q1"] <= column["median"] <= column["q3"] <= column["max"]
                    and column["min"] <= column["mean"] <= column["max"]
                    and (column["std"] is None or column["std"] >= 0)
                ) for column in result["columns"].values()
            )
        elif operation == "correlation":
            checks["paired_counts"] = result["sample_count"] + sum(result["excluded"].values()) == len(rows)
            checks["coefficient_bounds"] = (
                result["pearson_r"] is None and result["status"] == "not_computable" and bool(result["reason"])
                or result["pearson_r"] is not None and -1 <= result["pearson_r"] <= 1 and result["sample_count"] >= 3
            )
        elif operation == "anomalies":
            items = result["items"]
            checks["anomaly_counts"] = len(items) == min(100, result["total"]) and 0 <= result["total"] <= result["sample_count"]
            checks["sample_counts"] = result["sample_count"] + sum(result["excluded"].values()) == len(rows)
            checks["source_rows"] = len({item["row_number"] for item in items}) == len(items) and all(
                2 <= item["row_number"] <= len(rows) + 1
                and Decimal(item["value"]) == Decimal(rows[item["row_number"] - 2][plan["parameters"]["column"]])
                for item in items
            )
            if result["thresholds"] is not None:
                bounds = result["thresholds"]
                checks["fences"] = bounds["lower"] <= bounds["q1"] <= bounds["q3"] <= bounds["upper"]
                checks["flagged_outside_fences"] = all(float(item["value"]) < bounds["lower"] or float(item["value"]) > bounds["upper"] for item in items)
        elif operation == "forecast":
            validation = result["validation"]
            checks["period_and_holdout_counts"] = (
                result["period_count"] >= 8 and validation["train_count"] >= 6
                and validation["train_count"] + validation["holdout_count"] == result["period_count"]
                and validation["holdout_count"] == math.ceil(result["period_count"] * .2)
            )
            checks["horizon"] = len(result["forecast"]) == plan["parameters"]["horizon"]
            checks["error_metrics"] = all(validation[method][metric] >= 0 for method in ("ols", "naive_last_value") for metric in ("mae", "rmse"))
            checks["no_confidence_claim"] = "confidence_interval" not in result
        else:
            checks["supported_operation"] = False
    except (KeyError, ValueError, TypeError, ArithmeticError):
        checks["result_shape"] = False
    return {"passed": bool(checks) and all(checks.values()), "checks": checks,
            "method": "analytics-invariants-v1", "coverage": "finite values, sample/count bounds, ordered statistics, available source-row references and forecast split/error shape; describe non-empty/distinct/numeric counts, exact sum and mean denominator checked directly against source rows",
            "limitations": ["描述统计新增源记录计数、精确合计与均值分母核对；未独立重算全部统计公式、四分位或拟合系数；不等同专家语义评价或预测准确性证明。"]}
