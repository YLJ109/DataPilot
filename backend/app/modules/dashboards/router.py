from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.exception_handlers import ApiError
from app.modules.dashboards.models import Dashboard
from app.modules.dashboards.schemas import DashboardCreate, DashboardUpdate
from app.modules.identity.dependencies import CurrentUserDep, require_trusted_origin
from app.modules.reports.service import dashboard_report_snapshot
from app.modules.workflows.service import (
    dashboard_latest_report,
    require_report_binding,
)

router = APIRouter(prefix="/api/v1/dashboards", tags=["dashboards"])
SessionDep = Annotated[AsyncSession, Depends(get_session)]


def output(dashboard):
    return {
        key: getattr(dashboard, key)
        for key in ("id", "name", "revision", "widgets", "created_at", "updated_at")
    }


async def owned(session, owner_id, identifier, *, lock=False):
    statement = select(Dashboard).where(
        Dashboard.id == identifier, Dashboard.owner_id == owner_id
    )
    dashboard = await session.scalar(statement.with_for_update() if lock else statement)
    if dashboard is None:
        raise ApiError(404, "dashboard_not_found", "看板不存在")
    return dashboard


async def validate_widgets(session, owner_id, widgets):
    for widget in widgets:
        if widget.report_policy == "workflow_latest":
            await require_report_binding(
                session, owner_id, widget.workflow_id, widget.report_id
            )
            continue
        report = await dashboard_report_snapshot(session, owner_id, widget.report_id)
        if report is None:
            raise ApiError(404, "report_not_found", "看板引用的报告不存在或不可用")
        if widget.kind == "trend":
            calculation = report["content"]["calculation"]
            if not calculation.get("trend") and not calculation.get("observed"):
                raise ApiError(
                    422,
                    "dashboard_trend_unavailable",
                    "此报告没有真实趋势结果，请选择其他组件类型",
                )


@router.get("")
async def listing(
    user: CurrentUserDep,
    session: SessionDep,
    response: Response,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 20,
    q: Annotated[str, Query(max_length=120)] = "",
):
    conditions = [Dashboard.owner_id == user.id]
    if q:
        conditions.append(Dashboard.name.icontains(q, autoescape=True))
    total = await session.scalar(
        select(func.count()).select_from(Dashboard).where(*conditions)
    )
    rows = await session.scalars(
        select(Dashboard)
        .where(*conditions)
        .order_by(Dashboard.updated_at.desc(), Dashboard.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    response.headers["Cache-Control"] = "no-store"
    return {
        "items": [output(item) for item in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.post("", status_code=201, dependencies=[Depends(require_trusted_origin)])
async def create(
    data: DashboardCreate, user: CurrentUserDep, session: SessionDep, response: Response
):
    async with session.begin():
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"dashboards:{user.id}"},
        )
        count = await session.scalar(
            select(func.count())
            .select_from(Dashboard)
            .where(Dashboard.owner_id == user.id)
        )
        if count >= 100:
            raise ApiError(409, "dashboard_limit", "看板数量已达到上限")
        await validate_widgets(session, user.id, data.widgets)
        dashboard = Dashboard(
            owner_id=user.id,
            name=data.name,
            widgets=[item.model_dump(mode="json") for item in data.widgets],
        )
        session.add(dashboard)
        await session.flush()
        result = output(dashboard)
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get("/{identifier}")
async def detail(
    identifier: UUID, user: CurrentUserDep, session: SessionDep, response: Response
):
    dashboard = await owned(session, user.id, identifier)
    result = output(dashboard)
    result["resolved_widgets"] = []
    for widget in dashboard.widgets:
        if widget.get("report_policy", "pinned") == "workflow_latest":
            resolved = await dashboard_latest_report(
                session, user.id, UUID(widget["workflow_id"]), UUID(widget["report_id"])
            )
        else:
            report = await dashboard_report_snapshot(
                session, user.id, UUID(widget["report_id"])
            )
            resolved = {
                "report": report,
                "resolved_report_id": report["id"] if report else None,
                "workflow_name": None,
                "workflow_run_id": None,
                "workflow_revision": None,
                "latest_run_status": None,
                "reason": None if report else "report_unavailable",
            }
        report = resolved["report"]
        if report and widget["kind"] == "trend":
            calculation = report["content"].get("calculation", {})
            if not calculation.get("trend") and not calculation.get("observed"):
                resolved.update(report=None, reason="dashboard_trend_unavailable")
                report = None
        result["resolved_widgets"].append(
            {**widget, **resolved, "status": "ready" if report else "unavailable"}
        )
    response.headers["Cache-Control"] = "no-store"
    return result


@router.put("/{identifier}", dependencies=[Depends(require_trusted_origin)])
async def update(
    identifier: UUID,
    data: DashboardUpdate,
    user: CurrentUserDep,
    session: SessionDep,
    response: Response,
):
    async with session.begin():
        dashboard = await owned(session, user.id, identifier, lock=True)
        if dashboard.revision != data.revision:
            raise ApiError(409, "revision_conflict", "看板已修改，请刷新后重试")
        await validate_widgets(session, user.id, data.widgets)
        dashboard.name = data.name
        dashboard.widgets = [item.model_dump(mode="json") for item in data.widgets]
        dashboard.revision += 1
        dashboard.updated_at = func.now()
        await session.flush()
        await session.refresh(dashboard)
        result = output(dashboard)
    response.headers["Cache-Control"] = "no-store"
    return result


@router.delete(
    "/{identifier}", status_code=204, dependencies=[Depends(require_trusted_origin)]
)
async def remove(identifier: UUID, user: CurrentUserDep, session: SessionDep):
    async with session.begin():
        dashboard = await owned(session, user.id, identifier, lock=True)
        await session.delete(dashboard)
