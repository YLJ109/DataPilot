import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.modules.knowledge.models import KnowledgeIndexGeneration
from app.modules.knowledge.repository import (
    active_generations_by_versions,
    deactivate_index,
    find_building_generation,
    find_index_generation,
    find_owned_version,
    find_stale_building_generations,
    insert_index_generation,
    list_chunks,
    list_embedding_chunk_ids,
)
from app.modules.knowledge.schemas import ChunkOutput, IndexStatusOutput
from app.modules.rag import embeddings
from app.modules.rag.errors import KnowledgeIndexRejected
from app.modules.rag.vector_store import insert_embeddings

logger = logging.getLogger(__name__)


async def read_active_index_states(
    session: AsyncSession, version_ids: list[UUID]
) -> dict[UUID, str]:
    """给资料列表提供索引摘要，不向调用方暴露 RAG 的 ORM 对象。"""
    generations = await active_generations_by_versions(session, version_ids)
    return {
        version_id: generation.status for version_id, generation in generations.items()
    }


async def prepare_index_build(
    session: AsyncSession,
    owner_id: UUID,
    version_id: UUID,
    settings: Settings,
) -> tuple[UUID, list[ChunkOutput]]:
    if settings.bailian_embedding_dimensions != 1024:
        raise KnowledgeIndexRejected("当前向量表只支持 1024 维")

    async with session.begin():
        # 锁定该版本，避免同时创建两个构建任务
        version = await find_owned_version(
            session,
            owner_id,
            version_id,
            for_update=True,
        )
        if version is None:
            raise KnowledgeIndexRejected("知识版本不存在")

        if await find_building_generation(session, version_id):
            raise KnowledgeIndexRejected("该版本正在构建索引")

        chunks, total = await list_chunks(
            session,
            version_id,
            page=1,
            page_size=1000,
        )
        if total == 0:
            raise KnowledgeIndexRejected("没有可以向量化的片段")
        if total > 1000:
            raise KnowledgeIndexRejected("当前单次构建最多支持 1000 个片段")

        # 顺序由 repository 保证，摘要绑定片段身份及实际内容
        chunk_outputs = [ChunkOutput.model_validate(chunk) for chunk in chunks]
        input_hash = calculate_input_hash(chunk_outputs)

        generation = KnowledgeIndexGeneration(
            version_id=version_id,
            provider="bailian",
            embedding_model=settings.bailian_embedding_model,
            dimensions=1024,
            config_snapshot={
                "model": settings.bailian_embedding_model,
                "dimensions": 1024,
                "input_format": "chunk-content-v1",
            },
            input_hash=input_hash,
            expected_chunk_count=total,
            status="building",
            is_active=False,
        )
        await insert_index_generation(session, generation)

        result = (
            generation.id,
            chunk_outputs,
        )

    return result


