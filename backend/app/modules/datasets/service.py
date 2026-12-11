import asyncio
import logging
from pathlib import Path
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.artifacts.errors import UploadRejected
from app.modules.artifacts.service import (
    ArtifactSource,
    StoredFile,
    get_file_source,
    register_file,
    unregister_file,
)
from app.modules.datasets import repository
from app.modules.datasets.errors import (
    DatasetBusy,
    DatasetNotFound,
    DatasetVersionNotFound,
)
from app.modules.datasets.models import Dataset, DatasetVersion
from app.modules.datasets.repository import (
    claim_uploaded_version,
    find_owned_dataset,
    find_owned_version,
    insert_dataset,
    insert_version,
    latest_version_number,
    save_parsing_result,
)
from app.modules.datasets.runner import run_parser
from app.modules.datasets.schemas import (
    DatasetCreate,
    DatasetOutput,
    DatasetVersionDetail,
    DatasetVersionOutput,
)

logger = logging.getLogger(__name__)


async def require_owned_dataset(
    session: AsyncSession,
    owner_id: UUID,
    dataset_id: UUID,
) -> None:
    """在调用方事务内检查归属并锁定数据集，防止绑定期间被删除。"""
    dataset = await find_owned_dataset(session, owner_id, dataset_id, for_update=True)
    if dataset is None:
        raise DatasetNotFound


async def create_dataset(
    session: AsyncSession,
    owner_id: UUID,
    data: DatasetCreate,
) -> DatasetOutput:
    async with session.begin():
        dataset = Dataset(
            owner_id=owner_id,
            name=data.name,
        )
        await insert_dataset(session, dataset)

        result = DatasetOutput.model_validate(dataset)

    return result


async def read_dataset(
    session: AsyncSession,
    owner_id: UUID,
    dataset_id: UUID,
) -> DatasetOutput:
    async with session.begin():
        dataset = await find_owned_dataset(session, owner_id, dataset_id)

        if dataset is None:
            raise DatasetNotFound

        return DatasetOutput.model_validate(dataset)


async def create_uploaded_version(
    session: AsyncSession,
    owner_id: UUID,
    dataset_id: UUID,
    stored: StoredFile,
    *,
    after_create=None,
) -> DatasetVersionOutput:
    """注册上传；after_create在提交前执行，异常会回滚版本和调用方记录。"""
    async with session.begin():
        # 检查归属，并锁住当前数据集行
        dataset = await find_owned_dataset(
            session, owner_id, dataset_id, for_update=True
        )
        if dataset is None:
            raise DatasetNotFound

        # 找到当前最大版本号
        latest = await latest_version_number(session, dataset_id)
        if latest >= 100:
            raise UploadRejected(409, "version_limit", "一个数据集最多保留 100 个版本")

        artifact_id = await register_file(session, owner_id, stored)

        version = DatasetVersion(
            dataset_id=dataset_id,
            artifact_id=artifact_id,
            version_no=latest + 1,
            status="uploaded",
        )
        await insert_version(session, version)

        # 来源冻结记录与新版本共用事务，避免进程中断后重复生成快照。
        if after_create is not None:
            await after_create(session, version.id)

        result = DatasetVersionOutput.model_validate(version)

    return result


async def begin_version_parsing(
    session: AsyncSession,
    owner_id: UUID,
    version_id: UUID,
    storage_dir: Path,
) -> ArtifactSource | None:
    async with session.begin():
        artifact_id = await claim_uploaded_version(session, owner_id, version_id)
        if artifact_id is None:
            return None

        source = await get_file_source(session, owner_id, artifact_id, storage_dir)

    # 事务已提交，后续解析不会一直占着数据库锁
    return source


