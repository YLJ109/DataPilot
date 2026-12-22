"""角色之间只交接公开结果与证据，不传递私有推理。"""

from datetime import date
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.modules.analytics.schemas import (
    AnomalyParameters,
    CorrelationParameters,
    DescribeParameters,
    ForecastParameters,
    GroupSumParameters,
)
from app.modules.validation.claims import claim_format_issues


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Period(Contract):
    start: date
    end: date

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.end < self.start:
            raise ValueError("期间结束日期不能早于开始日期")
        return self


class RelatedInput(Contract):
    dataset_id: UUID
    version_id: UUID


class JoinPlan(Contract):
    version_id: str
    alias: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,19}$")
    kind: Literal["lookup", "refund"]
    left_key: str = Field(min_length=1, max_length=128)
    right_key: str = Field(min_length=1, max_length=128)
    amount_column: str | None = Field(default=None, max_length=128)
    refund_period_basis: Literal["order_date"] = "order_date"

    @model_validator(mode="after")
    def refund_amount(self):
        if self.kind == "refund" and not self.amount_column:
            raise ValueError("退款关联必须指定退款金额字段")
        return self


class AnalysisPlan(Contract):
    metric: str = Field(min_length=1, max_length=120)
    definition: str = Field(min_length=1, max_length=2000)
    date_column: str = Field(min_length=1, max_length=128)
    amount_column: str = Field(min_length=1, max_length=128)
    dimension_column: str | None = Field(default=None, max_length=128)
    currency: str = Field(min_length=1, max_length=12)
    baseline: Period
    comparison: Period
    filters: dict[str, list[str]] = Field(default_factory=dict)
    evidence_ids: list[str] = Field(default_factory=list, max_length=30)
    limitations: list[str] = Field(default_factory=list, max_length=20)
    joins: list[JoinPlan] = Field(default_factory=list, max_length=3)
    subtract_columns: list[str] = Field(default_factory=list, max_length=3)
    metric_kind: Literal[
        "net_sales", "sales", "orders", "average_order", "refunds", "refund_rate"
    ] = "net_sales"
    order_column: str | None = Field(default=None, max_length=128)
    refund_column: str | None = Field(default=None, max_length=128)
    dimension_columns: list[str] = Field(default_factory=list, max_length=3)
    trend: Literal["none", "day", "week", "month"] = "none"

    @model_validator(mode="after")
    def separate_periods(self) -> Self:
        if self.metric_kind in {"orders", "average_order"} and not self.order_column:
            raise ValueError("订单数和客单价必须指定订单标识字段")
        if self.metric_kind in {"refunds", "refund_rate"} and not self.refund_column:
            raise ValueError("退款指标必须指定退款金额字段")
        if self.refund_column in self.subtract_columns:
            raise ValueError("退款字段不能再次作为扣减字段重复扣除")
        if self.amount_column in [*self.subtract_columns, self.refund_column]:
            raise ValueError("销售金额不能同时作为退款或扣减字段")
        if len(set(self.dimension_columns)) != len(self.dimension_columns):
            raise ValueError("分组字段不能重复")
        if len({join.alias for join in self.joins}) != len(self.joins):
            raise ValueError("关联表别名不能重复")
        if len({join.version_id for join in self.joins}) != len(self.joins):
            raise ValueError("同一关联版本不能重复连接")
        if len(set(self.subtract_columns)) != len(self.subtract_columns):
            raise ValueError("同一扣减字段不能重复计算")
        if not (
            self.baseline.end < self.comparison.start
            or self.comparison.end < self.baseline.start
        ):
            raise ValueError("比较期间不能重叠")
        if len(self.filters) > 10 or any(
            len(values) > 100 for values in self.filters.values()
        ):
            raise ValueError("过滤条件超过限制")
        return self


