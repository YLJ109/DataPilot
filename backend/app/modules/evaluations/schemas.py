from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.modules.agents.contracts import AnalysisPlan, RelatedInput


class EvaluationCase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=2000)
    dataset_id: UUID
    dataset_version_id: UUID
    knowledge_version_ids: list[UUID] = Field(default_factory=list, max_length=10)
    related_inputs: list[RelatedInput] = Field(default_factory=list, max_length=3)
    plan: AnalysisPlan
    compare_rag: bool = False
    expected_baseline: Decimal | None = Field(max_digits=28, decimal_places=8)
    expected_comparison: Decimal | None = Field(max_digits=28, decimal_places=8)
    expected_error_code: str | None = Field(default=None, min_length=1, max_length=64)
    expected_error_message: str | None = Field(default=None, min_length=1, max_length=500)
    expected_results: dict[str, str | int | None] = Field(
        default_factory=dict, max_length=100
    )
    min_cited_sources: int = Field(default=0, ge=0, le=10)
    forbidden_claims: list[str] = Field(default_factory=list, max_length=20)


class SuiteCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    cases: list[EvaluationCase] = Field(min_length=1, max_length=60)
