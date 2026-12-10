import asyncio
import math
import re
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.modules.datasets.service import require_owned_dataset
from app.modules.knowledge.models import KnowledgeVersion
from app.modules.knowledge.repository import (
    find_active_generation,
    find_index_generation,
    find_owned_version,
    list_generation_chunks,
    list_owned_versions,
)
from app.modules.knowledge.schemas import (
    BusinessEvidenceResult,
    ChunkOutput,
    EvidenceCandidate,
    EvidenceQuery,
    KnowledgeAnswer,
    KnowledgeEvidence,
    VectorSearchHit,
)
from app.modules.rag import embeddings
from app.modules.rag.chat import generate_answer_text
from app.modules.rag.errors import KnowledgeIndexRejected
from app.modules.rag.ranking import compare_rankings
from app.modules.rag.vector_store import search_vector_chunks


async def compare_versions_retrievals(
    session: AsyncSession, owner_id: UUID, version_ids: list[UUID], question: str,
    query_vector: list[float], settings: Settings, *, limit: int = 5,
    candidate_limit: int = 20,
) -> dict | None:
    """复用一次外部query embedding比较三种排序；不调用模型或读取评测标准。"""
    if not 1 <= len(version_ids) <= 30:
        raise ValueError("检索对照需要1至30个知识版本")
    if (len(query_vector) != settings.bailian_embedding_dimensions
        or not all(math.isfinite(value) for value in query_vector)):
        raise ValueError("查询向量维度不匹配或包含非有限数值")
    documents, generation_ids = [], {}
    expected = {"model": settings.bailian_embedding_model, "dimensions": 1024,
                "input_format": "chunk-content-v1"}
    async with session.begin():
        for version_id in sorted(set(version_ids), key=str):
            if await find_owned_version(session, owner_id, version_id, for_update=True) is None:
                return None
            generation = await find_active_generation(session, version_id)
            if generation is None:
                raise KnowledgeIndexRejected("请先构建并激活索引")
            generation = await find_index_generation(session, version_id, generation.id)
            if (generation is None or generation.status != "ready" or not generation.is_active
                or generation.provider != "bailian" or generation.config_snapshot != expected
                or generation.embedding_model != settings.bailian_embedding_model
                or generation.dimensions != settings.bailian_embedding_dimensions):
                raise KnowledgeIndexRejected("当前查询向量与激活索引不一致")
            rows = await list_generation_chunks(session, owner_id, version_id, generation.id, query_vector)
            if len(documents) + len(rows) > 1000:
                raise KnowledgeIndexRejected("检索对照最多支持1000个片段")
            documents.extend({"id": str(chunk.id), "content": chunk.content, "distance": distance}
                             for chunk, distance in rows)
            generation_ids[str(version_id)] = str(generation.id)
        result = await asyncio.to_thread(compare_rankings, question, documents,
                                        limit=limit, candidate_limit=candidate_limit)
        return {**result, "generation_ids": generation_ids, "corpus_count": len(documents),
                "candidate_limit": candidate_limit, "limit": limit}


async def search_version_vectors(
    session: AsyncSession,
    owner_id: UUID,
    version_id: UUID,
    question: str,
    limit: int,
    settings: Settings,
) -> list[VectorSearchHit] | None:
    search_settings = settings.model_copy(deep=True)

    # 先检查权限和索引，再调用付费接口
    async with session.begin():
        if await find_owned_version(session, owner_id, version_id) is None:
            return None

        generation = await find_active_generation(session, version_id)
        if generation is None:
            raise KnowledgeIndexRejected("请先构建并激活索引")

        expected_config = {
            "model": search_settings.bailian_embedding_model,
            "dimensions": 1024,
            "input_format": "chunk-content-v1",
        }
        if (
            generation.provider != "bailian"
            or generation.embedding_model != search_settings.bailian_embedding_model
            or generation.dimensions != search_settings.bailian_embedding_dimensions
            or generation.config_snapshot != expected_config
        ):
            raise KnowledgeIndexRejected("当前模型与索引不一致，请重新构建索引")

        generation_id = generation.id

    # 数据库事务外，把问题转换成同一模型的向量
    vectors = await embeddings.embed_texts(search_settings, [question])

    async with session.begin():
        # 调用模型期间索引可能被切换，不能继续使用旧代次
        generation = await find_index_generation(session, version_id, generation_id)
        if (
            generation is None
            or generation.status != "ready"
            or not generation.is_active
        ):
            raise KnowledgeIndexRejected("索引已经切换，请重新检索")

        rows = await search_vector_chunks(
            session, owner_id, version_id, generation_id, vectors[0], limit
        )
        return [
            VectorSearchHit(
                **ChunkOutput.model_validate(chunk).model_dump(),
                generation_id=generation_id,
                distance=distance,
            )
            for chunk, distance in rows
        ]