def calculate_input_hash(chunks: list[ChunkOutput]) -> str:
    manifest = [
        {
            "id": str(chunk.id),
            "position": chunk.chunk_index,
            "hash": sha256(chunk.content.encode("utf-8")).hexdigest(),
        }
        for chunk in chunks
    ]

    return sha256(
        json.dumps(
            manifest,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


async def save_index_vectors(
    session: AsyncSession,
    owner_id: UUID,
    version_id: UUID,
    generation_id: UUID,
    chunks: list[ChunkOutput],
    vectors: list[list[float]],
    settings: Settings,
) -> None:
    async with session.begin():
        # 检查归属，并锁住版本
        version = await find_owned_version(
            session,
            owner_id,
            version_id,
            for_update=True,
        )
        if version is None:
            raise KnowledgeIndexRejected("知识版本不存在")

        generation = await find_index_generation(
            session,
            version_id,
            generation_id,
        )
        if generation is None or generation.status != "building":
            raise KnowledgeIndexRejected("索引代次不处于构建状态")

        # 防止使用不同模型生成的向量
        expected_config = {
            "model": settings.bailian_embedding_model,
            "dimensions": 1024,
            "input_format": "chunk-content-v1",
        }
        if (
            generation.provider != "bailian"
            or generation.embedding_model != settings.bailian_embedding_model
            or generation.dimensions != settings.bailian_embedding_dimensions
            or generation.config_snapshot != expected_config
        ):
            raise KnowledgeIndexRejected("向量模型配置发生变化")

        items, total = await list_chunks(
            session,
            version_id,
            page=1,
            page_size=1000,
        )
        current = [ChunkOutput.model_validate(item) for item in items]

        # 对比调用模型时的快照、数据库现状和最初的摘要
        if (
            current != chunks
            or total != generation.expected_chunk_count
            or len(vectors) != total
            or calculate_input_hash(chunks) != generation.input_hash
        ):
            raise KnowledgeIndexRejected("片段发生变化或向量数量不正确")

        await insert_embeddings(
            session,
            generation_id,
            [chunk.id for chunk in chunks],
            vectors,
        )

        # 与向量一起提交；任何一步失败，整个事务回滚
        generation.status = "ready"
        generation.error_code = None
        await session.flush()


async def activate_index(
    session: AsyncSession,
    owner_id: UUID,
    version_id: UUID,
    generation_id: UUID,
) -> None:
    async with session.begin():
        # 同一版本的切换按顺序执行
        version = await find_owned_version(
            session,
            owner_id,
            version_id,
            for_update=True,
        )
        if version is None:
            raise KnowledgeIndexRejected("知识版本不存在")

        generation = await find_index_generation(
            session,
            version_id,
            generation_id,
        )
        if generation is None or generation.status != "ready":
            raise KnowledgeIndexRejected("索引尚未准备完成")

        items, total = await list_chunks(
            session,
            version_id,
            page=1,
            page_size=1000,
        )
        chunks = [ChunkOutput.model_validate(item) for item in items]

        saved_ids = await list_embedding_chunk_ids(
            session,
            generation_id,
        )

        # 确认片段未变，每个片段都已保存向量
        if (
            total != generation.expected_chunk_count
            or len(chunks) != total
            or calculate_input_hash(chunks) != generation.input_hash
            or set(saved_ids) != {chunk.id for chunk in chunks}
        ):
            raise KnowledgeIndexRejected("索引内容不完整或已经过期")

        if generation.is_active:
            return  # 重复激活同一代次，不再修改

        # 先执行停用，避免触发“一个版本只有一个活跃索引”的约束
        await deactivate_index(session, version_id)

        generation.is_active = True
        await session.flush()


async def mark_index_failed(
    session: AsyncSession,
    owner_id: UUID,
    version_id: UUID,
    generation_id: UUID,
    error_code: str,
) -> None:
    async with session.begin():
        version = await find_owned_version(
            session,
            owner_id,
            version_id,
            for_update=True,
        )
        if version is None:
            return

        generation = await find_index_generation(
            session,
            version_id,
            generation_id,
        )

        # 只修改尚未完成的构建，避免误伤已提交的索引
        if generation is not None and generation.status == "building":
            generation.status = "failed"
            generation.error_code = error_code
            await session.flush()


async def build_index(
    session: AsyncSession,
    owner_id: UUID,
    version_id: UUID,
    settings: Settings,
) -> UUID:
    # 先清理被强杀遗留的 building 代次，避免永久卡住
    await recover_stale_builds(session, settings.index_build_stale_seconds)

    # 固定本次配置，提前检查 Key；这里不会请求百炼
    build_settings = settings.model_copy(deep=True)
    embeddings.create_embeddings(build_settings)

    generation_id, chunks = await prepare_index_build(
        session,
        owner_id,
        version_id,
        build_settings,
    )

    error_code = "embedding_failed"

    try:
        # 等待百炼期间，不持有数据库事务
        vectors = await embeddings.embed_texts(
            build_settings,
            [chunk.content for chunk in chunks],
        )

        error_code = "vector_save_failed"
        await save_index_vectors(
            session,
            owner_id,
            version_id,
            generation_id,
            chunks,
            vectors,
            build_settings,
        )

        error_code = "activation_failed"
        await activate_index(
            session,
            owner_id,
            version_id,
            generation_id,
        )

    except Exception, asyncio.CancelledError:
        try:
            await session.rollback()
            await mark_index_failed(
                session,
                owner_id,
                version_id,
                generation_id,
                error_code,
            )
        except Exception:
            # 不记录原文、Key 或供应商响应
            logger.error("索引失败状态未能写入，需要检查构建记录")

        raise  # 保留原异常，交给接口层处理

    return generation_id


async def read_index_status(
    session: AsyncSession, owner_id: UUID, version_id: UUID, generation_id: UUID
) -> IndexStatusOutput | None:
    async with session.begin():
        # 先检查归属，其他人的记录与不存在的记录统一处理
        if await find_owned_version(session, owner_id, version_id) is None:
            return None

        generation = await find_index_generation(session, version_id, generation_id)
        if generation is None:
            return None

        saved_ids = await list_embedding_chunk_ids(session, generation_id)
        return IndexStatusOutput(
            generation_id=generation.id,
            status=generation.status,
            is_active=generation.is_active,
            expected_chunk_count=generation.expected_chunk_count,
            saved_vector_count=len(saved_ids),
            error_code=generation.error_code,
        )


async def recover_stale_builds(
    session: AsyncSession,
    stale_seconds: int,
) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=stale_seconds)
    async with session.begin():
        stale = await find_stale_building_generations(session, cutoff)
        for generation in stale:
            # 只改未完成代次；已 ready/failed 的不动
            generation.status = "failed"
            generation.error_code = "index_build_stale"
        await session.flush()
        return len(stale)
