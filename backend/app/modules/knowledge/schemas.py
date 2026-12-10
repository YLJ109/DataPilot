from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)


class ChunkOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    chunk_index: int
    content: str
    headings: dict[str, str]


class ChunkPage(BaseModel):
    version_id: UUID
    items: list[ChunkOutput]
    total: int
    page: int
    page_size: int


class KnowledgeImport(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    title: str = Field(min_length=1, max_length=200)
    source_description: str = Field(min_length=1, max_length=255)
    business_scope: str = Field(min_length=1, max_length=120)

    valid_from: AwareDatetime
    valid_until: AwareDatetime | None = None
    dataset_id: UUID | None = None

    @field_validator("title", "source_description", "business_scope")
    @classmethod
    def reject_null_characters(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("文本不能包含 NUL 字符")
        return value

    @model_validator(mode="after")
    def check_valid_period(self) -> Self:
        if self.valid_until is not None and self.valid_until <= self.valid_from:
            raise ValueError("失效时间必须晚于生效时间")

        return self


class DocumentRename(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=200, pattern=r"^[^\x00]+$")


class KnowledgeReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    action: Literal["confirm_reference", "withdraw_reference"]
    confirmed: Literal[True]
    note: str = Field(min_length=1, max_length=500)

    @field_validator("note")
    @classmethod
    def reject_nul(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("说明不能包含 NUL 字符")
        return value


class KnowledgeReviewOutput(BaseModel):
    version_id: UUID
    trust_level: Literal["unreviewed", "reference"]
    changed: bool


class NewVersionImport(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source_description: str = Field(min_length=1, max_length=255)
    business_scope: str = Field(min_length=1, max_length=120)
    valid_from: AwareDatetime
    valid_until: AwareDatetime | None = None
    dataset_id: UUID | None = None

    @field_validator("source_description", "business_scope")
    @classmethod
    def reject_null_characters(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("文本不能包含 NUL 字符")
        return value

    @model_validator(mode="after")
    def check_valid_period(self) -> Self:
        if self.valid_until is not None and self.valid_until <= self.valid_from:
            raise ValueError("失效时间必须晚于生效时间")
        return self


class KnowledgeVersionSummary(BaseModel):
    id: UUID
    version_no: int
    trust_level: str
    business_scope: str | None
    source_description: str | None
    dataset_id: UUID | None
    valid_from: AwareDatetime | None
    valid_until: AwareDatetime | None
    chunk_count: int
    index_status: str | None
    is_active: bool
    created_at: datetime


class KnowledgeDocumentSummary(BaseModel):
    id: UUID
    title: str
    created_at: datetime
    versions: list[KnowledgeVersionSummary]


class KnowledgeDocumentList(BaseModel):
    items: list[KnowledgeDocumentSummary]
    total: int
    page: int
    page_size: int


class IndexBuildOutput(BaseModel):
    version_id: UUID
    generation_id: UUID


class IndexStatusOutput(BaseModel):
    generation_id: UUID
    status: str
    is_active: bool
    expected_chunk_count: int
    saved_vector_count: int
    error_code: str | None


class VectorSearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    question: str = Field(min_length=1, max_length=1000)
    limit: int = Field(default=5, ge=1, le=10)


class VectorSearchHit(ChunkOutput):
    generation_id: UUID
    distance: float


class EvidenceQuery(VectorSearchInput):
    business_scope: str = Field(min_length=1, max_length=120)
    as_of: AwareDatetime
    dataset_id: UUID | None = None

    @field_validator("question", "business_scope")
    @classmethod
    def reject_nul(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("不能包含 NUL 字符")
        return value


class KnowledgeEvidence(VectorSearchHit):
    document_id: UUID
    version_id: UUID
    source_description: str
    business_scope: str
    dataset_id: UUID | None
    trust_level: str
    valid_from: AwareDatetime
    valid_until: AwareDatetime | None


class EvidenceCandidate(BaseModel):
    version_id: UUID
    document_id: UUID
    source_description: str
    business_scope: str
    trust_level: str
    generation_id: UUID
    hits: list[KnowledgeEvidence]


class BusinessEvidenceResult(BaseModel):
    status: Literal["sufficient", "insufficient", "multiple_sources"]
    candidates: list[EvidenceCandidate]
    note: str | None = None


class KnowledgeAnswer(BaseModel):
    answer: str
    insufficient: bool
    citations: list[KnowledgeEvidence]
