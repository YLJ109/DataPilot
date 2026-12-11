from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.modules.identity.dependencies import CurrentUserDep, require_trusted_origin
from app.modules.workflows import service
from app.modules.workflows.schemas import (
    ExecutionAuthorization,
    WorkflowCreate,
    WorkflowOutput,
    WorkflowRunOutput,
    WorkflowUpdate,
)

router = APIRouter(prefix="/api/v1/workflows", tags=["分析工作流"])
SessionDep = Annotated[AsyncSession, Depends(get_session)]


@router.get("", response_model=list[WorkflowOutput])
async def listing(user: CurrentUserDep, session: SessionDep, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await service.listing(session, user.id)


@router.post(
    "",
    status_code=201,
    response_model=WorkflowOutput,
    dependencies=[Depends(require_trusted_origin)],
)
async def create(data: WorkflowCreate, user: CurrentUserDep, session: SessionDep):
    return await service.create(session, user.id, data)


@router.get("/{workflow_id}", response_model=WorkflowOutput)
async def read(
    workflow_id: UUID, user: CurrentUserDep, session: SessionDep, response: Response
):
    response.headers["Cache-Control"] = "no-store"
    return await service.read(session, user.id, workflow_id)


@router.patch(
    "/{workflow_id}",
    response_model=WorkflowOutput,
    dependencies=[Depends(require_trusted_origin)],
)
async def update(
    workflow_id: UUID, data: WorkflowUpdate, user: CurrentUserDep, session: SessionDep
):
    return await service.update(session, user.id, workflow_id, data)


@router.delete(
    "/{workflow_id}", status_code=204, dependencies=[Depends(require_trusted_origin)]
)
async def archive(workflow_id: UUID, user: CurrentUserDep, session: SessionDep):
    await service.change_state(session, user.id, workflow_id, "archive")


@router.post(
    "/{workflow_id}/pause",
    response_model=WorkflowOutput,
    dependencies=[Depends(require_trusted_origin)],
)
async def pause(workflow_id: UUID, user: CurrentUserDep, session: SessionDep):
    return await service.change_state(session, user.id, workflow_id, "pause")


@router.post(
    "/{workflow_id}/resume",
    response_model=WorkflowOutput,
    dependencies=[Depends(require_trusted_origin)],
)
async def resume(
    workflow_id: UUID,
    data: ExecutionAuthorization,
    user: CurrentUserDep,
    session: SessionDep,
):
    return await service.change_state(session, user.id, workflow_id, "resume")


@router.post(
    "/{workflow_id}/run-now",
    status_code=202,
    response_model=WorkflowRunOutput,
    dependencies=[Depends(require_trusted_origin)],
)
async def run_now(
    workflow_id: UUID,
    data: ExecutionAuthorization,
    user: CurrentUserDep,
    session: SessionDep,
    idempotency_key: Annotated[
        str, Header(alias="Idempotency-Key", min_length=8, max_length=64)
    ],
):
    return await service.run_now(session, user.id, workflow_id, idempotency_key)


@router.get("/{workflow_id}/runs", response_model=list[WorkflowRunOutput])
async def history(
    workflow_id: UUID,
    user: CurrentUserDep,
    session: SessionDep,
    response: Response,
    page: Annotated[int, Query(ge=1, le=100000)] = 1,
):
    response.headers["Cache-Control"] = "no-store"
    return await service.history(session, user.id, workflow_id, page)
