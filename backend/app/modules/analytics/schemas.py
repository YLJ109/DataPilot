from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Parameters(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class GroupSumParameters(Parameters):
    group_column: str = Field(min_length=1, max_length=128)
    value_column: str = Field(min_length=1, max_length=128)
    order: Literal["desc", "asc"] = "desc"


class DescribeParameters(Parameters):
    columns: list[str] | None = Field(default=None, min_length=1, max_length=200)


class CorrelationParameters(Parameters):
    x_column: str = Field(min_length=1, max_length=128)
    y_column: str = Field(min_length=1, max_length=128)


class AnomalyParameters(Parameters):
    column: str = Field(min_length=1, max_length=128)


class ForecastParameters(Parameters):
    date_column: str = Field(min_length=1, max_length=128)
    value_column: str = Field(min_length=1, max_length=128)
    frequency: Literal["day", "week", "month"]
    horizon: int = Field(ge=1, le=12)
