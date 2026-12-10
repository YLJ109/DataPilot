from datetime import datetime
from uuid import UUID, uuid4

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class KnowledgeDocument(Base):
    __tablename__ = "knowledge_documents"

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=uuid4,
    )

    owner_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        index=True,
    )

    title: Mapped[str] = mapped_column(String(200))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )


class KnowledgeVersion(Base):
    __tablename__ = "knowledge_versions"

    __table_args__ = (
        UniqueConstraint(
            "document_id",
            "version_no",
            name="knowledge_versions_number_key",
        ),
        CheckConstraint(
            "version_no >= 1",
            name="knowledge_versions_number_check",
        ),
        CheckConstraint(
            "trust_level IN ('unreviewed', 'reference', 'authoritative')",
            name="knowledge_versions_trust_level_check",
        ),
        CheckConstraint(
            "valid_until IS NULL OR "
            "(valid_from IS NOT NULL AND valid_until > valid_from)",
            name="knowledge_versions_valid_period_check",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=uuid4,
    )

    document_id: Mapped[UUID] = mapped_column(
        ForeignKey("knowledge_documents.id", ondelete="RESTRICT"),
    )

    artifact_id: Mapped[UUID] = mapped_column(
        ForeignKey("artifacts.id", ondelete="RESTRICT"),
        index=True,
    )

    version_no: Mapped[int] = mapped_column(Integer)

    # 来源说明，例如：财务部《销售统计口径》。
    source_description: Mapped[str | None] = mapped_column(String(255))

    # 业务范围，例如：电商销售。
    business_scope: Mapped[str | None] = mapped_column(String(120))

    # 为空表示未绑定特定数据集；不会扩大用户权限。
    dataset_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(
            "datasets.id",
            name="knowledge_versions_dataset_id_fkey",
            ondelete="RESTRICT",
        ),
        index=True,
    )

    valid_from: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
    )

    valid_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
    )

    trust_level: Mapped[str] = mapped_column(
        String(20),
        default="unreviewed",
        server_default="unreviewed",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )


class KnowledgeReview(Base):
    __tablename__ = "knowledge_reviews"
    __table_args__ = (
        CheckConstraint(
            "previous_level IN ('unreviewed', 'reference')",
            name="knowledge_reviews_previous_check",
        ),
        CheckConstraint(
            "new_level IN ('unreviewed', 'reference')",
            name="knowledge_reviews_new_check",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    version_id: Mapped[UUID] = mapped_column(
        ForeignKey("knowledge_versions.id", ondelete="RESTRICT"), index=True
    )
    reviewer_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    previous_level: Mapped[str] = mapped_column(String(20))
    new_level: Mapped[str] = mapped_column(String(20))
    note: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class KnowledgeIndexGeneration(Base):
    __tablename__ = "knowledge_index_generations"

    __table_args__ = (
        CheckConstraint(
            "status IN ('building', 'ready', 'failed')",
            name="knowledge_index_generations_status_check",
        ),
        CheckConstraint(
            "NOT is_active OR status = 'ready'",
            name="knowledge_index_generations_active_check",
        ),
        CheckConstraint(
            "dimensions > 0",
            name="knowledge_index_generations_dimensions_check",
        ),
        CheckConstraint(
            "expected_chunk_count > 0",
            name="knowledge_index_generations_count_check",
        ),
        Index(
            "knowledge_index_generations_active_key",
            "version_id",
            unique=True,
            postgresql_where=text("is_active"),
        ),
    )

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=uuid4,
    )

    version_id: Mapped[UUID] = mapped_column(
        ForeignKey("knowledge_versions.id", ondelete="RESTRICT"),
        index=True,
    )

    provider: Mapped[str] = mapped_column(String(40))
    embedding_model: Mapped[str] = mapped_column(String(120))
    dimensions: Mapped[int] = mapped_column(Integer)

    # 保存本次向量化的非敏感配置，禁止放入 API Key。
    config_snapshot: Mapped[dict] = mapped_column(JSONB)

    # 根据实际片段 ID、顺序和内容哈希计算，绑定本次输入。
    input_hash: Mapped[str] = mapped_column(String(64))
    expected_chunk_count: Mapped[int] = mapped_column(Integer)

    status: Mapped[str] = mapped_column(
        String(16),
        default="building",
        server_default="building",
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=false(),
    )

    error_code: Mapped[str | None] = mapped_column(String(64))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )


class KnowledgeEmbedding(Base):
    __tablename__ = "knowledge_embeddings"

    # 一次索引构建中的某个片段，只保存一条向量
    generation_id: Mapped[UUID] = mapped_column(
        ForeignKey(
            "knowledge_index_generations.id",
            ondelete="RESTRICT",
        ),
        primary_key=True,
    )

    chunk_id: Mapped[UUID] = mapped_column(
        ForeignKey("knowledge_chunks.id", ondelete="RESTRICT"),
        primary_key=True,
        index=True,
    )

    embedding: Mapped[list[float]] = mapped_column(
        VECTOR(1024),
    )


class KnowledgeChunk(Base):
    __tablename__ = "knowledge_chunks"

    __table_args__ = (
        UniqueConstraint(
            "version_id",
            "chunk_index",
            name="knowledge_chunks_position_key",
        ),
        CheckConstraint(
            "chunk_index >= 0",
            name="knowledge_chunks_position_check",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=uuid4,
    )

    version_id: Mapped[UUID] = mapped_column(
        ForeignKey("knowledge_versions.id", ondelete="RESTRICT"),
    )

    chunk_index: Mapped[int] = mapped_column(Integer)

    content: Mapped[str] = mapped_column(Text)

    headings: Mapped[dict[str, str]] = mapped_column(JSONB)

    content_hash: Mapped[str] = mapped_column(String(64))
