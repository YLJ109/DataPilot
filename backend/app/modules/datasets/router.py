from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Header,
    Query,
    Request,
    Response,
    UploadFile,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse

from app.core.database import get_session
from app.core.exception_handlers import ApiError, ErrorResponse
from app.modules.artifacts.errors import ArtifactNotFound, UploadRejected
from app.modules.artifacts.service import discard_upload, store_upload
from app.modules.datasets import service
from app.modules.datasets.errors import (
    DatasetBusy,
    DatasetNotFound,
    DatasetVersionNotFound,
)
from app.modules.datasets.schemas import (
    CleaningApplyRequest,
    CleaningPreviewRequest,
    DatasetCreate,
    DatasetList,
    DatasetOutput,
    DatasetQuery,
    DatasetVersionDetail,
    DatasetVersionList,
    DatasetVersionOutput,
)
from app.modules.datasets.service import (
    create_dataset,
    create_uploaded_version,
    read_dataset,
    read_dataset_version,
)
from app.modules.identity.dependencies import CurrentUserDep, require_trusted_origin

router = APIRouter(
    prefix="/api/v1/datasets",
    tags=["数据集"],
)

SessionDep = Annotated[AsyncSession, Depends(get_session)]


@router.post("/examples", dependencies=[Depends(require_trusted_origin)])
async def examples(request: Request, response: Response, user: CurrentUserDep, session: SessionDep):
    from app.modules.datasets.examples import load_examples

    response.headers["Cache-Control"] = "no-store"
    try:
        return await load_examples(session, user.id, request.app.state.settings)
    except UploadRejected as error:
        raise ApiError(error.status_code, error.code, error.message) from None


@router.post(
    "/{dataset_id}/versions/{version_id}/cleaning/preview",
    dependencies=[Depends(require_trusted_origin)],
)
async def preview_cleaning(
    dataset_id: UUID,
    version_id: UUID,
    data: CleaningPreviewRequest,
    request: Request,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
):
    from app.modules.datasets.cleaning import clean_version

    response.headers["Cache-Control"] = "no-store"
    try:
        return await clean_version(
            session, user.id, dataset_id, version_id, data, request.app.state.settings
        )
    except UploadRejected as error:
        raise ApiError(error.status_code, error.code, error.message) from None


@router.post(
    "/{dataset_id}/versions/{version_id}/cleaning/apply",
    status_code=201,
    response_model=DatasetVersionDetail,
    dependencies=[Depends(require_trusted_origin)],
)
async def apply_cleaning(
    dataset_id: UUID,
    version_id: UUID,
    data: CleaningApplyRequest,
    request: Request,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
    idempotency_key: Annotated[
        str, Header(alias="Idempotency-Key", min_length=8, max_length=64)
    ],
):
    from app.modules.datasets.cleaning import clean_version

    response.headers["Cache-Control"] = "no-store"
    try:
        return await clean_version(
            session,
            user.id,
            dataset_id,
            version_id,
            data,
            request.app.state.settings,
            idempotency_key=idempotency_key,
        )
    except UploadRejected as error:
        raise ApiError(error.status_code, error.code, error.message) from None


@router.get("", response_model=DatasetList)
async def search(
    query: Annotated[DatasetQuery, Query()],
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
):
    response.headers["Cache-Control"] = "no-store"
    return await service.search_datasets(
        session, user.id, query.q, query.status, query.sort, query.page, query.page_size
    )


@router.post(
    "",
    status_code=201,
    response_model=DatasetOutput,
    dependencies=[Depends(require_trusted_origin)],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)
async def create(
    data: DatasetCreate,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
) -> DatasetOutput:
    # 归属来自已验证身份，不取前端传入的用户 ID
    result = await create_dataset(session, user.id, data)

    response.headers["Cache-Control"] = "no-store"
    return result


@router.get(
    "/{dataset_id}",
    response_model=DatasetOutput,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
)
async def read(
    dataset_id: UUID,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
) -> DatasetOutput:
    try:
        result = await read_dataset(
            session,
            user.id,
            dataset_id,
        )
    except DatasetNotFound:
        raise ApiError(
            404,
            "dataset_not_found",
            "数据集不存在",
        ) from None

    response.headers["Cache-Control"] = "no-store"
    return result


