from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Query,
    Request,
    Response,
    UploadFile,
)
from pydantic import AwareDatetime, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.database import get_session
from app.core.exception_handlers import ApiError
from app.modules.artifacts.errors import UploadRejected
from app.modules.artifacts.service import discard_upload, store_upload
from app.modules.datasets.errors import DatasetNotFound
from app.modules.identity.dependencies import CurrentUserDep, require_trusted_origin
from app.modules.knowledge.errors import KnowledgeReviewRejected
from app.modules.knowledge.repository import summarize_library
from app.modules.knowledge.schemas import (
    ChunkOutput,
    ChunkPage,
    DocumentRename,
    KnowledgeDocumentList,
    KnowledgeImport,
    KnowledgeReviewInput,
    KnowledgeReviewOutput,
    NewVersionImport,
)
from app.modules.knowledge.services.documents import (
    archive_document,
    list_knowledge_documents,
    read_owned_document,
    read_version_chunks,
    rename_document,
    search_version_chunks,
)
from app.modules.knowledge.services.ingestion import (
    create_imported_document,
    create_new_version,
)
from app.modules.knowledge.services.review import review_knowledge_version
from app.modules.rag.errors import KnowledgeImportRejected
from app.modules.rag.loader import load_markdown

router = APIRouter()
SessionDep = Annotated[AsyncSession, Depends(get_session)]


