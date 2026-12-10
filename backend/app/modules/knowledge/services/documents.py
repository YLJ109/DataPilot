from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.artifacts.service import StoredFile, register_file
from app.modules.datasets.service import require_owned_dataset
from app.modules.knowledge.models import KnowledgeDocument, KnowledgeVersion
from app.modules.knowledge.repository import (
    count_chunks_by_versions,
    deactivate_index,
    find_latest_version_no,
    find_owned_document,
    find_owned_version,
    insert_document,
    insert_version,
    list_chunks,
    list_documents_page,
    list_versions_by_document_ids,
    search_chunks,
)
from app.modules.knowledge.schemas import (
    ChunkOutput,
    ChunkPage,
    KnowledgeDocumentList,
    KnowledgeDocumentSummary,
    KnowledgeImport,
    KnowledgeVersionSummary,
    NewVersionImport,
)
from app.modules.knowledge.services.indexing import read_active_index_states


async def archive_document(session, owner_id, document_id, archived):
    from app.core.exception_handlers import ApiError

    async with session.begin():
        document = await session.scalar(
            select(KnowledgeDocument)
            .where(
                KnowledgeDocument.id == document_id,
                KnowledgeDocument.owner_id == owner_id,
            )
            .with_for_update()
        )
        if document is None:
            raise ApiError(404, "knowledge_document_not_found", "知识文档不存在")
        if bool(document.archived_at) == archived:
            return
        versions = await session.scalars(
            select(KnowledgeVersion)
            .where(
                KnowledgeVersion.document_id == document_id,
            )
            .order_by(KnowledgeVersion.id)
            .with_for_update()
        )
        for version in versions:
            await deactivate_index(session, version.id)
        document.archived_at = datetime.now(timezone.utc) if archived else None


async def rename_document(session, owner_id, document_id, title):
    from app.core.exception_handlers import ApiError

    async with session.begin():
        document = await find_owned_document(
            session, owner_id, document_id, for_update=True
        )
        if document is None:
            raise ApiError(404, "knowledge_document_not_found", "知识文档不存在")
        document.title = title


async def read_version_chunks(
    session: AsyncSession,
    owner_id: UUID,
    version_id: UUID,
    page: int,
    page_size: int,
) -> ChunkPage | None:
    async with session.begin():
        version = await find_owned_version(session, owner_id, version_id)

        if version is None:
            return None

        items, total = await list_chunks(
            session,
            version_id,
            page,
            page_size,
        )

        return ChunkPage(
            version_id=version.id,
            items=[ChunkOutput.model_validate(item) for item in items],
            total=total,
            page=page,
            page_size=page_size,
        )


async def search_version_chunks(
    session: AsyncSession,
    owner_id: UUID,
    version_id: UUID,
    keyword: str,
    limit: int,
) -> list[ChunkOutput] | None:
    async with session.begin():
        version = await find_owned_version(
            session,
            owner_id,
            version_id,
        )

        if version is None:
            return None

        chunks = await search_chunks(
            session,
            owner_id,
            version_id,
            keyword,
            limit,
        )

        return [ChunkOutput.model_validate(chunk) for chunk in chunks]


async def read_owned_document(
    session: AsyncSession, owner_id: UUID, document_id: UUID
) -> bool:
    async with session.begin():
        return await find_owned_document(session, owner_id, document_id) is not None


async def list_knowledge_documents(
    session: AsyncSession,
    owner_id: UUID,
    page: int,
    page_size: int,
    q: str = "",
    archived: bool = False,
) -> KnowledgeDocumentList:
    async with session.begin():
        documents, total = await list_documents_page(
            session, owner_id, page, page_size, q, archived
        )
        document_ids = [document.id for document in documents]
        versions = await list_versions_by_document_ids(session, document_ids)
        version_ids = [version.id for version in versions]
        chunk_counts = await count_chunks_by_versions(session, version_ids)
        active = await read_active_index_states(session, version_ids)

        by_document: dict[UUID, list[KnowledgeVersionSummary]] = {}
        for version in versions:
            index_status = active.get(version.id)
            by_document.setdefault(version.document_id, []).append(
                KnowledgeVersionSummary(
                    id=version.id,
                    version_no=version.version_no,
                    trust_level=version.trust_level,
                    business_scope=version.business_scope,
                    source_description=version.source_description,
                    dataset_id=version.dataset_id,
                    valid_from=version.valid_from,
                    valid_until=version.valid_until,
                    chunk_count=chunk_counts.get(version.id, 0),
                    index_status=index_status,
                    is_active=index_status is not None,
                    created_at=version.created_at,
                )
            )

        items = [
            KnowledgeDocumentSummary(
                id=document.id,
                title=document.title,
                created_at=document.created_at,
                versions=by_document.get(document.id, []),
            )
            for document in documents
        ]

    return KnowledgeDocumentList(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
    )


async def register_document_version(
    session: AsyncSession,
    owner_id: UUID,
    data: KnowledgeImport | NewVersionImport,
    stored: StoredFile,
    *,
    document_id: UUID | None = None,
) -> KnowledgeVersion | None:
    """登记业务元数据；由 RAG 导入流程统一提交，确保片段与版本同事务。"""
    if document_id is not None:
        if (
            await find_owned_document(session, owner_id, document_id, for_update=True)
            is None
        ):
            return None
    if data.dataset_id is not None:
        await require_owned_dataset(session, owner_id, data.dataset_id)
    artifact_id = await register_file(session, owner_id, stored)
    if document_id is None:
        if not isinstance(data, KnowledgeImport):
            raise ValueError("新文档需要标题")
        document = KnowledgeDocument(owner_id=owner_id, title=data.title)
        await insert_document(session, document)
        document_id = document.id
        version_no = 1
    else:
        version_no = (await find_latest_version_no(session, document_id) or 0) + 1
    version = KnowledgeVersion(
        document_id=document_id,
        artifact_id=artifact_id,
        version_no=version_no,
        source_description=data.source_description,
        business_scope=data.business_scope,
        dataset_id=data.dataset_id,
        valid_from=data.valid_from,
        valid_until=data.valid_until,
        trust_level="unreviewed",
    )
    await insert_version(session, version)
    return version
