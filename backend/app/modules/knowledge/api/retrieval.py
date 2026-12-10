from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    Query,
    Request,
    Response,
)
from openai import APIError as ModelAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.exception_handlers import ApiError
from app.modules.datasets.errors import DatasetNotFound
from app.modules.identity.dependencies import CurrentUserDep, require_trusted_origin
from app.modules.knowledge.repository import find_active_generation, find_owned_version
from app.modules.knowledge.schemas import (
    BusinessEvidenceResult,
    EvidenceQuery,
    KnowledgeAnswer,
    KnowledgeEvidence,
    VectorSearchHit,
    VectorSearchInput,
)
from app.modules.knowledge.services.retrieval import (
    answer_question,
    compare_versions_retrievals,
    retrieve_business_evidence,
    retrieve_version_evidence,
    search_version_vectors,
)
from app.modules.rag.embeddings import embed_texts
from app.modules.rag.errors import KnowledgeIndexRejected

router = APIRouter()
SessionDep = Annotated[AsyncSession, Depends(get_session)]


@router.post(
    "/versions/{version_id}/answer",
    response_model=KnowledgeAnswer,
    dependencies=[Depends(require_trusted_origin)],
)
async def answer(
    version_id: UUID,
    data: EvidenceQuery,
    request: Request,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
) -> KnowledgeAnswer:
    if "\x00" in data.question:
        raise ApiError(422, "invalid_question", "问题不能包含 NUL 字符")

    try:
        result = await answer_question(
            session, user.id, version_id, data, request.app.state.settings
        )
    except DatasetNotFound:
        raise ApiError(404, "dataset_not_found", "数据集不存在") from None
    except KnowledgeIndexRejected as error:
        raise ApiError(409, "knowledge_answer_rejected", str(error)) from None
    except TimeoutError:
        raise ApiError(504, "knowledge_answer_timeout", "回答生成超时") from None
    except ModelAPIError:
        raise ApiError(
            502, "chat_service_failed", "聊天服务调用失败，请检查模型配置"
        ) from None

    if result is None:
        raise ApiError(404, "knowledge_version_not_found", "文档版本不存在")

    response.headers["Cache-Control"] = "no-store"
    return result


@router.post(
    "/versions/{version_id}/vector-search",
    response_model=list[VectorSearchHit],
    dependencies=[Depends(require_trusted_origin)],
)
async def vector_search(
    version_id: UUID,
    data: VectorSearchInput,
    request: Request,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
) -> list[VectorSearchHit]:
    if "\x00" in data.question:
        raise ApiError(422, "invalid_question", "问题不能包含 NUL 字符")

    try:
        result = await search_version_vectors(
            session,
            user.id,
            version_id,
            data.question,
            data.limit,
            request.app.state.settings,
        )
    except KnowledgeIndexRejected as error:
        raise ApiError(409, "knowledge_search_rejected", str(error)) from None
    except TimeoutError:
        raise ApiError(504, "knowledge_search_timeout", "向量检索超时") from None
    except ModelAPIError:
        raise ApiError(502, "embedding_service_failed", "向量服务调用失败") from None

    if result is None:
        raise ApiError(404, "knowledge_version_not_found", "文档版本不存在")

    response.headers["Cache-Control"] = "no-store"
    return result


@router.post(
    "/versions/{version_id}/retrieve",
    response_model=list[KnowledgeEvidence],
    dependencies=[Depends(require_trusted_origin)],
)
async def retrieve_evidence(
    version_id: UUID,
    data: EvidenceQuery,
    request: Request,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
) -> list[KnowledgeEvidence]:
    try:
        result = await retrieve_version_evidence(
            session, user.id, version_id, data, request.app.state.settings
        )
    except DatasetNotFound:
        raise ApiError(404, "dataset_not_found", "数据集不存在") from None
    except KnowledgeIndexRejected as error:
        raise ApiError(409, "knowledge_retrieval_rejected", str(error)) from None
    except TimeoutError:
        raise ApiError(504, "knowledge_retrieval_timeout", "知识检索超时") from None
    except ModelAPIError:
        raise ApiError(502, "embedding_service_failed", "向量服务调用失败") from None

    if result is None:
        raise ApiError(404, "knowledge_version_not_found", "文档版本不存在")

    response.headers["Cache-Control"] = "no-store"
    return result


@router.post(
    "/evidence",
    response_model=BusinessEvidenceResult,
    dependencies=[Depends(require_trusted_origin)],
)
async def business_evidence(
    data: EvidenceQuery,
    request: Request,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
) -> BusinessEvidenceResult:
    if "\x00" in data.question:
        raise ApiError(422, "invalid_question", "问题不能包含 NUL 字符")

    try:
        result = await retrieve_business_evidence(
            session, user.id, data, request.app.state.settings
        )
    except DatasetNotFound:
        raise ApiError(404, "dataset_not_found", "数据集不存在") from None
    except KnowledgeIndexRejected as error:
        raise ApiError(409, "knowledge_retrieval_rejected", str(error)) from None
    except TimeoutError:
        raise ApiError(504, "knowledge_retrieval_timeout", "知识检索超时") from None
    except ModelAPIError:
        raise ApiError(502, "embedding_service_failed", "向量服务调用失败") from None

    response.headers["Cache-Control"] = "no-store"
    return result


@router.post(
    "/versions/{version_id}/retrieval-comparison",
    dependencies=[Depends(require_trusted_origin)],
)
async def retrieval_comparison(
    version_id: UUID,
    data: VectorSearchInput,
    request: Request,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
    candidate_limit: Annotated[int, Query(ge=1, le=1000)] = 20,
) -> dict:

    if data.limit > candidate_limit or "\x00" in data.question:
        raise ApiError(422, "invalid_comparison", "检查问题和候选预算")
    settings = request.app.state.settings.model_copy(deep=True)
    async with session.begin():
        if await find_owned_version(session, user.id, version_id) is None:
            raise ApiError(404, "knowledge_version_not_found", "文档版本不存在")
        generation = await find_active_generation(session, version_id)
        if generation is None:
            raise ApiError(409, "knowledge_index_missing", "请先激活索引")
        expected = {
            "model": settings.bailian_embedding_model,
            "dimensions": 1024,
            "input_format": "chunk-content-v1",
        }
        if (
            generation.provider != "bailian"
            or generation.embedding_model != settings.bailian_embedding_model
            or generation.dimensions != settings.bailian_embedding_dimensions
            or generation.config_snapshot != expected
        ):
            raise ApiError(409, "knowledge_index_mismatch", "当前模型与索引不一致")
    try:
        vectors = await embed_texts(settings, [data.question])
        result = await compare_versions_retrievals(
            session,
            user.id,
            [version_id],
            data.question,
            vectors[0],
            settings,
            limit=data.limit,
            candidate_limit=candidate_limit,
        )
    except KnowledgeIndexRejected as error:
        raise ApiError(409, "knowledge_retrieval_rejected", str(error)) from None
    except TimeoutError:
        raise ApiError(504, "knowledge_retrieval_timeout", "知识检索超时") from None
    except ModelAPIError:
        raise ApiError(502, "embedding_service_failed", "向量服务调用失败") from None
    if result is None:
        raise ApiError(404, "knowledge_version_not_found", "文档版本不存在")
    response.headers["Cache-Control"] = "no-store"
    return result
