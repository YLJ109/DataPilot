"""通用程序统计；标准库实现，不执行模型生成代码。"""

import asyncio
import math
import re
import statistics
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, localcontext

from app.core.exception_handlers import ApiError
from app.modules.artifacts.service import get_file_source
from app.modules.datasets.analysis import analysis_version, read_analysis_rows

LIMITATIONS = [
    "仅针对指定冻结版本的实际记录，不推断总体或因果关系。",
    "数值先按Decimal解析及聚合，再以双精度浮点计算统计量；不用于金额账务核算。",
]


def numeric(raw):
    text = str(raw).strip()
    if not text:
        return None, "missing"
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None, "non_numeric"
    if not value.is_finite():
        return None, "non_finite"
    if abs(value) > Decimal("1e150"):
        raise ValueError("数值绝对值超过统计支持范围1e150")
    if value and not float(value):
        raise ValueError("数值小于双精度统计可表示范围")
    return value, None


def require_columns(rows, columns):
    if not rows:
        raise ValueError("数据版本没有可分析记录")
    if not set(columns) <= set(rows[0]):
        raise ValueError("参数包含不存在的字段")


def values_for(rows, column):
    values, excluded = [], {"missing": 0, "non_numeric": 0, "non_finite": 0}
    for number, row in enumerate(rows, 2):
        value, reason = numeric(row[column])
        if reason:
            excluded[reason] += 1
        else:
            values.append((number, value))
    return values, excluded


def quartiles(values):
    return statistics.quantiles(values, n=4, method="inclusive") if len(values) > 1 else [values[0]] * 3


def decimal_sum(values):
    if not values:
        return None
    values = [value for value in values if value]
    if not values:
        return Decimal(0)
    # Preserve every accepted decimal place, including mixed magnitudes and
    # cancellation; the default Decimal precision can silently round the sum.
    with localcontext() as context:
        context.prec = max(28, max(value.adjusted() for value in values)
                           - min(value.as_tuple().exponent for value in values)
                           + len(str(len(values))) + 2)
        return sum(values, Decimal(0))


def explicit_group_sum(question, columns):
    """只解析明确列名且无筛选条件的单表求和。"""
    match = re.fullmatch(
        r"(?:请)?按(?P<group>[^，,]+?)分组[，,]?(?:统计|计算|汇总)?"
        r"(?:(?:每位|每个|各)(?P=group)的?)?(?P<value>[^，,]+?)(?:总和|合计|求和|总计)"
        r"[，,]?(?:并)?(?:按(?P=value))?(?P<order>从高到低|从低到高|降序|升序)(?:排序|排列)?[。.]?",
        question.strip(),
    )
    if not match:
        return None
    group, value, order = match.groups()
    if group == value or not {group, value} <= set(columns):
        return None
    return {"group_column": group, "value_column": value,
            "order": "asc" if order in ("从低到高", "升序") else "desc"}


def group_sum(rows, parameters):
    group, value = parameters["group_column"], parameters["value_column"]
    require_columns(rows, [group, value])
    if group == value:
        raise ValueError("分组与求和字段必须不同")
    buckets = {}
    for row in rows:
        label = "" if row[group] is None else str(row[group]).strip()
        amount, reason = numeric(row[value])
        if not label or reason:
            continue
        buckets.setdefault(label, []).append(amount)
        if len(buckets) > 200:
            raise ValueError("分组超过 200 个，请选择更粗的分组字段")
    if not buckets:
        raise ValueError("没有同时具备有效分组和数值的记录")
    groups = [
        {"name": label, "sum": str(decimal_sum(buckets[label])), "count": len(buckets[label])}
        for label in sorted(buckets)
    ]
    order = parameters.get("order", "desc")
    groups.sort(key=lambda item: Decimal(item["sum"]), reverse=order == "desc")
    count = sum(item["count"] for item in groups)
    return {
        "group_column": group, "value_column": value, "order": order, "groups": groups,
        "sample_count": count, "excluded_count": len(rows) - count,
        "total": str(decimal_sum([Decimal(item["sum"]) for item in groups])),
        "limitations": ["仅统计当前主表。分组去除首尾空白，排除空分组和无效数值，保留零值。合计相同按组名升序排列。"],
    }


