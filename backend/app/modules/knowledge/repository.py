from datetime import datetime
from hashlib import sha256
from uuid import UUID

from langchain_core.documents import Document
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.knowledge.models import (
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeEmbedding,
    KnowledgeIndexGeneration,
    KnowledgeReview,
    KnowledgeVersion,
)


async def summarize_library(session: AsyncSession, owner_id: UUID) -> dict:
    """全库真实元数据；归档资料不计入在库版本及索引覆盖率。"""
    documents = select(KnowledgeDocument.id).where(
        KnowledgeDocument.owner_id == owner_id,
        KnowledgeDocument.archived_at.is_(None),
    )
    versions = select(KnowledgeVersion.id).where(
        KnowledgeVersion.document_id.in_(documents)
    )
    counts = (
        (
            await session.execute(
                select(
                    select(func.count())
                    .select_from(KnowledgeDocument)
                    .where(KnowledgeDocument.id.in_(documents))
                    .scalar_subquery()
                    .label("documents_total"),
                    select(func.count())
                    .select_from(KnowledgeVersion)
                    .where(KnowledgeVersion.id.in_(versions))
                    .scalar_subquery()
                    .label("versions_total"),
                    select(func.count())
                    .select_from(KnowledgeChunk)
                    .where(KnowledgeChunk.version_id.in_(versions))
                    .scalar_subquery()
                    .label("chunks_total"),
                    select(func.count())
                    .select_from(KnowledgeVersion)
                    .where(
                        KnowledgeVersion.id.in_(versions),
                        KnowledgeVersion.trust_level == "unreviewed",
                    )
                    .scalar_subquery()
                    .label("needs_review_versions"),
                    select(
                        func.count(func.distinct(KnowledgeIndexGeneration.version_id))
                    )
                    .where(
                        KnowledgeIndexGeneration.version_id.in_(versions),
                        KnowledgeIndexGeneration.is_active,
                        KnowledgeIndexGeneration.status == "ready",
                    )
                    .scalar_subquery()
                    .label("indexed_versions"),
                )
            )
        )
        .mappings()
        .one()
    )
    return dict(counts)


async def insert_document(
    session: AsyncSession,
    document: KnowledgeDocument,
) -> None:
    session.add(document)
    await session.flush()


async def insert_version(
    session: AsyncSession,
    version: KnowledgeVersion,
) -> None:
    session.add(version)
    await session.flush()


async def find_owned_version(
    session: AsyncSession,
    owner_id: UUID,
    version_id: UUID,
    *,
    for_update: bool = False,
) -> KnowledgeVersion | None:
    statement = (
        select(KnowledgeVersion)
        .join(
            KnowledgeDocument,
            KnowledgeVersion.document_id == KnowledgeDocument.id,
        )
        .where(
            KnowledgeVersion.id == version_id,
            KnowledgeDocument.owner_id == owner_id,
            KnowledgeDocument.archived_at.is_(None),
        )
    )
    if for_update:
        await session.scalar(
            select(KnowledgeDocument)
            .join(KnowledgeVersion)
            .where(
                KnowledgeVersion.id == version_id,
                KnowledgeDocument.owner_id == owner_id,
                KnowledgeDocument.archived_at.is_(None),
            )
            .with_for_update(of=KnowledgeDocument)
        )
        statement = statement.with_for_update(
            of=KnowledgeVersion,
        )
    return await session.scalar(statement)


async def insert_knowledge_review(
    session: AsyncSession, review: KnowledgeReview
) -> None:
    session.add(review)
    await session.flush()


async def find_owned_document(
    session: AsyncSession,
    owner_id: UUID,
    document_id: UUID,
    *,
    for_update: bool = False,
) -> KnowledgeDocument | None:
    statement = select(KnowledgeDocument).where(
        KnowledgeDocument.id == document_id,
        KnowledgeDocument.owner_id == owner_id,
        KnowledgeDocument.archived_at.is_(None),
    )
    if for_update:
        statement = statement.with_for_update(of=KnowledgeDocument)
    return await session.scalar(statement)


async def find_latest_version_no(
    session: AsyncSession,
    document_id: UUID,
) -> int | None:
    return await session.scalar(
        select(func.max(KnowledgeVersion.version_no)).where(
            KnowledgeVersion.document_id == document_id
        )
    )


