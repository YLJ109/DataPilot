import ipaddress
import re
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    field_validator,
    model_validator,
)

from app.core.input_validation import InputModel


class AllowedTable(BaseModel):
    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, hide_input_in_errors=True
    )
    schema_name: str = Field(min_length=1, max_length=128, pattern=r"^[^\x00]+$")
    table_name: str = Field(min_length=1, max_length=128, pattern=r"^[^\x00]+$")


class SourceCreate(InputModel):
    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, hide_input_in_errors=True
    )
    name: str = Field(min_length=1, max_length=120)
    host: str = Field(min_length=1, max_length=253)
    port: int = Field(default=5432, ge=1, le=65535)
    database: str = Field(min_length=1, max_length=128, pattern=r"^[^\x00]+$")
    username: str = Field(min_length=1, max_length=128, pattern=r"^[^\x00]+$")
    password: SecretStr = Field(min_length=1, max_length=4096)
    ssl_mode: Literal["require", "verify-full", "disable"] = "require"
    allowed_tables: list[AllowedTable] = Field(min_length=1, max_length=100)

    @field_validator("host")
    @classmethod
    def structured_host(cls, value):
        try:
            ipaddress.ip_address(value)
        except ValueError:
            if not re.fullmatch(
                r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?", value
            ):
                raise ValueError("主机必须为IP或主机名，不能为URL或文件路径")
        return value.lower()

    @model_validator(mode="after")
    def unique_tables(self):
        keys = [(table.schema_name, table.table_name) for table in self.allowed_tables]
        if len(keys) != len(set(keys)):
            raise ValueError("允许的表不能重复")
        return self


class SourceUpdate(SourceCreate):
    password: SecretStr | None = Field(default=None, min_length=1, max_length=4096)


class SourceOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    host: str
    port: int
    database: str
    username: str
    ssl_mode: str
    allowed_tables: list[AllowedTable]
    created_at: datetime


class SourceImport(AllowedTable):
    dataset_id: UUID


class QueryPreview(InputModel):
    model_config = ConfigDict(extra="forbid")
    sql: str = Field(min_length=1, max_length=20000)
    limit: int = Field(default=20, ge=1, le=100)


class QueryImport(InputModel):
    model_config = ConfigDict(extra="forbid")
    sql: str = Field(min_length=1, max_length=20000)
    dataset_id: UUID
