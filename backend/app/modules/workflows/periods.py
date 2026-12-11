"""冻结业务时区中最近完整期间；不读取数据库、不更改模板原件。"""

from copy import deepcopy
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.modules.agents.contracts import AnalysisPlan
from app.modules.workflows.schemas import RollingPeriod


def shift_month(first: date, offset: int) -> date:
    year, month = divmod(first.year * 12 + first.month - 1 + offset, 12)
    return date(year, month + 1, 1)


def freeze_periods(template: dict, anchor: datetime) -> dict:
    if not isinstance(anchor, datetime) or anchor.tzinfo is None or anchor.utcoffset() is None:
        raise ValueError("滚动期间锚点必须是含时区的datetime")
    frozen = deepcopy(template)
    if frozen.get("rolling_period") is None:
        return frozen
    configuration = RollingPeriod.model_validate(frozen["rolling_period"])
    if frozen.get("plan", {}).get("analysis_kind") in {"analytics", "source_query"}:
        raise ValueError("滚动期间仅支持无关联表的销售分析计划")
    plan = AnalysisPlan.model_validate(frozen["plan"])
    if frozen.get("related_inputs") or plan.joins:
        raise ValueError("滚动期间仅支持无关联表的销售分析计划")
    if "period_anchor" in frozen:
        try:
            anchor = datetime.fromisoformat(frozen["period_anchor"])
        except (ValueError, TypeError):
            raise ValueError("已冻结的滚动期间锚点无效") from None
        if anchor.tzinfo is None or anchor.utcoffset() is None:
            raise ValueError("已冻结的滚动期间锚点必须包含时区")
    try:
        today = anchor.astimezone(ZoneInfo(configuration.timezone)).date()
        if configuration.unit == "month":
            boundary = today.replace(day=1)
            comparison_start = shift_month(boundary, -configuration.count)
            baseline_start = shift_month(boundary, -configuration.count * 2)
        else:
            boundary = today if configuration.unit == "day" else today - timedelta(days=today.weekday())
            width = configuration.count * (1 if configuration.unit == "day" else 7)
            comparison_start = boundary - timedelta(days=width)
            baseline_start = comparison_start - timedelta(days=width)
        comparison_end = boundary - timedelta(days=1)
        baseline_end = comparison_start - timedelta(days=1)
    except (ValueError, OverflowError):
        raise ValueError("滚动期间超出支持的日历日期范围") from None
    frozen["plan"]["baseline"] = {"start": baseline_start.isoformat(), "end": baseline_end.isoformat()}
    frozen["plan"]["comparison"] = {"start": comparison_start.isoformat(), "end": comparison_end.isoformat()}
    frozen["period_anchor"] = anchor.isoformat()
    source_question = frozen.get("source_question", frozen.get("question"))
    if not isinstance(source_question, str) or not source_question.strip():
        raise ValueError("滚动分析必须保留原始分析需求")
    question = (
        f"本次滚动分析以以下冻结日期为准：基期{baseline_start.isoformat()}至{baseline_end.isoformat()}；"
        f"对比期{comparison_start.isoformat()}至{comparison_end.isoformat()}。"
        "原始需求中的历史期间仅用于模板背景，指标、过滤与分组口径保持。\n原始需求："
        + source_question
    )
    if len(question) > 2000:
        raise ValueError("滚动期间说明与原始需求合计超过2000字，请缩短模板原始需求")
    frozen["source_question"], frozen["question"] = source_question, question
    return frozen
