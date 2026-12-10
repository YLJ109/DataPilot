"""向量写入与相似度查询；片段及索引生命周期由 knowledge 管理。"""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.knowledge.models import (
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeEmbedding,
    KnowledgeIndexGeneration,
    KnowledgeVersion,
)


async def insert_embeddings(
    session: AsyncSession,
    generation_id: UUID,
    chunk_ids: list[UUID],
    vectors: list[list[float]],
) -> int:
    rows = [
        KnowledgeEmbedding(
            generation_id=generation_id,
            chunk_id=chunk_id,
            embedding=vector,
        )
        # 严格配对，数量不一致直接报错
        for chunk_id, vector in zip(chunk_ids, vectors, strict=True)
    ]

    session.add_all(rows)
    await session.flush()

    return len(rows)



async def search_vector_chunks(
    session: AsyncSession,
    owner_id: UUID,
    version_id: UUID,
    generation_id: UUID,
    query_vector: list[float],
    limit: int,
) -> list[tuple[KnowledgeChunk, float]]:
    distance = KnowledgeEmbedding.embedding.cosine_distance(query_vector)

    statement = (
        select(KnowledgeChunk, distance.label("distance"))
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
            KnowledgeVersion.id == version_id,
            KnowledgeIndexGeneration.version_id == KnowledgeVersion.id,
            KnowledgeIndexGeneration.id == generation_id,
            KnowledgeIndexGeneration.status == "ready",
            KnowledgeIndexGeneration.is_active.is_(True),
        )
        .order_by(distance, KnowledgeChunk.chunk_index)
        .limit(limit)
    )

    rows = (await session.execute(statement)).all()
    return [(chunk, float(value)) for chunk, value in rows]

