from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.input_validation import InputModel


class RollingPeriod(BaseModel):
    model_config = ConfigDict(extra="forbid")
    unit: Literal["day", "week", "month"]
    count: int = Field(ge=1, le=24, strict=True)
    timezone: Literal["UTC", "Asia/Shanghai"] = "Asia/Shanghai"


class WorkflowCreate(InputModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=120)
    source_task_id: UUID
    version_policy: Literal["pinned", "latest_ready", "refresh_source"] = "pinned"
    rolling_period: RollingPeriod | None = None
    interval_minutes: int = Field(ge=15, le=43200)
    max_runs: int = Field(ge=1, le=1000)
    budget_cents: int = Field(default=0, ge=0, le=100000)
    execution_authorized: bool = Field(default=False, strict=True)


class WorkflowUpdate(InputModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    interval_minutes: int | None = Field(default=None, ge=15, le=43200)
    max_runs: int | None = Field(default=None, ge=1, le=1000)
    budget_cents: int | None = Field(default=None, ge=0, le=100000)
    version_policy: Literal["pinned", "latest_ready", "refresh_source"] | None = None
    rolling_period: RollingPeriod | None = None


class ExecutionAuthorization(BaseModel):
    model_config = ConfigDict(extra="forbid")
    execution_authorized: Literal[True]

    @field_validator("execution_authorized", mode="before")
    @classmethod
    def explicit_boolean(cls, value):
        if value is not True:
            raise ValueError("必须明确授权执行")
        return value


class WorkflowOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    source_task_id: UUID
    source_plan_revision: int
    template: dict
    revision: int
    version_policy: Literal["pinned", "latest_ready", "refresh_source"]
    interval_minutes: int
    max_runs: int
    budget_cents: int
    run_count: int
    status: str
    execution_authorized: bool
    next_run_at: datetime | None
    created_at: datetime
    missed_interval_policy: Literal["coalesce"] = "coalesce"


class WorkflowRunOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    workflow_id: UUID
    workflow_revision: int
    template: dict
    due_at: datetime
    status: str
    task_id: UUID | None
    error_code: str | None
    created_at: datetime
