from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.modules.analytics import schemas, service
from app.modules.identity.dependencies import CurrentUserDep, require_trusted_origin

router = APIRouter(prefix="/api/v1/analytics/{dataset_id}/versions/{version_id}", tags=["analytics"],
                   dependencies=[Depends(require_trusted_origin)])
Session = Annotated[AsyncSession, Depends(get_session)]


async def execute(operation, dataset_id, version_id, parameters, request, response, user, session):
    result = await service.analyze(session, request.app.state.settings, user.id,
                                   dataset_id, version_id, operation, parameters.model_dump())
    response.headers["Cache-Control"] = "no-store"
    return result


@router.post("/group_sum")
async def group_sum(dataset_id: UUID, version_id: UUID, parameters: schemas.GroupSumParameters,
                    request: Request, response: Response, user: CurrentUserDep, session: Session):
    return await execute("group_sum", dataset_id, version_id, parameters, request, response, user, session)


@router.post("/describe")
async def describe(dataset_id: UUID, version_id: UUID, parameters: schemas.DescribeParameters,
                   request: Request, response: Response, user: CurrentUserDep, session: Session):
    return await execute("describe", dataset_id, version_id, parameters, request, response, user, session)


@router.post("/correlation")
async def correlation(dataset_id: UUID, version_id: UUID, parameters: schemas.CorrelationParameters,
                      request: Request, response: Response, user: CurrentUserDep, session: Session):
    return await execute("correlation", dataset_id, version_id, parameters, request, response, user, session)


@router.post("/anomalies")
async def anomalies(dataset_id: UUID, version_id: UUID, parameters: schemas.AnomalyParameters,
                    request: Request, response: Response, user: CurrentUserDep, session: Session):
    return await execute("anomalies", dataset_id, version_id, parameters, request, response, user, session)


@router.post("/forecast")
async def forecast(dataset_id: UUID, version_id: UUID, parameters: schemas.ForecastParameters,
                   request: Request, response: Response, user: CurrentUserDep, session: Session):
    return await execute("forecast", dataset_id, version_id, parameters, request, response, user, session)
