from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.modules.evaluations import service
from app.modules.evaluations.schemas import SuiteCreate
from app.modules.identity.dependencies import CurrentUserDep, require_trusted_origin

router = APIRouter(prefix="/api/v1/evaluations", tags=["evaluations"])
SessionDep = Annotated[AsyncSession, Depends(get_session)]


@router.post("", dependencies=[Depends(require_trusted_origin)], status_code=201)
async def create(data: SuiteCreate, user: CurrentUserDep, session: SessionDep):
    return await service.create_suite(data, user.id, session)


@router.get("")
async def listing(
    user: CurrentUserDep, session: SessionDep, page: Annotated[int, Query(ge=1)] = 1
):
    return await service.list_suites(user.id, session, page)


@router.get("/{suite_id}/runs")
async def runs(suite_id: UUID, user: CurrentUserDep, session: SessionDep):
    return await service.list_runs(suite_id, user.id, session)


@router.get("/{suite_id}")
async def suite(suite_id: UUID, user: CurrentUserDep, session: SessionDep):
    return await service.read_suite(suite_id, user.id, session)


@router.post("/{suite_id}/runs", dependencies=[Depends(require_trusted_origin)])
async def start(
    suite_id: UUID,
    request: Request,
    user: CurrentUserDep,
    session: SessionDep,
    idempotency_key: Annotated[
        str, Header(alias="Idempotency-Key", min_length=8, max_length=64)
    ],
):
    return await service.start_run(
        suite_id,
        user.id,
        session,
        idempotency_key,
        request.app.state.settings.user_max_open_tasks,
    )


@router.get("/runs/{run_id}")
async def results(run_id: UUID, user: CurrentUserDep, session: SessionDep):
    return await service.read_run(run_id, user.id, session)
