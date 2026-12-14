from typing import Literal
from uuid import UUID

from pydantic import ConfigDict, Field, model_validator

from app.core.input_validation import InputModel


class DashboardWidget(InputModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: UUID
    report_id: UUID
    report_policy: Literal["pinned", "workflow_latest"] = "pinned"
    workflow_id: UUID | None = None
    title: str = Field(default="", max_length=120)
    kind: Literal["summary", "result", "trend"] = "summary"
    span: Literal[1, 2] = 1

    @model_validator(mode="after")
    def workflow_binding(self):
        if self.report_policy == "workflow_latest" and self.workflow_id is None:
            raise ValueError("跟随工作流必须指定工作流")
        if self.report_policy == "pinned" and self.workflow_id is not None:
            raise ValueError("固定报告不能保留工作流绑定")
        return self


class DashboardCreate(InputModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=120, pattern=r"^[^\x00]*$")
    widgets: list[DashboardWidget] = Field(default_factory=list, max_length=12)

    @model_validator(mode="after")
    def unique_widget_ids(self):
        if len({item.id for item in self.widgets}) != len(self.widgets):
            raise ValueError("看板组件标识不能重复")
        return self


class DashboardUpdate(DashboardCreate):
    revision: int = Field(ge=1)
