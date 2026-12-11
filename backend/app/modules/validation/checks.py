from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation


def independent_check(rows: list[dict], plan: dict, result: dict) -> dict:
    """按整数分独立汇总；不导入或复用候选计算器。无效输出直接判失败。"""
    valid_shape = isinstance(result, dict)
    if valid_shape:
        valid_shape = all(
            isinstance(result.get(key, []), list)
            and all(isinstance(item, dict) for item in result.get(key, []))
            for key in ("groups", "trend")
        )
    if valid_shape:
        valid_shape = all(
            isinstance(item.get("dimensions", {}), dict)
            and all(isinstance(value, str) for value in item.get("dimensions", {}).values())
            for item in result.get("groups", [])
        ) and isinstance(result.get("statistics", {}), dict)
    if valid_shape:
        valid_shape = all(
            isinstance(value, dict) for value in result.get("statistics", {}).values()
        ) and all(
            isinstance(point.get("period"), str) and isinstance(point.get("start"), str)
            for point in result.get("trend", [])
        )
    if not valid_shape:
        return {"passed": False, "checks": {"result_shape": False}}
    kind = plan.get("metric_kind", "net_sales")
    columns = plan.get("dimension_columns") or (
        [plan["dimension_column"]] if plan.get("dimension_column") else []
    )
    frequency = plan.get("trend", "none")
    ledger, groups, timeline, locations = {}, {}, {}, {}
    periods = {
        name: (
            date.fromisoformat(plan[name]["start"]),
            date.fromisoformat(plan[name]["end"]),
        )
        for name in ("baseline", "comparison")
    }

    def cents(value):
        text = str(value).strip()
        number = Decimal(text)
        if (
            len(text) > 32
            or not number.is_finite()
            or abs(number) > Decimal("1e15")
            or number.as_tuple().exponent < -2
        ):
            raise ValueError("金额无法按整数分核算")
        return int(number * 100)

    def record(table, key, gross, refund, deduction, order):
        item = table.setdefault(
            key,
            {"sales": 0, "refunds": 0, "deductions": 0, "row_count": 0, "ids": set()},
        )
        for field, value in (
            ("sales", gross),
            ("refunds", refund),
            ("deductions", deduction),
        ):
            item[field] += value
        item["row_count"] += 1
        if order:
            item["ids"].add(order)

    for name, (start, end) in periods.items():
        for row in rows:
            if any(
                row.get(key) not in values
                for key, values in plan.get("filters", {}).items()
            ):
                continue
            when = date.fromisoformat(row[plan["date_column"]].strip())
            if not start <= when <= end:
                continue
            gross = cents(row[plan["amount_column"]])
            refund = (
                cents(row[plan["refund_column"]]) if plan.get("refund_column") else 0
            )
            if refund < 0:
                raise ValueError("退款必须为非负金额")
            deduction = sum(
                cents(row[column]) for column in plan.get("subtract_columns", [])
            )
            group = tuple(
                str(row.get(column, "")).strip() or "（缺失）" for column in columns
            ) or ("合计",)
            order = (
                str(row.get(plan["order_column"], "")).strip()
                if plan.get("order_column")
                else ""
            )
            if plan.get("order_column"):
                if not order:
                    raise ValueError("订单标识缺失")
                location = (name, group, when)
                if order in locations and locations[order] != location:
                    raise ValueError("订单归属不一致")
                locations[order] = location
            record(ledger, name, gross, refund, deduction, order)
            record(groups, (name, group), gross, refund, deduction, order)
            if frequency != "none":
                point = (
                    when.replace(day=1)
                    if frequency == "month"
                    else when - timedelta(days=when.weekday())
                    if frequency == "week"
                    else when
                )
                record(
                    timeline, (name, point.isoformat()), gross, refund, deduction, order
                )
    if len(ledger) != 2:
        raise ValueError("比较期间缺少数据")

    def statistics(item):
        item = item or {
            "sales": 0,
            "refunds": 0,
            "deductions": 0,
            "row_count": 0,
            "ids": set(),
        }
        net = item["sales"] - item["refunds"] - item["deductions"]
        orders = len(item["ids"])
        return {
            **{
                field: Decimal(item[field]) / 100
                for field in ("sales", "refunds", "deductions")
            },
            "net_sales": Decimal(net) / 100,
            "orders": orders,
            "row_count": item["row_count"],
            "average_order": (Decimal(net) / 100 / orders).quantize(
                Decimal(".01"), rounding=ROUND_HALF_UP
            )
            if orders
            else None,
            "refund_rate": Decimal(item["refunds"]) / item["sales"]
            if item["sales"]
            else None,
        }

    def same(actual, expected):
        if expected is None:
            return actual is None
        if isinstance(actual, bool) or actual is None:
            return False
        try:
            number = Decimal(str(actual))
            return number.is_finite() and abs(number - Decimal(expected)) < Decimal(
                "1e-20"
            )
        except ValueError, TypeError, InvalidOperation:
            return False

    stats = {key: statistics(value) for key, value in ledger.items()}
    base, comparison = stats["baseline"][kind], stats["comparison"][kind]
    delta = comparison - base if base is not None and comparison is not None else None
    checks = {
        "baseline_total": same(result.get("baseline_total"), base),
        "comparison_total": same(result.get("comparison_total"), comparison),
        "delta": same(result.get("delta"), delta),
        "growth_rate": same(
            result.get("growth_rate"),
            delta / base if base and delta is not None else None,
        ),
        "counts": all(
            same(result.get(key + "_count"), stats[key]["row_count"]) for key in periods
        ),
        "currency": result.get("currency") == plan["currency"],
    }
    keys = {key for _, key in groups}
    actual_groups = result.get("groups", [])
    seen = set()
    checks["groups"] = isinstance(actual_groups, list) and len(actual_groups) == len(
        keys
    )
    for item in actual_groups:
        if "metric_kind" in plan:
            group = tuple(item.get("dimensions", {}).get(c) for c in columns) or (
                "合计",
            )
        else:
            group = next(
                (key for key in keys if " / ".join(key) == item.get("name")), None
            )
        if group not in keys or group in seen:
            checks["groups"] = False
            continue
        seen.add(group)
        left = statistics(groups.get(("baseline", group)))[kind]
        right = statistics(groups.get(("comparison", group)))[kind]
        change = right - left if left is not None and right is not None else None
        contribution = (
            change / delta
            if kind not in {"average_order", "refund_rate"}
            and delta
            and change is not None
            else None
        )
        checks["groups"] &= (
            item.get("name") == " / ".join(group)
            and same(item.get("baseline"), left)
            and same(item.get("comparison"), right)
            and same(item.get("delta"), change)
            and same(item.get("contribution"), contribution)
        )
    if "metric_kind" in plan:
        checks["metric"] = result.get("metric_kind") == kind and result.get("unit") == (
            "笔"
            if kind == "orders"
            else "比例"
            if kind == "refund_rate"
            else plan["currency"]
        )
        checks["statistics"] = all(
            same(result.get("statistics", {}).get(period, {}).get(field), value)
            for period, fields in stats.items()
            for field, value in fields.items()
        )
        actual_points = result.get("trend", [])
        checks["trend"] = len(actual_points) == len(timeline)
        seen_points = set()
        for point in actual_points:
            key = (point.get("period"), point.get("start"))
            if key in seen_points or key not in timeline:
                checks["trend"] = False
                continue
            seen_points.add(key)
            checks["trend"] &= same(point.get("value"), statistics(timeline[key])[kind])
    def audit_group(key):
        left = statistics(groups.get(("baseline", key)))[kind]
        right = statistics(groups.get(("comparison", key)))[kind]
        change = right - left if left is not None and right is not None else None
        contribution = (
            change / delta
            if kind not in {"average_order", "refund_rate"} and delta and change is not None
            else None
        )
        return {
            "name": " / ".join(key),
            "baseline": str(left) if left is not None else None,
            "comparison": str(right) if right is not None else None,
            "delta": str(change) if change is not None else None,
            "contribution": str(contribution) if contribution is not None else None,
        }

    return {
        "passed": all(checks.values()),
        "checks": checks,
        "method": "independent-integer-cents-v2",
        "recomputed": {
            "currency": plan["currency"],
            "metric_kind": kind,
            "unit": "笔" if kind == "orders" else "比例" if kind == "refund_rate" else plan["currency"],
            "baseline_total": str(base) if base is not None else None,
            "comparison_total": str(comparison) if comparison is not None else None,
            "delta": str(delta) if delta is not None else None,
            "baseline_count": stats["baseline"]["row_count"],
            "comparison_count": stats["comparison"]["row_count"],
            "groups": [audit_group(key) for key in sorted(keys)],
            "trend": [
                {"period": period, "start": start,
                 "value": str(value) if (value := statistics(bucket)[kind]) is not None else None}
                for (period, start), bucket in sorted(timeline.items())
            ],
            "statistics": {
                period: {field: str(value) if isinstance(value, Decimal) else value
                         for field, value in fields.items()}
                for period, fields in stats.items()
            },
        },
    }


