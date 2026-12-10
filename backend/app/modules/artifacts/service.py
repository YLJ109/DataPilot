from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.artifacts.errors import ArtifactNotFound, UploadRejected
from app.modules.artifacts.models import Artifact
from app.modules.artifacts.repository import (
    find_owned_artifact,
    insert_artifact,
    lock_owner_storage,
    remove_artifact,
    storage_usage,
)

# 保留模块公开入口，调用方无需依赖内部存储实现。
from app.modules.artifacts.storage import StoredFile as StoredFile
from app.modules.artifacts.storage import discard_upload as discard_upload
from app.modules.artifacts.storage import store_upload as store_upload


async def register_file(
    session: AsyncSession,
    owner_id: UUID,
    stored: StoredFile,
) -> UUID:
    await lock_owner_storage(session, owner_id)
    count, size = await storage_usage(session, owner_id)
    if count >= 1000 or size + stored.size_bytes > 1024 * 1024 * 1024:
        raise UploadRejected(
            409, "storage_quota_exceeded", "账户文件数量或 1 GiB 存储配额已用完"
        )
    artifact = Artifact(
        owner_id=owner_id,
        original_name=stored.original_name,
        storage_key=stored.storage_key,
        size_bytes=stored.size_bytes,
        sha256=stored.sha256,
    )
    await insert_artifact(session, artifact)

    # 这里只登记，不提交，由外层统一控制事务
    return artifact.id


@dataclass(frozen=True)
class ArtifactSource:
    path: Path
    original_name: str
    size_bytes: int
    sha256: str


async def get_file_source(
    session: AsyncSession,
    owner_id: UUID,
    artifact_id: UUID,
    storage_dir: Path,
) -> ArtifactSource:
    artifact = await find_owned_artifact(session, owner_id, artifact_id)
    if artifact is None:
        raise ArtifactNotFound

    root = storage_dir.resolve()
    path = (root / artifact.storage_key).resolve()

    # 最终路径必须位于存储目录内部
    if not path.is_relative_to(root) or path == root:
        raise ValueError("文件存储路径异常")

    return ArtifactSource(
        path=path,
        original_name=artifact.original_name,
        size_bytes=artifact.size_bytes,
        sha256=artifact.sha256,
    )


async def unregister_file(
    session: AsyncSession, owner_id: UUID, artifact_id: UUID, storage_dir: Path
) -> Path:
    source = await get_file_source(session, owner_id, artifact_id, storage_dir)
    artifact = await find_owned_artifact(session, owner_id, artifact_id)
    await remove_artifact(session, artifact)
    return source.path
