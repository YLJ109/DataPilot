from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.input_validation import InputModel


class DatasetCreate(InputModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    name: str = Field(min_length=1, max_length=120)


class DatasetOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    created_at: datetime


class DatasetVersionOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    dataset_id: UUID
    version_no: int
    status: str
    created_at: datetime


class DatasetVersionDetail(DatasetVersionOutput):
    profile: dict | None = None
    error_message: str | None = None


class DatasetListItem(DatasetOutput):
    version_count: int
    latest_status: str | None


class DatasetList(BaseModel):
    items: list[DatasetListItem]
    total: int
    page: int
    page_size: int


class DatasetVersionList(BaseModel):
    items: list[DatasetVersionOutput]
    total: int
    page: int
    page_size: int


class DatasetQuery(InputModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    q: str = Field(default="", max_length=120)
    status: Literal["empty", "uploaded", "processing", "ready", "failed"] | None = None
    sort: Literal["recent", "name"] = "recent"
    page: int = Field(default=1, ge=1, le=100_000)
    page_size: int = Field(default=20, ge=1, le=100)


class CleaningColumns(InputModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    columns: list[str] = Field(min_length=1, max_length=200)

    @field_validator("columns")
    @classmethod
    def unique_columns(cls, value):
        if len(value) != len(set(value)) or any(not item for item in value):
            raise ValueError("列名必须非空且不能重复")
        return value


class TrimOperation(CleaningColumns):
    kind: Literal["trim"]


class FillEmptyOperation(CleaningColumns):
    kind: Literal["fill_empty"]
    value: str | int | float | bool

    @field_validator("value")
    @classmethod
    def bounded_literal(cls, value):
        if len(str(value)) > 2000 or "\x00" in str(value):
            raise ValueError("填充值过长或含非法字符")
        return value


class NormalizeDateOperation(CleaningColumns):
    kind: Literal["normalize_date"]
    input_format: Literal["%Y-%m-%d", "%Y/%m/%d", "%Y%m%d", "%d/%m/%Y", "%m/%d/%Y"]


class DeduplicateOperation(InputModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["deduplicate"]
    subset: list[str] | None = Field(default=None, min_length=1, max_length=200)

    @field_validator("subset")
    @classmethod
    def unique_subset(cls, value):
        if value is not None and (
            len(value) != len(set(value)) or any(not item for item in value)
        ):
            raise ValueError("去重列必须非空且不能重复")
        return value


CleaningOperation = Annotated[
    TrimOperation | FillEmptyOperation | NormalizeDateOperation | DeduplicateOperation,
    Field(discriminator="kind"),
]


class CleaningPreviewRequest(InputModel):
    model_config = ConfigDict(extra="forbid")
    operations: list[CleaningOperation] = Field(min_length=1, max_length=20)


class CleaningApplyRequest(CleaningPreviewRequest):
    preview_token: str = Field(pattern=r"^[0-9a-f]{64}$")