async def process_dataset_version(
    session: AsyncSession,
    owner_id: UUID,
    version_id: UUID,
    storage_dir: Path,
    *,
    lock_backend_pid: int | None = None,
) -> bool:
    source = await begin_version_parsing(session, owner_id, version_id, storage_dir)
    if source is None:
        return False

    profile, error_message = await asyncio.to_thread(run_parser, source)

    # 解析结束后，重新开启短事务保存结果
    async with session.begin():
        # 连接断开后会话锁已释放；旧执行者不能用新连接写回结果。
        if (
            lock_backend_pid is not None
            and await session.scalar(select(func.pg_backend_pid())) != lock_backend_pid
        ):
            return False
        saved = await save_parsing_result(
            session,
            owner_id,
            version_id,
            status="failed" if error_message else "ready",
            profile=profile,
            error_message=error_message,
        )

    return saved


async def search_datasets(session, owner_id, query, status, sort, page, page_size):
    async with session.begin():
        items, total = await repository.search_datasets(
            session, owner_id, query, status, sort, page, page_size
        )
        return {
            "items": [dict(item) for item in items],
            "total": total,
            "page": page,
            "page_size": page_size,
        }


async def list_dataset_versions(session, owner_id, dataset_id, page, page_size):
    async with session.begin():
        if await find_owned_dataset(session, owner_id, dataset_id) is None:
            raise DatasetNotFound
        items = await repository.list_versions(session, dataset_id, page, page_size)
        return {
            "items": [DatasetVersionOutput.model_validate(item) for item in items],
            "total": await repository.count_versions(session, dataset_id),
            "page": page,
            "page_size": page_size,
        }


async def rename_dataset(session, owner_id, dataset_id, name):
    async with session.begin():
        dataset = await find_owned_dataset(
            session, owner_id, dataset_id, for_update=True
        )
        if dataset is None:
            raise DatasetNotFound
        await repository.rename_dataset(session, dataset, name)
        result = DatasetOutput.model_validate(dataset)
    return result


async def retry_version(session, owner_id, dataset_id, version_id):
    async with session.begin():
        if (
            await find_owned_dataset(session, owner_id, dataset_id, for_update=True)
            is None
        ):
            raise DatasetNotFound
        version = await find_owned_version(session, owner_id, dataset_id, version_id)
        if version is None:
            raise DatasetVersionNotFound
        if version.status != "failed":
            raise DatasetBusy
        await repository.reset_failed_version(session, version)
        result = DatasetVersionOutput.model_validate(version)
    return result


async def version_source(session, owner_id, dataset_id, version_id, storage_dir):
    async with session.begin():
        version = await find_owned_version(session, owner_id, dataset_id, version_id)
        if version is None:
            raise DatasetVersionNotFound
        return await get_file_source(
            session, owner_id, version.artifact_id, storage_dir
        )


async def delete_dataset(session, owner_id, dataset_id, storage_dir):
    from app.core.exception_handlers import ApiError
    from app.modules.evaluations.service import (
        references_dataset as evaluation_references,
    )
    from app.modules.tasks.service import references_dataset

    async with session.begin():
        dataset = await find_owned_dataset(
            session, owner_id, dataset_id, for_update=True
        )
        if dataset is None:
            raise DatasetNotFound
        if await references_dataset(
            session, owner_id, dataset_id
        ) or await evaluation_references(session, owner_id, dataset_id):
            raise ApiError(
                409,
                "dataset_referenced",
                "数据集已被分析任务或冻结题集引用，请保留原始证据",
            )
        versions = await repository.list_versions(session, dataset_id, for_update=True)
        if any(version.status == "processing" for version in versions):
            raise DatasetBusy
        artifact_ids = [version.artifact_id for version in versions]
        await repository.remove_dataset_rows(session, dataset)
        paths = [
            await unregister_file(session, owner_id, artifact_id, storage_dir)
            for artifact_id in artifact_ids
        ]
    # 只有元数据事务明确提交成功后才删除磁盘文件。
    for path in paths:
        try:
            await asyncio.to_thread(path.unlink, missing_ok=True)
        except OSError:
            logger.warning("文件待清理：%s", path.name)


async def read_dataset_version(
    session: AsyncSession,
    owner_id: UUID,
    dataset_id: UUID,
    version_id: UUID,
) -> DatasetVersionDetail:
    async with session.begin():
        version = await find_owned_version(session, owner_id, dataset_id, version_id)
        if version is None:
            raise DatasetVersionNotFound

        return DatasetVersionDetail.model_validate(version)
