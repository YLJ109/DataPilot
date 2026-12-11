from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.modules.identity.dependencies import CurrentUserDep, require_trusted_origin
from app.modules.sources import query as query_service
from app.modules.sources import service
from app.modules.sources.schemas import (
    QueryImport,
    QueryPreview,
    SourceCreate,
    SourceImport,
    SourceOutput,
    SourceUpdate,
)

router = APIRouter(prefix="/api/v1/sources", tags=["数据源"])
SessionDep = Annotated[AsyncSession, Depends(get_session)]


@router.get("", response_model=list[SourceOutput])
async def listing(user: CurrentUserDep, session: SessionDep, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await service.list_sources(session, user.id)


@router.post(
    "",
    status_code=201,
    response_model=SourceOutput,
    dependencies=[Depends(require_trusted_origin)],
)
async def create(
    data: SourceCreate, request: Request, user: CurrentUserDep, session: SessionDep
):
    return await service.save_source(session, user.id, data, request.app.state.settings)


@router.patch(
    "/{source_id}",
    response_model=SourceOutput,
    dependencies=[Depends(require_trusted_origin)],
)
async def update(
    source_id: UUID,
    data: SourceUpdate,
    request: Request,
    user: CurrentUserDep,
    session: SessionDep,
):
    return await service.save_source(
        session, user.id, data, request.app.state.settings, source_id
    )


@router.delete(
    "/{source_id}", status_code=204, dependencies=[Depends(require_trusted_origin)]
)
async def remove(source_id: UUID, user: CurrentUserDep, session: SessionDep):
    await service.delete_source(session, user.id, source_id)


async def load(session, owner_id, source_id):
    async with session.begin():
        return await service.owned(session, owner_id, source_id)


@router.post("/{source_id}/test", dependencies=[Depends(require_trusted_origin)])
async def test(
    source_id: UUID, request: Request, user: CurrentUserDep, session: SessionDep
):
    return await service.test_connection(
        await load(session, user.id, source_id), request.app.state.settings
    )


@router.get("/{source_id}/tables")
async def tables(
    source_id: UUID,
    request: Request,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
):
    response.headers["Cache-Control"] = "no-store"
    return await service.tables(
        await load(session, user.id, source_id), request.app.state.settings
    )


@router.get("/{source_id}/preview")
async def preview(
    source_id: UUID,
    request: Request,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
    schema_name: Annotated[str, Query(min_length=1, max_length=128)],
    table_name: Annotated[str, Query(min_length=1, max_length=128)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    response.headers["Cache-Control"] = "no-store"
    return await service.preview(
        await load(session, user.id, source_id),
        request.app.state.settings,
        schema_name,
        table_name,
        limit,
    )


@router.post(
    "/{source_id}/import",
    status_code=201,
    dependencies=[Depends(require_trusted_origin)],
)
async def importing(
    source_id: UUID,
    data: SourceImport,
    request: Request,
    user: CurrentUserDep,
    session: SessionDep,
):
    return await service.import_table(
        session,
        user.id,
        await load(session, user.id, source_id),
        data,
        request.app.state.settings,
    )


@router.post(
    "/{source_id}/query-preview", dependencies=[Depends(require_trusted_origin)]
)
async def preview_query(
    source_id: UUID,
    data: QueryPreview,
    request: Request,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
):
    response.headers["Cache-Control"] = "no-store"
    return await query_service.preview_owned_query(
        session,
        user.id,
        source_id,
        data.sql,
        request.app.state.settings,
        limit=data.limit,
    )


@router.post(
    "/{source_id}/query-import",
    status_code=201,
    dependencies=[Depends(require_trusted_origin)],
)
async def import_query(
    source_id: UUID,
    data: QueryImport,
    request: Request,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
):
    response.headers["Cache-Control"] = "no-store"
    return await query_service.import_owned_query(
        session,
        user.id,
        source_id,
        data,
        request.app.state.settings,
    )
