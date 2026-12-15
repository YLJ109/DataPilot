from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.core.input_validation import InputModel
from app.modules.agents.contracts import (
    AnalysisPlan,
    AnalyticsPlan,
    RelatedInput,
    SourceQueryPlan,
)

TaskStatus = Literal[
    "pending",
    "running",
    "awaiting_input",
    "awaiting_approval",
    "cancelling",
    "succeeded",
    "failed",
    "cancelled",
]


class TaskServiceStatus(BaseModel):
    available: bool
    reason: Literal["worker_offline"] | None


class TaskCreate(InputModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    question: str = Field(min_length=1, max_length=2000)
    dataset_id: UUID | None = None
    dataset_version_id: UUID | None = None
    source_id: UUID | None = None
    knowledge_version_ids: list[UUID] = Field(default_factory=list, max_length=10)
    related_inputs: list[RelatedInput] = Field(default_factory=list, max_length=3)
    budget_cents: int = Field(default=0, ge=0, le=100_000)
    review_mode: Literal["single", "dual"] = "dual"


class StepOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    step_no: int
    kind: str
    status: str
    attempt_no: int
    input_payload: dict | None
    output_payload: dict | None
    error_code: str | None
    error_message: str | None
    started_at: datetime | None
    finished_at: datetime | None


class TaskOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    dataset_id: UUID | None
    dataset_version_id: UUID | None
    source_id: UUID | None
    knowledge_version_ids: list[UUID]
    related_inputs: list[dict]
    plan_revision: int
    approved_revision: int | None
    plan: dict | None
    phase: str
    result: dict | None
    question: str
    status: TaskStatus
    budget_cents: int
    review_mode: str
    model_call_count: int
    tool_call_count: int
    error_code: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class TaskDetail(TaskOutput):
    conversation_budget_exhausted: bool = False
    model_calls_remaining: int = 0
    tool_calls_remaining: int = 0

    def set_conversation_budget(self, settings) -> None:
        self.model_calls_remaining = max(0, settings.task_max_model_calls - self.model_call_count)
        self.tool_calls_remaining = max(0, settings.task_max_tool_calls - self.tool_call_count)
        self.conversation_budget_exhausted = (
            self.model_calls_remaining == 0 or self.tool_calls_remaining == 0
        )

    messages: list[dict] = Field(default_factory=list)
    usage: dict = Field(default_factory=dict)
    # 默认空列表：ORM 任务对象本身没有 steps 属性，路由查出步骤后再填入
    steps: list[StepOutput] = Field(default_factory=list)


class TaskPage(BaseModel):
    items: list[TaskOutput]
    total: int
    page: int
    page_size: int


class TaskEventOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    type: str
    payload: dict
    created_at: datetime


class PlanUpdate(InputModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1)
    plan: AnalysisPlan | AnalyticsPlan | SourceQueryPlan


class RevisionCommand(InputModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=1)


class TaskSupplement(RevisionCommand):
    answer: str = Field(min_length=1, max_length=2000)


class TaskMessage(RevisionCommand):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    content: str = Field(min_length=1, max_length=2000, pattern=r"^[^\x00]*$")
    client_id: UUID
