"""有限程序不变量检查，不重新调用统计函数，也不冒充独立重算。"""

import math
from decimal import Decimal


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
        if operation == "describe":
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
            "method": "analytics-invariants-v1", "coverage": "finite values, sample/count bounds, ordered statistics, available source-row references and forecast split/error shape",
            "limitations": ["未独立重算统计公式、四分位或拟合系数；不等同专家语义评价或预测准确性证明。"]}
