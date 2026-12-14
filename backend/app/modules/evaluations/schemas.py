from decimal import Decimal
from uuid import UUID

from pydantic import ConfigDict, Field, StrictBool, model_validator

from app.core.input_validation import InputModel
from app.modules.agents.contracts import AnalysisPlan, AnalyticsPlan, RelatedInput


class EvaluationCase(InputModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=2000)
    dataset_id: UUID
    dataset_version_id: UUID
    knowledge_version_ids: list[UUID] = Field(default_factory=list, max_length=10)
    related_inputs: list[RelatedInput] = Field(default_factory=list, max_length=3)
    plan: AnalysisPlan | AnalyticsPlan
    compare_rag: bool = False
    expected_baseline: Decimal | None = Field(
        default=None, max_digits=28, decimal_places=8
    )
    expected_comparison: Decimal | None = Field(
        default=None, max_digits=28, decimal_places=8
    )
    expected_error_code: str | None = Field(default=None, min_length=1, max_length=64)
    expected_error_message: str | None = Field(
        default=None, min_length=1, max_length=500
    )
    expected_results: dict[str, StrictBool | str | int | None] = Field(
        default_factory=dict, max_length=100
    )
    min_cited_sources: int = Field(default=0, ge=0, le=10)
    forbidden_claims: list[str] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def matching_standards(self):
        if isinstance(self.plan, AnalyticsPlan):
            if self.related_inputs:
                raise ValueError(
                    "通用分析评测仅支持冻结主表，不能绑定未参与计算的关联表"
                )
            if (
                self.expected_baseline is not None
                or self.expected_comparison is not None
            ):
                raise ValueError("通用分析不使用销售基期和对比期标准")
            if not self.expected_error_code and not self.expected_results:
                raise ValueError("通用分析需要冻结expected_results或明确的预期拒绝")
        elif not {"expected_baseline", "expected_comparison"} <= self.model_fields_set:
            raise ValueError("销售分析必须明确提供基期和对比期标准，可明确为null")
        return self


class SuiteCreate(InputModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    cases: list[EvaluationCase] = Field(min_length=1, max_length=60)
