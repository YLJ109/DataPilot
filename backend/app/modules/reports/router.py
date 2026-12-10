from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.exception_handlers import ApiError
from app.modules.identity.dependencies import CurrentUserDep
from app.modules.reports.models import Report
from app.modules.reports.rendering import render_export
from app.modules.reports.service import effective_status, require_valid_sources

router = APIRouter(prefix="/api/v1/reports", tags=["reports"])
SessionDep = Annotated[AsyncSession, Depends(get_session)]


def output(report):
    return {
        "id": str(report.id),
        "task_id": str(report.task_id),
        "title": report.title,
        "status": report.status,
        "plan_revision": report.plan_revision,
        "created_at": report.created_at,
    }


async def owned_report(session, owner_id, identifier):
    report = await session.scalar(
        select(Report).where(Report.id == identifier, Report.owner_id == owner_id)
    )
    if report is None:
        raise ApiError(404, "report_not_found", "报告不存在")
    return report


@router.get("")
async def listing(
    user: CurrentUserDep,
    session: SessionDep,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 20,
    q: str = "",
):
    conditions = [Report.owner_id == user.id]
    if q:
        conditions.append(Report.title.icontains(q, autoescape=True))
    total = await session.scalar(
        select(func.count()).select_from(Report).where(*conditions)
    )
    rows = await session.scalars(
        select(Report)
        .where(*conditions)
        .order_by(Report.created_at.desc(), Report.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return {
        "items": [
            {**output(row), "status": await effective_status(session, row)}
            for row in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/{identifier}")
async def detail(identifier: UUID, user: CurrentUserDep, session: SessionDep):
    report = await owned_report(session, user.id, identifier)
    return {
        **output(report),
        "content": report.content,
        "status": await effective_status(session, report),
    }


@router.get("/{identifier}/export")
async def export(
    identifier: UUID, user: CurrentUserDep, session: SessionDep, format: str = "html"
):
    report = await owned_report(session, user.id, identifier)
    await require_valid_sources(session, report)
    try:
        body, media = render_export(report.title, report.content, format)
    except ValueError:
        raise ApiError(422, "invalid_format", "仅支持 HTML、CSV、JSON") from None
    return Response(
        body,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="report-{identifier}.{format}"',
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'",
        },
    )
