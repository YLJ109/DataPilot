from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.datasets.models import Dataset, DatasetVersion


async def insert_dataset(session: AsyncSession, dataset: Dataset) -> None:
    session.add(dataset)
    await session.flush()


async def find_owned_dataset(
    session: AsyncSession,
    owner_id: UUID,
    dataset_id: UUID,
    *,
    for_update: bool = False,
) -> Dataset | None:
    statement = select(Dataset).where(
        Dataset.id == dataset_id,
        Dataset.owner_id == owner_id,
    )
    if for_update:
        statement = statement.with_for_update()
    return await session.scalar(statement)


async def latest_version_number(session: AsyncSession, dataset_id: UUID) -> int:
    # 调用方先锁定所属数据集，再查询和分配版本号。
    latest = await session.scalar(
        select(func.max(DatasetVersion.version_no)).where(
            DatasetVersion.dataset_id == dataset_id
        )
    )
    return latest or 0


async def insert_version(session: AsyncSession, version: DatasetVersion) -> None:
    session.add(version)
    await session.flush()


async def claim_uploaded_version(
    session: AsyncSession,
    owner_id: UUID,
    version_id: UUID,
) -> UUID | None:
    statement = (
        update(DatasetVersion)
        .where(
            DatasetVersion.id == version_id,
            DatasetVersion.status == "uploaded",
            DatasetVersion.dataset_id.in_(
                select(Dataset.id).where(Dataset.owner_id == owner_id)
            ),
        )
        .values(
            status="processing",
            profile=None,
            error_message=None,
        )
        .returning(DatasetVersion.artifact_id)
    )
    return await session.scalar(statement)


async def save_parsing_result(
    session: AsyncSession,
    owner_id: UUID,
    version_id: UUID,
    *,
    status: str,
    profile: dict | None,
    error_message: str | None,
) -> bool:
    statement = (
        update(DatasetVersion)
        .where(
            DatasetVersion.id == version_id,
            DatasetVersion.status == "processing",
            DatasetVersion.dataset_id.in_(
                select(Dataset.id).where(Dataset.owner_id == owner_id)
            ),
        )
        .values(
            status=status,
            profile=profile,
            error_message=error_message,
        )
        .returning(DatasetVersion.id)
    )
    return await session.scalar(statement) is not None


async def find_owned_version(
    session: AsyncSession,
    owner_id: UUID,
    dataset_id: UUID,
    version_id: UUID,
) -> DatasetVersion | None:
    return await session.scalar(
        select(DatasetVersion)
        .join(Dataset, Dataset.id == DatasetVersion.dataset_id)
        .where(
            Dataset.owner_id == owner_id,
            Dataset.id == dataset_id,
            DatasetVersion.id == version_id,
        )
    )


async def search_datasets(session, owner_id, query, status, sort, page, page_size):
    latest = (
        select(DatasetVersion.status)
        .where(DatasetVersion.dataset_id == Dataset.id)
        .order_by(DatasetVersion.version_no.desc())
        .limit(1)
        .correlate(Dataset)
        .scalar_subquery()
    )
    count = (
        select(func.count())
        .where(DatasetVersion.dataset_id == Dataset.id)
        .correlate(Dataset)
        .scalar_subquery()
    )
    conditions = [Dataset.owner_id == owner_id]
    if query:
        conditions.append(Dataset.name.contains(query, autoescape=True))
    if status:
        conditions.append(func.coalesce(latest, "empty") == status)
    total = await session.scalar(
        select(func.count()).select_from(Dataset).where(*conditions)
    )
    order = Dataset.name.asc() if sort == "name" else Dataset.created_at.desc()
    rows = await session.execute(
        select(
            Dataset.id,
            Dataset.name,
            Dataset.created_at,
            count.label("version_count"),
            latest.label("latest_status"),
        )
        .where(*conditions)
        .order_by(order, Dataset.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return list(rows.mappings()), total


async def list_versions(session, dataset_id, page=1, page_size=20, *, for_update=False):
    statement = (
        select(DatasetVersion)
        .where(DatasetVersion.dataset_id == dataset_id)
        .order_by(DatasetVersion.version_no.desc())
    )
    if for_update:
        statement = statement.with_for_update()
    else:
        statement = statement.offset((page - 1) * page_size).limit(page_size)
    return list((await session.scalars(statement)).all())


async def count_versions(session, dataset_id):
    return await session.scalar(
        select(func.count())
        .select_from(DatasetVersion)
        .where(DatasetVersion.dataset_id == dataset_id)
    )


async def rename_dataset(session, dataset, name):
    dataset.name = name
    await session.flush()


async def remove_dataset_rows(session, dataset):
    await session.execute(
        delete(DatasetVersion).where(DatasetVersion.dataset_id == dataset.id)
    )
    await session.delete(dataset)
    await session.flush()


async def reset_failed_version(session, version):
    version.status = "uploaded"
    version.error_message = None
    version.profile = None
    await session.flush()


async def pending_versions(session, limit=20, version_id=None):
    return (
        await session.execute(
            select(DatasetVersion.id, Dataset.owner_id)
            .join(Dataset, Dataset.id == DatasetVersion.dataset_id)
            .where(DatasetVersion.status.in_(["uploaded", "processing"]))
            .where(DatasetVersion.id == version_id if version_id is not None else True)
            .order_by(DatasetVersion.created_at, DatasetVersion.id)
            .limit(limit)
        )
    ).all()


async def recover_processing_version(session, version_id):
    # 仅 Worker 持有该版本的 PostgreSQL 会话锁时调用。
    await session.execute(
        update(DatasetVersion)
        .where(DatasetVersion.id == version_id, DatasetVersion.status == "processing")
        .values(status="uploaded")
    )