@router.get("/summary")
async def library_summary(user: CurrentUserDep, session: SessionDep, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await summarize_library(session, user.id)


@router.put(
    "/documents/{document_id}",
    dependencies=[Depends(require_trusted_origin)],
    status_code=204,
)
async def rename(
    document_id: UUID, data: DocumentRename, user: CurrentUserDep, session: SessionDep
):
    await rename_document(session, user.id, document_id, data.title)


@router.delete(
    "/documents/{document_id}",
    dependencies=[Depends(require_trusted_origin)],
    status_code=204,
)
async def archive(document_id: UUID, user: CurrentUserDep, session: SessionDep):
    await archive_document(session, user.id, document_id, True)


@router.post(
    "/documents/{document_id}/restore",
    dependencies=[Depends(require_trusted_origin)],
    status_code=204,
)
async def restore(document_id: UUID, user: CurrentUserDep, session: SessionDep):
    await archive_document(session, user.id, document_id, False)


@router.get("/documents", response_model=KnowledgeDocumentList)
async def list_documents(
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    q: Annotated[str, Query(max_length=200)] = "",
    archived: bool = False,
) -> KnowledgeDocumentList:
    result = await list_knowledge_documents(
        session, user.id, page, page_size, q, archived
    )

    response.headers["Cache-Control"] = "no-store"
    return result


@router.get(
    "/versions/{version_id}/chunks",
    response_model=ChunkPage,
)
async def read_chunks(
    version_id: UUID,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    result = await read_version_chunks(
        session,
        user.id,
        version_id,
        page,
        page_size,
    )

    if result is None:
        raise ApiError(
            404,
            "knowledge_version_not_found",
            "文档版本不存在",
        )

    response.headers["Cache-Control"] = "no-store"
    return result


@router.get(
    "/versions/{version_id}/search",
    response_model=list[ChunkOutput],
)
async def search(
    version_id: UUID,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
    q: Annotated[str, Query(min_length=1, max_length=100)],
    limit: Annotated[int, Query(ge=1, le=10)] = 5,
):
    keyword = q.strip()
    if not keyword:
        raise ApiError(422, "empty_keyword", "关键词不能为空")

    result = await search_version_chunks(
        session,
        user.id,
        version_id,
        keyword,
        limit,
    )

    if result is None:
        raise ApiError(
            404,
            "knowledge_version_not_found",
            "文档版本不存在",
        )

    response.headers["Cache-Control"] = "no-store"
    return result


@router.post(
    "/versions/{version_id}/review",
    response_model=KnowledgeReviewOutput,
    dependencies=[Depends(require_trusted_origin)],
)
async def review_version(
    version_id: UUID,
    data: KnowledgeReviewInput,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
) -> KnowledgeReviewOutput:
    try:
        result = await review_knowledge_version(session, user.id, version_id, data)
    except KnowledgeReviewRejected as error:
        raise ApiError(409, "knowledge_review_rejected", str(error)) from None

    if result is None:
        raise ApiError(404, "knowledge_version_not_found", "文档版本不存在")

    response.headers["Cache-Control"] = "no-store"
    return result


@router.post(
    "/documents",
    status_code=201,
    dependencies=[Depends(require_trusted_origin)],
)
async def upload_document(
    request: Request,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
    title: Annotated[str, Form(min_length=1, max_length=200)],
    source_description: Annotated[str, Form(min_length=1, max_length=255)],
    business_scope: Annotated[str, Form(min_length=1, max_length=120)],
    valid_from: Annotated[AwareDatetime, Form()],
    file: Annotated[UploadFile, File()],
    valid_until: Annotated[AwareDatetime | None, Form()] = None,
    dataset_id: Annotated[UUID | None, Form()] = None,
):
    settings = request.app.state.settings
    stored = None
    database_started = False

    try:
        try:
            data = KnowledgeImport(
                title=title,
                source_description=source_description,
                business_scope=business_scope,
                valid_from=valid_from,
                valid_until=valid_until,
                dataset_id=dataset_id,
            )
        except ValidationError:
            raise ApiError(
                422,
                "invalid_knowledge_metadata",
                "来源、业务范围或有效期参数不合法",
            ) from None

        # 首版知识导入限制为 1 MiB。
        stored = await run_in_threadpool(
            store_upload,
            file.file,
            file.filename,
            settings.storage_dir,
            min(settings.upload_max_bytes, 1024 * 1024),
            allowed_suffixes=frozenset({".md", ".txt"}),
        )

        path = settings.storage_dir.resolve() / stored.storage_key

        try:
            documents = await run_in_threadpool(load_markdown, path)
        except UnicodeDecodeError:
            raise ApiError(
                422,
                "invalid_text_encoding",
                "请上传 UTF-8 编码的 Markdown 或 TXT 文件",
            ) from None

        if not documents:
            raise ApiError(422, "empty_document", "文档没有有效内容")

        if len(documents) > 1000:
            raise ApiError(422, "too_many_chunks", "文档分块数量超过 1000")

        if any("\x00" in document.page_content for document in documents):
            raise KnowledgeImportRejected("文档不能包含 NUL 字符")

        database_started = True

        result = await create_imported_document(
            session,
            user.id,
            data,
            stored,
            documents,
        )

    except (UploadRejected, DatasetNotFound, KnowledgeImportRejected) as error:
        # 明确失败且事务已回滚，可以清理文件；未知提交结果仍保留原文件。
        if stored is not None:
            await run_in_threadpool(
                discard_upload,
                stored,
                settings.storage_dir,
            )
            stored = None

        if isinstance(error, DatasetNotFound):
            raise ApiError(404, "dataset_not_found", "数据集不存在") from None
        if isinstance(error, KnowledgeImportRejected):
            raise ApiError(422, "invalid_knowledge_text", str(error)) from None
        raise ApiError(error.status_code, error.code, error.message) from None

    finally:
        try:
            # 尚未进入数据库阶段的失败，可以直接清理文件。
            if stored is not None and not database_started:
                await run_in_threadpool(
                    discard_upload,
                    stored,
                    settings.storage_dir,
                )
        finally:
            await file.close()

    response.headers["Cache-Control"] = "no-store"
    return result


@router.post(
    "/documents/{document_id}/versions",
    status_code=201,
    dependencies=[Depends(require_trusted_origin)],
)
async def upload_new_version(
    document_id: UUID,
    request: Request,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
    source_description: Annotated[str, Form(min_length=1, max_length=255)],
    business_scope: Annotated[str, Form(min_length=1, max_length=120)],
    valid_from: Annotated[AwareDatetime, Form()],
    file: Annotated[UploadFile, File()],
    valid_until: Annotated[AwareDatetime | None, Form()] = None,
    dataset_id: Annotated[UUID | None, Form()] = None,
):
    settings = request.app.state.settings
    stored = None
    database_started = False

    try:
        # 先查归属，避免为其他账户的文档落盘
        if not await read_owned_document(session, user.id, document_id):
            raise ApiError(404, "knowledge_document_not_found", "知识文档不存在")

        try:
            data = NewVersionImport(
                source_description=source_description,
                business_scope=business_scope,
                valid_from=valid_from,
                valid_until=valid_until,
                dataset_id=dataset_id,
            )
        except ValidationError:
            raise ApiError(
                422, "invalid_knowledge_metadata", "来源、业务范围或有效期参数不合法"
            ) from None

        stored = await run_in_threadpool(
            store_upload,
            file.file,
            file.filename,
            settings.storage_dir,
            min(settings.upload_max_bytes, 1024 * 1024),
            allowed_suffixes=frozenset({".md", ".txt"}),
        )
        path = settings.storage_dir.resolve() / stored.storage_key

        try:
            documents = await run_in_threadpool(load_markdown, path)
        except UnicodeDecodeError:
            raise ApiError(
                422, "invalid_text_encoding", "请上传 UTF-8 编码的 Markdown 或 TXT 文件"
            ) from None

        if not documents:
            raise ApiError(422, "empty_document", "文档没有有效内容")
        if len(documents) > 1000:
            raise ApiError(422, "too_many_chunks", "文档分块数量超过 1000")
        if any("\x00" in d.page_content for d in documents):
            raise KnowledgeImportRejected("文档不能包含 NUL 字符")

        database_started = True
        result = await create_new_version(
            session, user.id, document_id, data, stored, documents
        )

    except (UploadRejected, DatasetNotFound, KnowledgeImportRejected) as error:
        if stored is not None:
            await run_in_threadpool(discard_upload, stored, settings.storage_dir)
            stored = None
        if isinstance(error, DatasetNotFound):
            raise ApiError(404, "dataset_not_found", "数据集不存在") from None
        if isinstance(error, KnowledgeImportRejected):
            raise ApiError(422, "invalid_knowledge_text", str(error)) from None
        raise ApiError(error.status_code, error.code, error.message) from None
    finally:
        if stored is not None and not database_started:
            await run_in_threadpool(discard_upload, stored, settings.storage_dir)
        await file.close()

    response.headers["Cache-Control"] = "no-store"
    return result
