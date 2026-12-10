"""只读工具：全部从数据集画像读取，不触网、不执行代码、不跨账户。"""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.datasets.models import Dataset, DatasetVersion

MAX_LISTED_COLUMNS = 60


class ToolError(Exception):
    """工具层可预期错误：回传给模型让它换参数，而不是让任务失败。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(code)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ToolContext:
    task_id: UUID
    owner_id: UUID
    dataset_id: UUID | None
    dataset_version_id: UUID | None = None


async def _load(
    session: AsyncSession, context: ToolContext
) -> tuple[Dataset, DatasetVersion | None]:
    if context.dataset_id is None:
        raise ToolError("no_dataset", "该任务未绑定数据集，无法读取数据")

    dataset = await session.scalar(
        select(Dataset).where(
            Dataset.id == context.dataset_id,
            Dataset.owner_id == context.owner_id,
        )
    )
    if dataset is None:
        raise ToolError("dataset_not_found", "数据集不存在或不属于该账户")

    if context.dataset_version_id is None:
        raise ToolError("version_required", "分析工具必须绑定固定数据版本")
    version = await session.scalar(
        select(DatasetVersion).where(
            DatasetVersion.dataset_id == dataset.id,
            DatasetVersion.id == context.dataset_version_id,
            DatasetVersion.status == "ready",
        )
    )
    return dataset, version


async def dataset_overview(
    session: AsyncSession, context: ToolContext, arguments: dict[str, Any]
) -> dict[str, Any]:
    dataset, version = await _load(session, context)
    profile = (version.profile or {}) if version is not None else {}
    columns = list(profile.get("columns") or [])
    return {
        "dataset_name": dataset.name,
        "version_no": version.version_no if version is not None else None,
        "row_count": profile.get("row_count"),
        "column_count": len(columns),
        "columns": columns[:MAX_LISTED_COLUMNS],
        "columns_truncated": len(columns) > MAX_LISTED_COLUMNS,
        "parser_version": profile.get("parser_version"),
    }


async def column_profile(
    session: AsyncSession, context: ToolContext, arguments: dict[str, Any]
) -> dict[str, Any]:
    name = arguments.get("column")
    if not isinstance(name, str) or not name.strip():
        raise ToolError("invalid_arguments", "column 必须是非空字符串")

    _, version = await _load(session, context)
    profiles = ((version.profile or {}).get("column_profiles") or []) if version else []
    for item in profiles:
        if item.get("name") == name:
            return dict(item)
    raise ToolError("column_not_found", f"列不存在：{name}")


async def top_missing_columns(
    session: AsyncSession, context: ToolContext, arguments: dict[str, Any]
) -> dict[str, Any]:
    limit = arguments.get("limit", 5)
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 10:
        raise ToolError("invalid_arguments", "limit 必须是 1 到 10 的整数")

    _, version = await _load(session, context)
    profiles = ((version.profile or {}).get("column_profiles") or []) if version else []
    missing = [item for item in profiles if item.get("missing_count")]
    missing.sort(key=lambda item: item.get("missing_rate") or 0, reverse=True)
    return {
        "total_columns": len(profiles),
        "columns_with_missing": len(missing),
        "items": missing[:limit],
    }


async def sample_rows(
    session: AsyncSession, context: ToolContext, arguments: dict[str, Any]
) -> dict[str, Any]:
    limit = arguments.get("limit", 3)
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 5:
        raise ToolError("invalid_arguments", "limit 必须是 1 到 5 的整数")

    _, version = await _load(session, context)
    profile = (version.profile or {}) if version is not None else {}
    preview = list(profile.get("preview") or [])
    return {
        "rows": preview[:limit],
        "returned": min(limit, len(preview)),
        "cell_preview_limit": profile.get("cell_preview_limit"),
    }


TOOL_RUNNERS = {
    "dataset_overview": dataset_overview,
    "column_profile": column_profile,
    "top_missing_columns": top_missing_columns,
    "sample_rows": sample_rows,
}


async def execute_tool(
    name: str,
    arguments: Any,
    session: AsyncSession,
    context: ToolContext,
) -> dict[str, Any]:
    """白名单调度：不在表里的名字一律拒绝，参数必须是 JSON 对象。"""
    runner = TOOL_RUNNERS.get(name)
    if runner is None:
        raise ToolError("unknown_tool", f"没有这个工具：{name}")
    if not isinstance(arguments, dict):
        raise ToolError("invalid_arguments", "参数必须是 JSON 对象")
    return await runner(session, context, arguments)