def describe(rows, parameters):
    columns = parameters.get("columns") or list(rows[0] if rows else [])
    require_columns(rows, columns)
    if len(set(columns)) != len(columns):
        raise ValueError("描述字段不能重复")
    result = {}
    for column in columns:
        numbered, excluded = values_for(rows, column)
        decimals = [value for _, value in numbered]
        total = decimal_sum(decimals)
        non_empty = [str(row[column]).strip() for row in rows if str(row[column]).strip()]
        values = [float(value) for value in decimals]
        q = quartiles(values) if values else [None] * 3
        result[column] = {
            "row_count": len(rows), "non_empty_count": len(non_empty), "distinct_count": len(set(non_empty)),
            "numeric_count": len(values), "excluded": excluded,
            "sum": str(total) if total is not None else None,
            "min": min(values) if values else None, "max": max(values) if values else None,
            "mean": float(total / len(values)) if values else None,
            "median": statistics.median(values) if values else None,
            "std": statistics.stdev(values) if len(values) >= 2 else None,
            "q1": q[0], "q2": q[1], "q3": q[2],
        }
    return {"sample_count": len(rows), "columns": result,
            "limitations": [*LIMITATIONS, "sum为有限数值的精确Decimal合计，未找到数值时为null；mean=sum/numeric_count，仅表示有效数值记录均值，不是去重标识的平均金额。",
                            "non_empty_count与distinct_count按去除首尾空白后的非空原始文本计数；区分大小写并保留前导零，行数不等于唯一业务标识数。",
                            "std为样本标准差(ddof=1)，四分位使用inclusive线性插值；缺失、非数值、非有限值按列分别排除并计数。"]}


def correlation(rows, parameters):
    x, y = parameters["x_column"], parameters["y_column"]
    require_columns(rows, [x, y])
    pairs, excluded = [], {"missing": 0, "non_numeric": 0, "non_finite": 0}
    for row in rows:
        left, left_reason = numeric(row[x])
        right, right_reason = numeric(row[y])
        reasons = {left_reason, right_reason}
        reason = next((name for name in ("non_finite", "non_numeric", "missing") if name in reasons), None)
        if reason:
            excluded[reason] += 1
        else:
            pairs.append((left, right))
    xs, ys = [pair[0] for pair in pairs], [pair[1] for pair in pairs]
    reason = "insufficient_pairs" if len(pairs) < 3 else "constant_column" if len(set(xs)) == 1 or len(set(ys)) == 1 else None

    def scaled(values):
        # Pearson对平移和正比例缩放不变。先在Decimal域消去偏移并缩放，
        # 避免有效小数的平方下溢，以及大偏移在转float时吞掉真实变化。
        centered = [value - values[0] for value in values]
        scale = max(abs(value) for value in centered)
        return [float(value / scale) for value in centered]

    return {"status": "not_computable" if reason else "computed", "reason": reason,
            "sample_count": len(pairs), "excluded": excluded,
            "pearson_r": statistics.correlation(scaled(xs), scaled(ys)) if reason is None else None,
            "limitations": [*LIMITATIONS, "仅使用两列均为有限数值的成对记录，至少3对；排除原因按非有限、非数值、缺失优先级每行计一次；相关不代表因果。"]}


def anomalies(rows, parameters):
    column = parameters["column"]
    require_columns(rows, [column])
    numbered, excluded = values_for(rows, column)
    values = [float(value) for _, value in numbered]
    if len(values) < 4:
        return {"status": "not_computable", "reason": "insufficient_samples", "sample_count": len(values),
                "excluded": excluded, "thresholds": None, "total": 0, "items": [], "limitations": LIMITATIONS}
    q1, _, q3 = quartiles(values)
    spread = q3 - q1
    lower, upper = q1 - 1.5 * spread, q3 + 1.5 * spread
    found = [(number, value) for number, value in numbered if float(value) < lower or float(value) > upper]
    return {"status": "computed", "reason": None, "sample_count": len(values), "excluded": excluded,
            "thresholds": {"q1": q1, "q3": q3, "iqr": spread, "lower": lower, "upper": upper, "multiplier": 1.5},
            "total": len(found), "items": [{"row_number": number, "value": str(value)} for number, value in found[:100]],
            "limitations": [*LIMITATIONS, "IQR围栏仅标记统计异常，不等同数据错误；返回按源文件顺序的前100条，行号包括第1行表头。"]}


