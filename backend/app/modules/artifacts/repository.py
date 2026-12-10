from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.artifacts.models import Artifact


async def insert_artifact(session: AsyncSession, artifact: Artifact) -> None:
    session.add(artifact)
    await session.flush()


async def find_owned_artifact(
    session: AsyncSession,
    owner_id: UUID,
    artifact_id: UUID,
) -> Artifact | None:
    return await session.scalar(
        select(Artifact).where(
            Artifact.id == artifact_id,
            Artifact.owner_id == owner_id,
        )
    )


async def lock_owner_storage(session: AsyncSession, owner_id: UUID) -> None:
    await session.execute(
        select(
            func.pg_advisory_xact_lock(
                func.hashtextextended(f"datapilot:storage:{owner_id}", 0)
            )
        )
    )


async def storage_usage(session: AsyncSession, owner_id: UUID) -> tuple[int, int]:
    row = (
        await session.execute(
            select(func.count(), func.coalesce(func.sum(Artifact.size_bytes), 0)).where(
                Artifact.owner_id == owner_id
            )
        )
    ).one()
    return row[0], row[1]


async def remove_artifact(session: AsyncSession, artifact: Artifact) -> None:
    await session.delete(artifact)
    await session.flush()


async def registered_storage_keys(session: AsyncSession, keys: list[str]) -> set[str]:
    if not keys:
        return set()
    return set(
        (
            await session.scalars(
                select(Artifact.storage_key).where(Artifact.storage_key.in_(keys))
            )
        ).all()
    )
