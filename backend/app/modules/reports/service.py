from uuid import UUID

from sqlalchemy import select

from app.core.exception_handlers import ApiError
from app.modules.knowledge.services.analysis import check_analysis_sources
from app.modules.reports.models import Report


async def require_valid_sources(session, report):
    await check_analysis_sources(
        session,
        report.owner_id,
        UUID(report.content["dataset_id"]),
        report.content["knowledge_version_ids"],
    )


async def effective_status(session, report):
    try:
        await require_valid_sources(session, report)
    except ApiError:
        return "invalidated"
    return report.status


async def publish_report(session, *, owner_id, task_id, revision, content):
    """调用方已锁定任务并检查确认与取消状态；此处拥有报告写入。"""
    if (
        not content["validation"]["passed"]
        or content["verification"]["status"] != "passed"
    ):
        raise ApiError(409, "report_not_verified", "未通过复核的结果不能发布")
    existing = await session.scalar(
        select(Report).where(
            Report.task_id == task_id, Report.plan_revision == revision
        )
    )
    if existing:
        return existing
    content = dict(content)
    content.pop("source_query", None)
    if content.get("dataset_version_id"):
        from app.modules.sources.query import snapshot_for_version

        snapshot = await snapshot_for_version(
            session, owner_id, UUID(content["dataset_version_id"])
        )
        if snapshot is not None:
            content["source_query"] = snapshot
    report = Report(
        owner_id=owner_id,
        task_id=task_id,
        plan_revision=revision,
        title=content["analysis"]["title"],
        content=content,
    )
    session.add(report)
    await session.flush()
    return report


async def report_content(session, owner_id, report_id):
    report = await session.scalar(
        select(Report).where(Report.id == report_id, Report.owner_id == owner_id)
    )
    return report.content if report else None


async def dashboard_report_snapshot(session, owner_id, report_id):
    """看板只读取当前仍有效的自有报告，不跨模块直接读取报告表。"""
    report = await session.scalar(
        select(Report).where(Report.id == report_id, Report.owner_id == owner_id)
    )
    if report is None or await effective_status(session, report) != "published":
        return None
    return {
        "id": str(report.id), "task_id": str(report.task_id), "title": report.title,
        "status": "published", "plan_revision": report.plan_revision,
        "created_at": report.created_at, "content": report.content,
    }


async def sanitized_shared_snapshot(session, owner_id, report_id):
    """团队共享仅返回经白名单选择的汇总，不授予原报告/数据权限。"""
    report = await session.scalar(
        select(Report).where(Report.id == report_id, Report.owner_id == owner_id)
    )
    if report is None or await effective_status(session, report) != "published":
        return None
    content = report.content
    if (
        content.get("validation", {}).get("passed") is not True
        or content.get("verification", {}).get("status") != "passed"
    ):
        return None
    from app.modules.tasks.service import task_result_states

    state = (await task_result_states(session, owner_id, [report.task_id])).get(
        report.task_id
    )
    if (
        not state
        or state["status"] != "succeeded"
        or state["review_mode"] != "dual"
        or state["approved_revision"] != report.plan_revision
        or state["plan_revision"] != report.plan_revision
        or state["report_id"] != str(report.id)
    ):
        return None
    kind = content.get("analysis_kind", "sales")
    plan, calculation = content.get("plan", {}), content.get("calculation", {})

    def pick(value, names):
        return {key: value[key] for key in names if key in value}

    summary = pick(
        plan,
        (
            "metric",
            "metric_kind",
            "unit",
            "currency",
            "baseline",
            "comparison",
            "operation",
        ),
    )
    for key in ("baseline", "comparison"):
        if key in summary:
            summary[key] = pick(summary[key], ("start", "end"))
    if kind == "analytics":
        operation = plan.get("operation")
        parameter_fields = {
            "group_sum": ("group_column", "value_column", "order"),
            "describe": ("columns",),
            "correlation": ("x_column", "y_column"),
            "anomalies": ("column",),
            "forecast": ("date_column", "value_column", "frequency", "horizon"),
        }
        summary["parameters"] = pick(
            plan.get("parameters", {}), parameter_fields.get(operation, ())
        )
        common = ("sample_count", "source_row_count", "status", "reason", "limitations")
        safe = pick(calculation, common)
        if operation == "group_sum":
            safe.update(pick(calculation, ("group_column", "value_column", "order", "total", "excluded_count")))
            safe["groups"] = [pick(item, ("name", "sum", "count")) for item in calculation["groups"]]
        elif operation == "describe":
            safe["columns"] = {
                name: pick(
                    stats,
                    (
                        "row_count",
                        "numeric_count",
                        "excluded",
                        "min",
                        "max",
                        "mean",
                        "median",
                        "std",
                        "q1",
                        "q2",
                        "q3",
                    ),
                )
                for name, stats in calculation.get("columns", {}).items()
            }
        elif operation == "correlation":
            safe.update(pick(calculation, ("pearson_r", "excluded")))
        elif operation == "anomalies":
            safe.update(pick(calculation, ("thresholds", "total", "excluded")))
        elif operation == "forecast":
            safe.update(pick(calculation, ("period_count", "observed_truncated")))
            for key in ("observed", "forecast"):
                safe[key] = [
                    pick(item, ("period", "value")) for item in calculation.get(key, [])
                ]
            validation = calculation.get("validation", {})
            safe["validation"] = pick(
                validation, ("train_count", "holdout_count", "split")
            )
            for key in ("ols", "naive_last_value"):
                safe["validation"][key] = pick(validation.get(key, {}), ("mae", "rmse"))
            safe["model"] = pick(
                calculation.get("model", {}), ("method", "intercept", "slope")
            )
        else:
            return None
        if "excluded" in safe:
            safe["excluded"] = pick(
                safe["excluded"], ("missing", "non_numeric", "non_finite")
            )
        for stats in safe.get("columns", {}).values():
            if "excluded" in stats:
                stats["excluded"] = pick(
                    stats["excluded"], ("missing", "non_numeric", "non_finite")
                )
        if safe.get("thresholds") is not None:
            safe["thresholds"] = pick(
                safe["thresholds"], ("q1", "q3", "iqr", "lower", "upper", "multiplier")
            )
    elif kind == "sales":
        safe = pick(
            calculation,
            (
                "currency",
                "metric_kind",
                "unit",
                "baseline_total",
                "comparison_total",
                "delta",
                "growth_rate",
            ),
        )
        safe["groups"] = [
            pick(item, ("name", "baseline", "comparison", "delta", "contribution"))
            for item in calculation.get("groups", [])
        ]
    else:
        return None
    return {
        "title": report.title,
        "created_at": report.created_at,
        "analysis_kind": kind,
        "claims": [
            pick(claim, ("text", "kind"))
            for claim in content.get("analysis", {}).get("claims", [])
        ],
        "calculation": safe,
        "summary": summary,
    }
