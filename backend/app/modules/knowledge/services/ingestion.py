"""知识资料导入：校验片段，登记版本，在同一事务内保存文本。"""

from uuid import UUID

from langchain_core.documents import Document
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.artifacts.service import StoredFile
from app.modules.knowledge.repository import (
    insert_chunks,
)
from app.modules.knowledge.schemas import KnowledgeImport, NewVersionImport
from app.modules.knowledge.services.documents import register_document_version
from app.modules.rag.loader import validate_chunks


async def create_imported_document(
    session: AsyncSession,
    owner_id: UUID,
    data: KnowledgeImport,
    stored: StoredFile,
    documents: list[Document],
) -> dict[str, UUID | int]:
    validate_chunks(documents)
    async with session.begin():
        version = await register_document_version(session, owner_id, data, stored)
        chunk_count = await insert_chunks(session, version.id, documents)
        result = {
            "document_id": version.document_id,
            "version_id": version.id,
            "chunk_count": chunk_count,
        }
    return result


async def create_new_version(
    session: AsyncSession,
    owner_id: UUID,
    document_id: UUID,
    data: NewVersionImport,
    stored: StoredFile,
    documents: list[Document],
) -> dict[str, UUID | int] | None:
    validate_chunks(documents)
    async with session.begin():
        version = await register_document_version(
            session, owner_id, data, stored, document_id=document_id
        )
        if version is None:
            return None
        chunk_count = await insert_chunks(session, version.id, documents)
        result = {
            "document_id": version.document_id,
            "version_id": version.id,
            "version_no": version.version_no,
            "chunk_count": chunk_count,
        }
    return result
