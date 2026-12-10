from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class DatasetCreate(BaseModel):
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


class DatasetQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    q: str = Field(default="", max_length=120)
    status: Literal["empty", "uploaded", "processing", "ready", "failed"] | None = None
    sort: Literal["recent", "name"] = "recent"
    page: int = Field(default=1, ge=1, le=100_000)
    page_size: int = Field(default=20, ge=1, le=100)