def is_version_applicable(version: KnowledgeVersion, data: EvidenceQuery) -> bool:
    # 未审核资料不进入正式证据候选
    if version.trust_level not in {"reference", "authoritative"}:
        return False

    if not version.source_description or not version.source_description.strip():
        return False

    if version.business_scope != data.business_scope:
        return False

    # 未绑定数据集的知识可通用；已绑定的必须匹配
    if version.dataset_id is not None and version.dataset_id != data.dataset_id:
        return False

    # 有效区间：[开始时间，结束时间)
    if version.valid_from is None or data.as_of < version.valid_from:
        return False

    return version.valid_until is None or data.as_of < version.valid_until


async def retrieve_version_evidence(
    session: AsyncSession,
    owner_id: UUID,
    version_id: UUID,
    data: EvidenceQuery,
    settings: Settings,
) -> list[KnowledgeEvidence] | None:
    # 先检查适用条件，不符合就不调用百炼
    async with session.begin():
        version = await find_owned_version(session, owner_id, version_id)
        if version is None:
            return None

        await session.refresh(version)
        if data.dataset_id is not None:
            await require_owned_dataset(session, owner_id, data.dataset_id)

        if not is_version_applicable(version, data):
            return []

    hits = await search_version_vectors(
        session, owner_id, version_id, data.question, data.limit, settings
    )
    if hits is None:
        return None

    # 返回前再次检查，防止外部调用期间规则改变
    async with session.begin():
        if data.dataset_id is not None:
            await require_owned_dataset(session, owner_id, data.dataset_id)

        version = await find_owned_version(
            session, owner_id, version_id, for_update=True
        )
        if version is None:
            return None

        await session.refresh(version)
        if not is_version_applicable(version, data) or not hits:
            return []

        generation = await find_index_generation(
            session, version_id, hits[0].generation_id
        )
        if (
            generation is None
            or generation.status != "ready"
            or not generation.is_active
        ):
            raise KnowledgeIndexRejected("索引已经切换，请重新检索")

        return [
            KnowledgeEvidence(
                **hit.model_dump(),
                document_id=version.document_id,
                version_id=version.id,
                source_description=version.source_description,
                business_scope=version.business_scope,
                dataset_id=version.dataset_id,
                trust_level=version.trust_level,
                valid_from=version.valid_from,
                valid_until=version.valid_until,
            )
            for hit in hits
        ]