def next_period(value, frequency):
    if frequency == "day":
        return value + timedelta(days=1)
    if frequency == "week":
        return value + timedelta(days=7)
    return date(value.year + (value.month == 12), value.month % 12 + 1, 1)


def fit_line(values):
    center = (len(values) - 1) / 2
    average = statistics.fmean(values)
    slope = sum((index - center) * (value - average) for index, value in enumerate(values)) / sum((index - center) ** 2 for index in range(len(values)))
    return average - slope * center, slope


def forecast(rows, parameters):
    date_column, value_column = parameters["date_column"], parameters["value_column"]
    require_columns(rows, [date_column, value_column])
    frequency, horizon = parameters["frequency"], parameters["horizon"]
    totals = {}
    for number, row in enumerate(rows, 2):
        text = row[date_column].strip()
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
            raise ValueError(f"第{number}行日期必须为无歧义的YYYY-MM-DD")
        try:
            when = date.fromisoformat(text)
        except ValueError:
            raise ValueError(f"第{number}行日期无效，要求YYYY-MM-DD实际日历日期") from None
        period = when.replace(day=1) if frequency == "month" else when - timedelta(days=when.weekday()) if frequency == "week" else when
        value, reason = numeric(row[value_column])
        if reason:
            raise ValueError(f"第{number}行预测数值缺失或无效，不自动填零")
        totals[period] = totals.get(period, Decimal(0)) + value
        if abs(totals[period]) > Decimal("1e150"):
            raise ValueError("周期聚合结果超过统计支持范围1e150")
    periods = sorted(totals)
    if len(periods) < 8:
        raise ValueError("线性趋势预测至少需要8个连续观测期")
    if any(next_period(left, frequency) != right for left, right in zip(periods, periods[1:])):
        raise ValueError("观测周期不连续，不自动补零或猜测缺期")
    values = [float(totals[period]) for period in periods]
    holdout = math.ceil(len(values) * .2)
    split = len(values) - holdout
    intercept, slope = fit_line(values[:split])
    predicted = [intercept + slope * index for index in range(split, len(values))]

    def errors(predictions):
        residuals = [actual - expected for actual, expected in zip(values[split:], predictions, strict=True)]
        return {"mae": statistics.fmean(abs(value) for value in residuals),
                "rmse": math.sqrt(statistics.fmean(value * value for value in residuals))}

    validation = {"train_count": split, "holdout_count": holdout, "split": "last_20_percent_ceiling",
                  "ols": errors(predicted), "naive_last_value": errors([values[split - 1]] * holdout)}
    intercept, slope = fit_line(values)
    future, cursor = [], periods[-1]
    for offset in range(horizon):
        cursor = next_period(cursor, frequency)
        future.append({"period": cursor.isoformat(), "value": intercept + slope * (len(values) + offset)})
    return {"sample_count": len(rows), "period_count": len(periods),
            "observed": [{"period": period.isoformat(), "value": str(totals[period])} for period in periods[-100:]],
            "observed_truncated": len(periods) > 100, "validation": validation, "forecast": future,
            "model": {"method": "ordinary_least_squares", "intercept": intercept, "slope": slope},
            "limitations": [*LIMITATIONS, "按周期sum聚合，保留末100个观测期；最后20%时间留出不参与该次训练，naive使用训练末值作固定起点预测。",
                            "仅简单线性趋势，未建模季节性、外生变量或结构变化，可能产生负预测；没有置信区间，不承诺预测准确。"]}


async def analyze(session, settings, owner_id, dataset_id, version_id, operation, parameters):
    try:
        version = await analysis_version(session, owner_id, dataset_id, version_id)
        source = await get_file_source(session, owner_id, version.artifact_id, settings.storage_dir)
        rows = await asyncio.to_thread(read_analysis_rows, source)
        result = await asyncio.to_thread({"group_sum": group_sum, "describe": describe, "correlation": correlation,
                                          "anomalies": anomalies, "forecast": forecast}[operation], rows, parameters)
    except OSError:
        raise ApiError(422, "analytics_source_unavailable", "冻结版本资料文件不可用") from None
    except (ValueError, ArithmeticError) as error:
        raise ApiError(422, "analytics_not_computable", str(error)) from None
    return {"dataset_id": str(dataset_id), "version_id": str(version_id),
            "operation": operation, "parameters": parameters, "source_row_count": len(rows), **result}
