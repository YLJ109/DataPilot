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