async def retrieve_business_evidence(
    session: AsyncSession,
    owner_id: UUID,
    data: EvidenceQuery,
    settings: Settings,
) -> BusinessEvidenceResult:
    search_settings = settings.model_copy(deep=True)

    # 第一步只取适用版本的 id，事务外不保留 ORM 对象
    async with session.begin():
        if data.dataset_id is not None:
            await require_owned_dataset(session, owner_id, data.dataset_id)
        versions = await list_owned_versions(session, owner_id)
        applicable_ids = [
            version.id for version in versions if is_version_applicable(version, data)
        ]

    if not applicable_ids:
        return BusinessEvidenceResult(
            status="insufficient",
            candidates=[],
            note="没有适用该业务范围与时间的已审核资料",
        )

    # 问题只向量化一次，跨版本共用
    vectors = await embeddings.embed_texts(search_settings, [data.question])
    query_vector = vectors[0]

    expected_config = {
        "model": search_settings.bailian_embedding_model,
        "dimensions": 1024,
        "input_format": "chunk-content-v1",
    }

    candidates: list[EvidenceCandidate] = []
    for version_id in applicable_ids:
        async with session.begin():
            # 事务内重新读取并复核，防止外部调用期间状态改变
            version = await find_owned_version(session, owner_id, version_id)
            if version is None:
                continue
            await session.refresh(version)
            if not is_version_applicable(version, data):
                continue

            generation = await find_active_generation(session, version_id)
            if generation is None:
                continue

            # 不同模型配置的版本不混用向量空间
            if (
                generation.provider != "bailian"
                or generation.embedding_model != search_settings.bailian_embedding_model
                or generation.dimensions != search_settings.bailian_embedding_dimensions
                or generation.config_snapshot != expected_config
            ):
                continue

            rows = await search_vector_chunks(
                session, owner_id, version_id, generation.id, query_vector, data.limit
            )

            if not rows:
                continue

            candidate = EvidenceCandidate(
                version_id=version.id,
                document_id=version.document_id,
                source_description=version.source_description or "",
                business_scope=version.business_scope or "",
                trust_level=version.trust_level,
                generation_id=generation.id,
                hits=[
                    KnowledgeEvidence(
                        **ChunkOutput.model_validate(chunk).model_dump(),
                        generation_id=generation.id,
                        distance=distance,
                        document_id=version.document_id,
                        version_id=version.id,
                        source_description=version.source_description or "",
                        business_scope=version.business_scope or "",
                        dataset_id=version.dataset_id,
                        trust_level=version.trust_level,
                        valid_from=version.valid_from,
                        valid_until=version.valid_until,
                    )
                    for chunk, distance in rows
                ],
            )

        candidates.append(candidate)

    if not candidates:
        return BusinessEvidenceResult(
            status="insufficient",
            candidates=[],
            note="资料中未找到与该问题相关的依据",
        )

    if len(candidates) > 1:
        return BusinessEvidenceResult(
            status="multiple_sources",
            candidates=candidates,
            note="同一问题命中多个来源，口径可能不一致，请确认后使用",
        )

    return BusinessEvidenceResult(
        status="sufficient",
        candidates=candidates,
    )


async def answer_question(
    session: AsyncSession,
    owner_id: UUID,
    version_id: UUID,
    data: EvidenceQuery,
    settings: Settings,
) -> KnowledgeAnswer | None:
    answer_settings = settings.model_copy(deep=True)

    # 先取证据；没有证据不调用聊天模型，直接说明无法回答
    hits = await retrieve_version_evidence(
        session, owner_id, version_id, data, answer_settings
    )
    if hits is None:
        return None

    if not hits:
        return KnowledgeAnswer(
            answer="当前可用资料中没有与该问题相关的依据，无法给出可靠回答。",
            insufficient=True,
            citations=[],
        )

    async with asyncio.timeout(90):
        text = await generate_answer_text(
            answer_settings,
            data.question,
            [hit.content for hit in hits],
        )

    # 模型请求期间不持锁；返回前重新确认资料和索引，过期结果不对外发布。
    async with session.begin():
        if data.dataset_id is not None:
            await require_owned_dataset(session, owner_id, data.dataset_id)
        version = await find_owned_version(
            session, owner_id, version_id, for_update=True
        )
        if version is None:
            return None
        await session.refresh(version)
        if not is_version_applicable(version, data):
            return KnowledgeAnswer(
                answer="回答生成期间资料适用状态已变化，请重新确认可用依据。",
                insufficient=True,
                citations=[],
            )
        generation = await find_index_generation(
            session, version_id, hits[0].generation_id
        )
        if generation is None or generation.status != "ready" or not generation.is_active:
            raise KnowledgeIndexRejected("索引已经切换，请重新提问")

    references = re.findall(r"\[(-?[0-9]+)\]", text)
    allowed_references = {str(index) for index in range(1, len(hits) + 1)}
    if not references or not set(references) <= allowed_references:
        return KnowledgeAnswer(
            answer="回答未提供有效的资料引用，暂不能作为有依据的答案，请调整问题后重试。",
            insufficient=True,
            citations=[],
        )

    return KnowledgeAnswer(
        answer=text,
        insufficient=False,
        citations=hits,
    )