def result_value(result, reference):
    parts = ([part.replace("~1", "/").replace("~0", "~") for part in reference[1:].split("/")]
             if reference.startswith("/") else reference.split("."))
    current = result
    for key in parts:
        if isinstance(current, list):
            if not key.isascii() or not key.isdecimal() or (len(key) > 1 and key[0] == "0"):
                raise ValueError("结果数组路径必须使用非负且无前导零的索引")
            current = current[int(key)]
        else:
            current = current[key]
    return current


def check_claims(candidate: dict, result: dict, evidence: list[dict]) -> list[str]:
    import re

    allowed_evidence = {str(item["id"]) for item in evidence}
    issues = []
    for index, claim in enumerate(candidate["claims"]):
        placeholders = re.findall(r"\{\{([^{}]+)\}\}", claim["text"])
        remaining = re.sub(r"\{\{[^{}]+\}\}", "", claim["text"])
        if claim["kind"] == "observation" and re.search(r"\d", remaining):
            issues.append(f"结论 {index + 1} 的数字必须使用结果字段占位符")
        if not set(placeholders) <= set(claim["result_refs"]):
            issues.append(f"结论 {index + 1} 的数字占位符缺少引用")
        if claim["kind"] == "observation" and not claim["result_refs"]:
            issues.append(f"结论 {index + 1} 缺少计算引用")
        for reference in claim["result_refs"]:
            try:
                result_value(result, reference)
            except KeyError, IndexError, ValueError, TypeError:
                issues.append(f"结论 {index + 1} 引用无效：{reference}")
        if not set(claim["evidence_ids"]) <= allowed_evidence:
            issues.append(f"结论 {index + 1} 包含未知知识引用")
    return issues


def render_claims(candidate, result):
    import copy
    import re

    rendered = copy.deepcopy(candidate)

    def replace(match):
        value = result_value(result, match.group(1))
        return "不适用" if value is None else str(value)

    for claim in rendered["claims"]:
        claim["text"] = re.sub(r"\{\{([^{}]+)\}\}", replace, claim["text"])
    return rendered

def has_verified_execution(candidate: dict, *, tool_name: str = "execute_analysis") -> bool:
    """当前候选必须包含独立核算通过的执行记录。"""
    return any(
        item.get("tool") == tool_name
        and isinstance(item.get("result"), dict)
        and item["result"].get("verified") is True
        for item in candidate.get("tool_calls", [])
    )
