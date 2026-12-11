from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class DashboardWidget(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: UUID
    report_id: UUID
    title: str = Field(default="", max_length=120)
    kind: Literal["summary", "result", "trend"] = "summary"
    span: Literal[1, 2] = 1


class DashboardCreate(BaseModel):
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
