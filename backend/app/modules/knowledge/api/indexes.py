from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    Request,
    Response,
)
from openai import APIError as ModelAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.exception_handlers import ApiError
from app.modules.identity.dependencies import CurrentUserDep, require_trusted_origin
from app.modules.knowledge.schemas import IndexBuildOutput, IndexStatusOutput
from app.modules.knowledge.services.indexing import build_index, read_index_status
from app.modules.rag.errors import KnowledgeIndexRejected

router = APIRouter()
SessionDep = Annotated[AsyncSession, Depends(get_session)]


@router.post(
    "/versions/{version_id}/index",
    response_model=IndexBuildOutput,
    dependencies=[Depends(require_trusted_origin)],
)
async def create_index(
    version_id: UUID,
    request: Request,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
) -> IndexBuildOutput:
    try:
        generation_id = await build_index(
            session,
            user.id,
            version_id,
            request.app.state.settings,
        )

    except KnowledgeIndexRejected as error:
        raise ApiError(
            409,
            "knowledge_index_rejected",
            str(error),
        ) from None

    except TimeoutError:
        raise ApiError(
            504,
            "knowledge_index_timeout",
            "向量构建超时，请检查构建状态后再操作",
        ) from None

    except ModelAPIError:
        # 不把供应商原始响应发给前端
        raise ApiError(
            502,
            "embedding_service_failed",
            "向量服务调用失败，请检查模型配置或稍后再试",
        ) from None

    response.headers["Cache-Control"] = "no-store"

    return IndexBuildOutput(
        version_id=version_id,
        generation_id=generation_id,
    )


@router.get(
    "/versions/{version_id}/indexes/{generation_id}", response_model=IndexStatusOutput
)
async def get_index_status(
    version_id: UUID,
    generation_id: UUID,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
) -> IndexStatusOutput:
    result = await read_index_status(session, user.id, version_id, generation_id)
    if result is None:
        raise ApiError(404, "knowledge_index_not_found", "索引不存在")

    response.headers["Cache-Control"] = "no-store"
    return result
