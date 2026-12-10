"""供分析模块使用的授权、不可变数据版本接口。"""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exception_handlers import ApiError
from app.modules.datasets.models import Dataset, DatasetVersion


async def analysis_version(
    session: AsyncSession,
    owner_id: UUID,
    dataset_id: UUID | None,
    version_id: UUID | None = None,
) -> DatasetVersion:
    statement = (
        select(DatasetVersion)
        .join(Dataset)
        .where(
            Dataset.owner_id == owner_id,
            Dataset.id == dataset_id,
            DatasetVersion.status == "ready",
        )
    )
    if version_id is not None:
        statement = statement.where(DatasetVersion.id == version_id)
    version = await session.scalar(
        statement.order_by(DatasetVersion.version_no.desc())
        .limit(1)
        .with_for_update(of=Dataset)
    )
    if version is None:
        raise ApiError(422, "dataset_unavailable", "请选择属于当前账户的已解析数据版本")
    return version


def read_analysis_rows(source) -> list[dict[str, str]]:
    import hashlib
    from io import BytesIO
    from pathlib import Path

    from app.modules.datasets.parser import read_table

    if source.size_bytes > 10 * 1024 * 1024:
        raise ValueError("数据文件超过分析上限")
    with source.path.open("rb") as stream:
        raw = stream.read(10 * 1024 * 1024 + 1)
    if (
        len(raw) != source.size_bytes
        or hashlib.sha256(raw).hexdigest() != source.sha256
    ):
        raise ValueError("数据文件完整性检查失败")
    file_format = Path(source.original_name).suffix.lower().removeprefix(".")
    with BytesIO(raw) as stream, read_table(stream, file_format) as (columns, rows, _):
        return [dict(zip(columns, row, strict=True)) for row in rows]