async def list_owned_versions(
    session: AsyncSession,
    owner_id: UUID,
) -> list[KnowledgeVersion]:
    statement = (
        select(KnowledgeVersion)
        .join(
            KnowledgeDocument,
            KnowledgeVersion.document_id == KnowledgeDocument.id,
        )
        .where(
            KnowledgeDocument.owner_id == owner_id,
            KnowledgeDocument.archived_at.is_(None),
        )
    )
    return list((await session.scalars(statement)).all())


async def list_documents_page(
    session: AsyncSession,
    owner_id: UUID,
    page: int,
    page_size: int,
    q: str = "",
    archived: bool = False,
) -> tuple[list[KnowledgeDocument], int]:
    conditions = [
        KnowledgeDocument.owner_id == owner_id,
        KnowledgeDocument.archived_at.is_not(None)
        if archived
        else KnowledgeDocument.archived_at.is_(None),
    ]
    if q:
        conditions.append(KnowledgeDocument.title.icontains(q, autoescape=True))
    total = await session.scalar(
        select(func.count()).select_from(KnowledgeDocument).where(*conditions)
    )
    statement = (
        select(KnowledgeDocument)
        .where(*conditions)
        .order_by(KnowledgeDocument.created_at.desc(), KnowledgeDocument.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    items = list((await session.scalars(statement)).all())
    return items, total or 0


async def list_versions_by_document_ids(
    session: AsyncSession,
    document_ids: list[UUID],
) -> list[KnowledgeVersion]:
    if not document_ids:
        return []
    statement = (
        select(KnowledgeVersion)
        .where(KnowledgeVersion.document_id.in_(document_ids))
        .order_by(KnowledgeVersion.version_no)
    )
    return list((await session.scalars(statement)).all())


async def find_building_generation(
    session: AsyncSession,
    version_id: UUID,
) -> KnowledgeIndexGeneration | None:
    return await session.scalar(
        select(KnowledgeIndexGeneration)
        .where(
            KnowledgeIndexGeneration.version_id == version_id,
            KnowledgeIndexGeneration.status == "building",
        )
        .limit(1)
    )


async def insert_index_generation(
    session: AsyncSession,
    generation: KnowledgeIndexGeneration,
) -> None:
    session.add(generation)
    await session.flush()


async def find_index_generation(
    session: AsyncSession, version_id: UUID, generation_id: UUID
) -> KnowledgeIndexGeneration | None:
    statement = (
        select(KnowledgeIndexGeneration)
        .where(
            KnowledgeIndexGeneration.id == generation_id,
            KnowledgeIndexGeneration.version_id == version_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return await session.scalar(statement)


async def list_embedding_chunk_ids(
    session: AsyncSession,
    generation_id: UUID,
) -> list[UUID]:
    return list(
        await session.scalars(
            select(KnowledgeEmbedding.chunk_id).where(
                KnowledgeEmbedding.generation_id == generation_id,
            )
        )
    )


async def deactivate_index(
    session: AsyncSession,
    version_id: UUID,
) -> None:
    await session.execute(
        update(KnowledgeIndexGeneration)
        .where(
            KnowledgeIndexGeneration.version_id == version_id,
            KnowledgeIndexGeneration.is_active.is_(True),
        )
        .values(is_active=False)
    )


async def find_active_generation(
    session: AsyncSession, version_id: UUID
) -> KnowledgeIndexGeneration | None:
    statement = select(KnowledgeIndexGeneration).where(
        KnowledgeIndexGeneration.version_id == version_id,
        KnowledgeIndexGeneration.status == "ready",
        KnowledgeIndexGeneration.is_active.is_(True),
    )
    return await session.scalar(statement)


async def find_stale_building_generations(
    session: AsyncSession,
    stale_before: datetime,
) -> list[KnowledgeIndexGeneration]:
    return list(
        await session.scalars(
            select(KnowledgeIndexGeneration).where(
                KnowledgeIndexGeneration.status == "building",
                KnowledgeIndexGeneration.created_at < stale_before,
            )
        )
    )


async def active_generations_by_versions(
    session: AsyncSession,
    version_ids: list[UUID],
) -> dict[UUID, KnowledgeIndexGeneration]:
    if not version_ids:
        return {}
    rows = (
        await session.scalars(
            select(KnowledgeIndexGeneration).where(
                KnowledgeIndexGeneration.version_id.in_(version_ids),
                KnowledgeIndexGeneration.status == "ready",
                KnowledgeIndexGeneration.is_active.is_(True),
            )
        )
    ).all()
    return {generation.version_id: generation for generation in rows}


async def insert_chunks(
    session: AsyncSession,
    version_id: UUID,
    documents: list[Document],
) -> int:
    chunks: list[KnowledgeChunk] = []

    for index, document in enumerate(documents):
        chunk = KnowledgeChunk(
            version_id=version_id,
            chunk_index=index,
            content=document.page_content,
            headings={
                key: value
                for key, value in document.metadata.items()
                if key in {"h1", "h2", "h3"}
            },
            content_hash=sha256(document.page_content.encode("utf-8")).hexdigest(),
        )
        chunks.append(chunk)

    session.add_all(chunks)
    await session.flush()

    return len(chunks)


async def list_chunks(
    session: AsyncSession,
    version_id: UUID,
    page: int,
    page_size: int,
) -> tuple[list[KnowledgeChunk], int]:
    total = await session.scalar(
        select(func.count())
        .select_from(KnowledgeChunk)
        .where(KnowledgeChunk.version_id == version_id)
    )

    statement = (
        select(KnowledgeChunk)
        .where(KnowledgeChunk.version_id == version_id)
        .order_by(KnowledgeChunk.chunk_index)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    items = list((await session.scalars(statement)).all())

    return items, total or 0


async def list_generation_chunks(
    session: AsyncSession,
    owner_id: UUID,
    version_id: UUID,
    generation_id: UUID,
    query_vector: list[float],
) -> list[tuple[KnowledgeChunk, float]]:
    """同一已授权激活代次的语料和距离，供有界检索对照复用查询向量。"""
    distance = KnowledgeEmbedding.embedding.cosine_distance(query_vector)
    rows = await session.execute(
        select(KnowledgeChunk, distance)
        .select_from(KnowledgeEmbedding)
        .join(KnowledgeChunk, KnowledgeChunk.id == KnowledgeEmbedding.chunk_id)
        .join(
            KnowledgeIndexGeneration,
            KnowledgeIndexGeneration.id == KnowledgeEmbedding.generation_id,
        )
        .join(KnowledgeVersion, KnowledgeVersion.id == KnowledgeChunk.version_id)
        .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeVersion.document_id)
        .where(
            KnowledgeDocument.owner_id == owner_id,
            KnowledgeDocument.archived_at.is_(None),
            KnowledgeVersion.id == version_id,
            KnowledgeIndexGeneration.version_id == version_id,
            KnowledgeIndexGeneration.id == generation_id,
            KnowledgeIndexGeneration.status == "ready",
            KnowledgeIndexGeneration.is_active.is_(True),
        )
        .order_by(KnowledgeChunk.chunk_index)
        .limit(1001)
    )
    return [(chunk, float(value)) for chunk, value in rows]


async def search_chunks(
    session: AsyncSession,
    owner_id: UUID,
    version_id: UUID,
    keyword: str,
    limit: int,
) -> list[KnowledgeChunk]:
    statement = (
        select(KnowledgeChunk)
        .join(
            KnowledgeVersion,
            KnowledgeChunk.version_id == KnowledgeVersion.id,
        )
        .join(
            KnowledgeDocument,
            KnowledgeVersion.document_id == KnowledgeDocument.id,
        )
        .where(
            KnowledgeDocument.owner_id == owner_id,
            KnowledgeVersion.id == version_id,
            KnowledgeChunk.content.icontains(
                keyword,
                autoescape=True,
            ),
        )
        .order_by(KnowledgeChunk.chunk_index)
        .limit(limit)
    )

    return list((await session.scalars(statement)).all())


async def count_chunks_by_versions(
    session: AsyncSession,
    version_ids: list[UUID],
) -> dict[UUID, int]:
    if not version_ids:
        return {}
    rows = (
        await session.execute(
            select(KnowledgeChunk.version_id, func.count())
            .where(KnowledgeChunk.version_id.in_(version_ids))
            .group_by(KnowledgeChunk.version_id)
        )
    ).all()
    return {version_id: count for version_id, count in rows}