@router.post(
    "/{dataset_id}/versions",
    status_code=201,
    response_model=DatasetVersionOutput,
    dependencies=[Depends(require_trusted_origin)],
)
async def upload_version(
    dataset_id: UUID,
    request: Request,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
    file: Annotated[UploadFile, File()],
) -> DatasetVersionOutput:
    settings = request.app.state.settings
    stored = None

    try:
        length = request.headers.get("content-length")
        if length and (
            not length.isdigit() or int(length) > settings.upload_max_bytes + 65_536
        ):
            raise ApiError(413, "file_too_large", "文件超过上传大小限制")
        # 先检查数据集是否属于当前用户
        await read_dataset(session, user.id, dataset_id)

        # 同步文件读写放进线程池，避免阻塞异步接口
        stored = await run_in_threadpool(
            store_upload,
            file.file,
            file.filename,
            settings.storage_dir,
            settings.upload_max_bytes,
        )

        # 文件保存成功后，登记文件并创建版本
        result = await create_uploaded_version(
            session,
            user.id,
            dataset_id,
            stored,
        )
    except DatasetNotFound:
        if stored is not None:
            await run_in_threadpool(discard_upload, stored, settings.storage_dir)
        raise ApiError(404, "dataset_not_found", "数据集不存在") from None
    except UploadRejected as error:
        if stored is not None:
            await run_in_threadpool(discard_upload, stored, settings.storage_dir)
        raise ApiError(
            error.status_code,
            error.code,
            error.message,
        ) from None
    finally:
        await file.close()

    response.headers["Cache-Control"] = "no-store"
    return result


@router.get("/{dataset_id}/versions", response_model=DatasetVersionList)
async def versions(
    dataset_id: UUID,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    try:
        result = await service.list_dataset_versions(
            session, user.id, dataset_id, page, page_size
        )
    except DatasetNotFound:
        raise ApiError(404, "dataset_not_found", "数据集不存在") from None
    response.headers["Cache-Control"] = "no-store"
    return result


@router.patch(
    "/{dataset_id}",
    response_model=DatasetOutput,
    dependencies=[Depends(require_trusted_origin)],
)
async def rename(
    dataset_id: UUID,
    data: DatasetCreate,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
):
    try:
        result = await service.rename_dataset(session, user.id, dataset_id, data.name)
    except DatasetNotFound:
        raise ApiError(404, "dataset_not_found", "数据集不存在") from None
    response.headers["Cache-Control"] = "no-store"
    return result


@router.delete(
    "/{dataset_id}", status_code=204, dependencies=[Depends(require_trusted_origin)]
)
async def remove(
    dataset_id: UUID, request: Request, user: CurrentUserDep, session: SessionDep
):
    try:
        await service.delete_dataset(
            session, user.id, dataset_id, request.app.state.settings.storage_dir
        )
    except DatasetNotFound:
        raise ApiError(404, "dataset_not_found", "数据集不存在") from None
    except DatasetBusy:
        raise ApiError(409, "dataset_busy", "正在解析，请处理结束后再删除") from None
    except IntegrityError:
        raise ApiError(
            409, "dataset_in_use", "数据集仍被其他记录引用，不能删除"
        ) from None
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.post(
    "/{dataset_id}/versions/{version_id}/retry",
    response_model=DatasetVersionOutput,
    dependencies=[Depends(require_trusted_origin)],
)
async def retry(
    dataset_id: UUID,
    version_id: UUID,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
):
    try:
        result = await service.retry_version(session, user.id, dataset_id, version_id)
    except DatasetNotFound, DatasetVersionNotFound:
        raise ApiError(404, "dataset_version_not_found", "数据集版本不存在") from None
    except DatasetBusy:
        raise ApiError(409, "version_not_failed", "只有失败的版本可以重试") from None
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get("/{dataset_id}/versions/{version_id}/download")
async def download(
    dataset_id: UUID,
    version_id: UUID,
    request: Request,
    user: CurrentUserDep,
    session: SessionDep,
):
    try:
        source = await service.version_source(
            session,
            user.id,
            dataset_id,
            version_id,
            request.app.state.settings.storage_dir,
        )
    except DatasetVersionNotFound, ArtifactNotFound:
        raise ApiError(404, "dataset_version_not_found", "数据集版本不存在") from None
    if not source.path.is_file():
        raise ApiError(410, "file_unavailable", "原文件已不可用")
    return FileResponse(
        source.path,
        filename=source.original_name,
        media_type="application/octet-stream",
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.get(
    "/{dataset_id}/versions/{version_id}",
    response_model=DatasetVersionDetail,
)
async def read_version(
    dataset_id: UUID,
    version_id: UUID,
    response: Response,
    user: CurrentUserDep,
    session: SessionDep,
) -> DatasetVersionDetail:
    try:
        result = await read_dataset_version(session, user.id, dataset_id, version_id)
    except DatasetVersionNotFound:
        raise ApiError(
            404,
            "dataset_version_not_found",
            "数据集版本不存在",
        ) from None

    response.headers["Cache-Control"] = "no-store"
    return result
