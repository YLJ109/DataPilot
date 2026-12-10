"""受限容器内的销售统计；标准库、Decimal，输入来自已确认计划。"""

import json
import sys
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation


def money(raw, row_number, column):
    try:
        text = str(raw).strip()
        value = Decimal(text)
        if (
            len(text) > 32
            or not value.is_finite()
            or abs(value) > Decimal("1e15")
            or value.as_tuple().exponent < -2
        ):
            raise ValueError
        return value
    except InvalidOperation, ValueError, TypeError:
        raise ValueError(
            f"第 {row_number} 行 {column} 金额无效，要求最多两位小数"
        ) from None


def bucket_start(when, frequency):
    if frequency == "month":
        return when.replace(day=1)
    if frequency == "week":
        return when - timedelta(days=when.weekday())
    return when


def empty_bucket():
    return {
        "sales": Decimal(0),
        "refunds": Decimal(0),
        "deductions": Decimal(0),
        "rows": 0,
        "orders": set(),
    }


def summarize(bucket):
    net = bucket["sales"] - bucket["refunds"] - bucket["deductions"]
    orders = len(bucket["orders"])
    return {
        "sales": format(bucket["sales"], ".2f"),
        "refunds": format(bucket["refunds"], ".2f"),
        "deductions": format(bucket["deductions"], ".2f"),
        "net_sales": format(net, ".2f"),
        "orders": orders,
        "average_order": format(
            (net / orders).quantize(Decimal(".01"), rounding=ROUND_HALF_UP), ".2f"
        )
        if orders
        else None,
        "refund_rate": str(bucket["refunds"] / bucket["sales"])
        if bucket["sales"]
        else None,
        "row_count": bucket["rows"],
    }


def calculate(rows, plan):
    kind = plan.get("metric_kind", "net_sales")
    dimensions = plan.get("dimension_columns") or (
        [plan["dimension_column"]] if plan.get("dimension_column") else []
    )
    frequency = plan.get("trend", "none")
    periods = [
        (date.fromisoformat(plan[key]["start"]), date.fromisoformat(plan[key]["end"]))
        for key in ("baseline", "comparison")
    ]
    totals = [empty_bucket(), empty_bucket()]
    groups, timeline, order_locations = {}, {}, {}
    for row_number, row in enumerate(rows, 2):
        if any(
            row.get(column) not in allowed
            for column, allowed in plan.get("filters", {}).items()
        ):
            continue
        try:
            when = date.fromisoformat(row[plan["date_column"]].strip())
        except KeyError, TypeError, ValueError:
            raise ValueError(f"第 {row_number} 行日期无效，要求 YYYY-MM-DD") from None
        period = next(
            (i for i, (start, end) in enumerate(periods) if start <= when <= end), None
        )
        if period is None:
            continue
        gross = money(
            row.get(plan["amount_column"], ""), row_number, plan["amount_column"]
        )
        refund = (
            money(row.get(plan["refund_column"], ""), row_number, plan["refund_column"])
            if plan.get("refund_column")
            else Decimal(0)
        )
        if refund < 0:
            raise ValueError(f"第 {row_number} 行退款必须为非负金额")
        deduction = sum(
            (
                money(row.get(c, ""), row_number, c)
                for c in plan.get("subtract_columns", [])
            ),
            Decimal(0),
        )
        key = tuple(
            (str(row.get(c, "")).strip() or "（缺失）") for c in dimensions
        ) or ("合计",)
        if key not in groups and len(groups) >= 1000:
            raise ValueError("分组超过1000个，请收窄分析范围")
        group = groups.setdefault(key, [empty_bucket(), empty_bucket()])[period]
        order = (
            str(row.get(plan["order_column"], "")).strip()
            if plan.get("order_column")
            else ""
        )
        if plan.get("order_column"):
            if not order:
                raise ValueError(f"第 {row_number} 行订单标识缺失")
            location = (period, key, when)
            if order in order_locations and order_locations[order] != location:
                raise ValueError(
                    "同一订单存在跨期间、日期或分组，需先明确订单粒度和归属"
                )
            order_locations[order] = location
        targets = [totals[period], group]
        if frequency != "none":
            time_key = (period, bucket_start(when, frequency).isoformat())
            if time_key not in timeline and len(timeline) >= 1000:
                raise ValueError("趋势点超过1000个，请降低时间粒度")
            targets.append(timeline.setdefault(time_key, empty_bucket()))
        for target in targets:
            target["sales"] += gross
            target["refunds"] += refund
            target["deductions"] += deduction
            target["rows"] += 1
            if order:
                target["orders"].add(order)
    if any(not total["rows"] for total in totals):
        raise ValueError("至少一个比较期间没有有效记录")
    stats = [summarize(total) for total in totals]
    values = [
        Decimal(str(item[kind])) if item[kind] is not None else None for item in stats
    ]
    delta = values[1] - values[0] if None not in values else None
    additive = kind not in {"average_order", "refund_rate"}
    output_groups = []
    for key, buckets in sorted(groups.items()):
        details = [summarize(bucket) for bucket in buckets]
        left, right = [
            Decimal(str(item[kind])) if item[kind] is not None else None
            for item in details
        ]
        change = right - left if left is not None and right is not None else None
        output_groups.append(
            {
                "name": " / ".join(key),
                "dimensions": dict(zip(dimensions, key)),
                "baseline": str(left) if left is not None else None,
                "comparison": str(right) if right is not None else None,
                "delta": str(change) if change is not None else None,
                "contribution": str(change / delta)
                if additive and delta and change is not None
                else None,
            }
        )
    result = {
        "baseline_total": str(values[0]) if values[0] is not None else None,
        "comparison_total": str(values[1]) if values[1] is not None else None,
        "delta": str(delta) if delta is not None else None,
        "growth_rate": str(delta / values[0])
        if values[0] and delta is not None
        else None,
        "baseline_count": totals[0]["rows"],
        "comparison_count": totals[1]["rows"],
        "currency": plan["currency"],
        "groups": output_groups,
    }
    # 老计划保持原结果契约；新计划显式携带指标类型，历史报告不被修改。
    if "metric_kind" in plan:
        result.update(
            metric_kind=kind,
            unit="笔"
            if kind == "orders"
            else "比例"
            if kind == "refund_rate"
            else plan["currency"],
            statistics={"baseline": stats[0], "comparison": stats[1]},
            trend=[
                {
                    "period": "baseline" if period == 0 else "comparison",
                    "start": start,
                    "value": str(summarize(bucket)[kind])
                    if summarize(bucket)[kind] is not None
                    else None,
                }
                for (period, start), bucket in sorted(timeline.items())
            ],
        )
    return result


if __name__ == "__main__":
    try:
        data = json.load(sys.stdin)
        print(
            json.dumps(
                {"result": calculate(data["rows"], data["plan"])}, ensure_ascii=False
            )
        )
    except (ValueError, KeyError, TypeError, ArithmeticError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False))
        sys.exit(2)
