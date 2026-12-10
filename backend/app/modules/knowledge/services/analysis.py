from datetime import datetime, timezone
from uuid import UUID

from app.core.exception_handlers import ApiError
from app.modules.knowledge.repository import (
    find_owned_version,
)
from app.modules.knowledge.services.retrieval import search_version_vectors


def retrieval_question(question: str) -> str:
    """保留原问题的业务条件和最近追问，共用最多1000字的检索预算。"""
    if len(question) <= 1000:
        return question
    original, separator, latest = question.rpartition("\n用户追问：")
    if not separator:
        return question[:1000]
    initial = original.partition("\n用户追问：")[0][:400]
    prefix = initial + "\n最新追问："
    return prefix + latest[:1000 - len(prefix)]


async def check_analysis_sources(
    session, owner_id, dataset_id, version_ids, *, for_update=False
):
    now = datetime.now(timezone.utc)
    for identifier in version_ids:
        version = await find_owned_version(
            session, owner_id, UUID(str(identifier)), for_update=for_update
        )
        if version is None or version.trust_level not in {"reference", "authoritative"}:
            raise ApiError(409, "knowledge_unavailable", "知识版本不存在或尚未审核")
        if version.dataset_id is not None and version.dataset_id != dataset_id:
            raise ApiError(409, "knowledge_scope_mismatch", "知识不适用于当前数据集")
        if (
            version.valid_from is None
            or version.valid_from > now
            or (version.valid_until and version.valid_until <= now)
        ):
            raise ApiError(409, "knowledge_expired", "知识尚未生效或已失效")


async def analysis_evidence(
    session_factory, settings, owner_id, dataset_id, version_ids, question
):
    evidence = []
    for identifier in version_ids:
        async with session_factory() as session:
            async with session.begin():
                await check_analysis_sources(
                    session, owner_id, dataset_id, [identifier]
                )
                version = await find_owned_version(session, owner_id, UUID(identifier))
                provenance = {
                    "source_description": version.source_description,
                    "business_scope": version.business_scope,
                    "trust_level": version.trust_level,
                    "valid_from": version.valid_from.isoformat(),
                    "valid_until": version.valid_until.isoformat()
                    if version.valid_until
                    else None,
                }
            hits = await search_version_vectors(
                session, owner_id, UUID(identifier), retrieval_question(question), 5, settings
            )
            if not hits:
                raise ApiError(409, "evidence_missing", "所选知识未检索到依据")
            evidence.extend(
                {**hit.model_dump(mode="json"), "version_id": identifier, **provenance}
                for hit in hits
            )
    return evidence