class AnalyticsPlan(Contract):
    analysis_kind: Literal["analytics"] = "analytics"
    operation: Literal["group_sum", "describe", "correlation", "anomalies", "forecast"]
    parameters: GroupSumParameters | DescribeParameters | CorrelationParameters | AnomalyParameters | ForecastParameters
    evidence_ids: list[str] = Field(default_factory=list, max_length=30)
    limitations: list[str] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def operation_parameters_match(self) -> Self:
        expected = {"group_sum": GroupSumParameters, "describe": DescribeParameters, "correlation": CorrelationParameters,
                    "anomalies": AnomalyParameters, "forecast": ForecastParameters}[self.operation]
        if not isinstance(self.parameters, expected):
            raise ValueError("通用分析操作与参数类型不匹配")
        return self


class QueryTable(Contract):
    schema_name: str = Field(min_length=1, max_length=128)
    table_name: str = Field(min_length=1, max_length=128)


class SourceQueryPlan(Contract):
    analysis_kind: Literal["source_query"] = "source_query"
    sql: str = Field(min_length=1, max_length=12000)
    tables: list[QueryTable] = Field(min_length=1, max_length=30)
    definition: str = Field(min_length=1, max_length=2000)
    limitations: list[str] = Field(default_factory=list, max_length=20)


class SourceQueryProposal(Contract):
    status: Literal["ready", "needs_input"]
    plan: SourceQueryPlan | None = None
    questions: list[str] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def complete(self) -> Self:
        if self.status == "ready" and self.plan is None:
            raise ValueError("可确认的查询提案必须包含SQL计划")
        if self.status == "needs_input" and not self.questions:
            raise ValueError("需要补充时必须说明问题")
        if self.status == "needs_input" and self.plan is not None:
            raise ValueError("目标待澄清时不能生成待确认查询计划")
        return self


def parse_plan(value):
    return (AnalyticsPlan if value.get("analysis_kind") == "analytics" else AnalysisPlan).model_validate(value)


class Proposal(Contract):
    status: Literal["ready", "needs_input"]
    plan: AnalysisPlan | AnalyticsPlan | None = None
    questions: list[str] = Field(default_factory=list, max_length=10)
    conflicts: list[str] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def complete(self) -> Self:
        if self.status == "ready" and self.plan is None:
            raise ValueError("可确认的提案必须包含计划")
        if self.conflicts and self.status != "needs_input":
            raise ValueError("业务口径冲突未澄清时不能形成可确认计划")
        if self.status == "needs_input" and not self.questions:
            raise ValueError("需要补充时必须说明问题")
        if self.status == "needs_input" and self.plan is not None:
            raise ValueError("目标待澄清时不能生成待确认分析计划")
        return self


class Claim(Contract):
    text: str = Field(
        min_length=1, max_length=2000,
        description="observation所有数字必须用{{baseline_total}}等结果占位符；通用字段可用{{/columns/净额.CNY/mean}}形式JSON Pointer，不能直接写数字。",
    )
    kind: Literal["observation", "hypothesis", "limitation"]
    result_refs: list[str] = Field(
        default_factory=list, max_length=20,
        description="以计算结果为根的点路径或JSON Pointer，例如baseline_total、groups.0.delta、/columns/净额.CNY/mean；禁止加calculation.前缀，必须包含文案所有占位符路径。",
    )
    evidence_ids: list[str] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def numeric_references(self) -> Self:
        if issues := claim_format_issues(self.text, self.kind, self.result_refs):
            raise ValueError("；".join(issues))
        return self


class AnalysisResult(Contract):
    title: str = Field(min_length=1, max_length=200)
    claims: list[Claim] = Field(min_length=1, max_length=30)


class VerificationIssue(Contract):
    claim_index: int | None = Field(default=None, ge=0)
    category: Literal["number", "definition", "unsupported", "missing_evidence"]
    message: str = Field(min_length=1, max_length=2000)


class VerificationResult(Contract):
    status: Literal["passed", "failed", "unknown"]
    issues: list[VerificationIssue] = Field(default_factory=list, max_length=30)

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if self.status == "passed" and self.issues:
            raise ValueError("存在未解决问题时不能通过")
        return self
