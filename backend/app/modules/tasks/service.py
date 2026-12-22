import hashlib
import json
import unicodedata
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exception_handlers import ApiError
from app.modules.agents.contracts import SourceQueryPlan
from app.modules.datasets.analysis import analysis_version
from app.modules.knowledge.repository import find_owned_version
from app.modules.tasks.conversation import append_message, conversation_messages
from app.modules.tasks.models import AnalysisTask, TaskEvent
from app.modules.tasks.repository import (
    find_by_idempotency_key,
    find_owned_task,
    insert_event,
)
from app.modules.tasks.schemas import PlanUpdate, TaskCreate, TaskOutput


def standalone_greeting(question: str) -> bool:
    normalized = unicodedata.normalize("NFKC", question).strip().casefold()
    normalized = normalized.rstrip("!?.。,，~～").rstrip()
    return normalized in {
        "你好", "您好", "嗨", "哈喽", "hello", "hi", "hey", "早上好", "下午好", "晚上好"
    }


async def create_task(
    session: AsyncSession,
    owner_id: UUID,
    data: TaskCreate,
    idempotency_key: str,
    *,
    evaluation_plan=None,
    max_open_tasks=300,
    settings=None,
) -> tuple[TaskOutput, bool]:
    from app.modules.tasks.billing import priced

    payload = data.model_dump(mode="json")
    if data.source_id is None:
        # 新可选字段不改变历史普通任务的幂等指纹。
        payload.pop("source_id", None)
    fingerprint = hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode()
    ).hexdigest()
    async with session.begin():
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"task:{owner_id}:{idempotency_key}"},
        )
        existing = await find_by_idempotency_key(session, owner_id, idempotency_key)
        if existing is not None:
            if existing.request_hash != fingerprint:
                raise ApiError(
                    409, "idempotency_conflict", "同一请求标识不能提交不同内容"
                )
            return TaskOutput.model_validate(existing), False
        if data.budget_cents and (
            settings is None
            or not priced(settings)
            or (data.knowledge_version_ids and not priced(settings, embeddings=True))
        ):
            raise ApiError(
                422,
                "pricing_unavailable",
                "当前供应商价格未配置，暂不接受金额预算；任务使用调用次数与输出长度上限",
            )
        await lock_owner_queue(session, owner_id)
        await check_queue_capacity(session, owner_id, max_open_tasks)
        version = None
        if data.source_id is not None:
            if data.dataset_id is None or data.dataset_version_id is not None or data.related_inputs or evaluation_plan is not None:
                raise ApiError(422, "invalid_source_task", "数据源查询必须指定快照目标数据集，不能同时绑定版本、关联表或模板计划")
            from app.modules.datasets.repository import find_owned_dataset
            from app.modules.sources.service import owned

            if await find_owned_dataset(session, owner_id, data.dataset_id) is None:
                raise ApiError(404, "dataset_not_found", "快照目标数据集不存在")
            await owned(session, owner_id, data.source_id)
        else:
            version = await analysis_version(
                session, owner_id, data.dataset_id, data.dataset_version_id
            )
        for related in data.related_inputs:
            await analysis_version(
                session, owner_id, related.dataset_id, related.version_id
            )
        for identifier in data.knowledge_version_ids:
            if await find_owned_version(session, owner_id, identifier) is None:
                raise ApiError(404, "knowledge_not_found", "知识版本不存在")
        greeting = evaluation_plan is None and standalone_greeting(data.question)
        reply = "你好！你想从这份数据中了解什么？"
        task = AnalysisTask(
            owner_id=owner_id,
            dataset_id=data.dataset_id,
            dataset_version_id=version.id if version is not None else None,
            source_id=data.source_id,
            related_inputs=[
                item.model_dump(mode="json") for item in data.related_inputs
            ],
            knowledge_version_ids=[
                str(item) for item in dict.fromkeys(data.knowledge_version_ids)
            ],
            question=data.question,
            status=(
                "awaiting_approval" if evaluation_plan is not None
                else "awaiting_input" if greeting else "pending"
            ),
            phase="clarification" if greeting else "planning",
            idempotency_key=idempotency_key,
            request_hash=fingerprint,
            budget_cents=data.budget_cents,
            review_mode=data.review_mode,
            plan=evaluation_plan.model_dump(mode="json")
            if evaluation_plan is not None
            else None,
            result=(
                {"questions": [reply], "conflicts": [], "evidence": []}
                if greeting else None
            ),
        )
        session.add(task)
        await session.flush()
        await session.refresh(task)
        await insert_event(
            session, task.id, "task_created", {"dataset_version_id": str(version.id) if version is not None else None}
        )
        await append_message(session, task.id, "user", data.question, 1)
        if greeting:
            await append_message(session, task.id, "assistant", reply, 1)
            await insert_event(
                session, task.id, "awaiting_input",
                {"revision": 1, "reason": "standalone_greeting"},
            )
        return TaskOutput.model_validate(task), True


async def lock_owner_queue(session, owner_id):
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"task-owner:{owner_id}"},
    )


async def check_queue_capacity(session, owner_id, max_open_tasks):
    count = await session.scalar(
        select(func.count()).select_from(AnalysisTask).where(
            AnalysisTask.owner_id == owner_id,
            AnalysisTask.status.in_(
                ["pending", "running", "awaiting_input", "awaiting_approval", "cancelling"]
            ),
        )
    )
    if count >= max_open_tasks:
        raise ApiError(429, "task_queue_full", "未结束任务数量已达到上限，请先完成或取消已有任务")


async def owned_command(session, owner_id, task_id):
    task = await find_owned_task(session, owner_id, task_id, for_update=True)
    if task is None:
        raise ApiError(404, "task_not_found", "任务不存在")
    return task


def check_revision(task, revision):
    if task.plan_revision != revision:
        raise ApiError(409, "revision_conflict", "计划已变更，请刷新后重试")


async def update_plan(
    session: AsyncSession, owner_id: UUID, task_id: UUID, data: PlanUpdate,
    *, max_open_tasks: int = 300,
) -> TaskOutput:
    async with session.begin():
        await lock_owner_queue(session, owner_id)
        task = await owned_command(session, owner_id, task_id)
        check_revision(task, data.revision)
        if task.status not in {"awaiting_input", "awaiting_approval", "failed"}:
            raise ApiError(409, "task_not_editable", "当前任务不能修改计划")
        if task.status == "failed":
            await check_queue_capacity(session, owner_id, max_open_tasks)
        if isinstance(data.plan, SourceQueryPlan):
            if task.source_id is None or task.dataset_version_id is not None:
                raise ApiError(422, "invalid_source_plan", "只有未冻结的数据源任务可以修改查询计划")
            from app.modules.sources.service import owned

            source = await owned(session, owner_id, task.source_id)
            from app.modules.tasks.source_query import validate_query_plan

            validate_query_plan(data.plan.model_dump(mode="json"), source.allowed_tables)
            task.plan = data.plan.model_dump(mode="json")
            task.plan_revision += 1
            task.approved_revision = None
            task.status, task.phase = "awaiting_approval", "query_approval"
            task.result, task.error_code, task.finished_at = None, None, None
            await insert_event(session, task.id, "plan_updated", {"revision": task.plan_revision})
            await session.flush()
            return TaskOutput.model_validate(task)
        if task.dataset_version_id is None:
            raise ApiError(422, "invalid_source_plan", "请先确认数据源查询并冻结快照，再确认分析计划")
        version = await analysis_version(
            session, owner_id, task.dataset_id, task.dataset_version_id
        )
        from app.modules.validation.plan import validate_plan_columns

        profiles = {}
        for item in task.related_inputs:
            related = await analysis_version(
                session, owner_id, UUID(item["dataset_id"]), UUID(item["version_id"])
            )
            profiles[item["version_id"]] = related.profile
        try:
            validate_plan_columns(data.plan, version.profile, profiles)
        except ValueError as error:
            raise ApiError(422, "invalid_columns", str(error)) from None
        task.plan = data.plan.model_dump(mode="json")
        task.plan_revision += 1
        task.approved_revision = None
        task.status = "awaiting_approval"
        task.result = None
        task.error_code = None
        task.finished_at = None
        task.phase = "approval"
        await insert_event(
            session, task.id, "plan_updated", {"revision": task.plan_revision}
        )
        await session.flush()
        return TaskOutput.model_validate(task)


async def approve_task(
    session,
    owner_id,
    task_id,
    revision,
    *,
    expected_plan=None,
    expected_input: TaskCreate | None = None,
):
    async with session.begin():
        task = await owned_command(session, owner_id, task_id)
        # 自动派发的授权绑定冻结内容，必须在同一行锁内验证，不能批准人工后改的计划。
        if expected_plan is not None or expected_input is not None:
            actual = TaskOutput.model_validate(task).model_dump(mode="json")
            expected = (
                expected_input.model_dump(mode="json")
                if expected_input is not None
                else {}
            )
            if (
                task.plan_revision != revision
                or (
                    expected_plan is not None
                    and task.plan != expected_plan.model_dump(mode="json")
                )
                or any(actual[key] != value for key, value in expected.items())
            ):
                raise ApiError(
                    409,
                    "task_approval_changed",
                    "任务计划或数据绑定已改变，原自动授权不再适用",
                )
        check_revision(task, revision)
        if task.approved_revision == revision:
            return TaskOutput.model_validate(task)
        if task.status != "awaiting_approval" or task.plan is None:
            raise ApiError(409, "approval_unavailable", "当前任务没有待确认计划")
        task.approved_revision = revision
        task.status = "pending"
        task.phase = "execution"
        await insert_event(session, task.id, "plan_approved", {"revision": revision})
        await session.flush()
        return TaskOutput.model_validate(task)


async def supplement_task(session, owner_id, task_id, revision, answer, settings):
    async with session.begin():
        task = await owned_command(session, owner_id, task_id)
        check_revision(task, revision)
        if task.status != "awaiting_input":
            raise ApiError(409, "input_unavailable", "任务当前不等待补充")
        check_conversation_budget(task, settings)
        await _continue_conversation(session, task, answer.strip())
        await session.flush()
        return TaskOutput.model_validate(task)


async def _continue_conversation(session, task, content, client_id=None):
    if not content or "\x00" in content or len(task.question) + len(content) + 7 > 8000:
        raise ApiError(
            422, "invalid_message", "消息为空、含非法字符或累计对话超过8000字"
        )
    history = await conversation_messages(session, task)
    for message in history:
        if message["id"] <= 0:
            await append_message(
                session,
                task.id,
                message["role"],
                message["content"],
                message["revision"],
                **{
                    key: message[key] for key in ("plan", "report_id") if key in message
                },
            )
    task.question += "\n用户追问：" + content
    task.plan_revision += 1
    task.approved_revision = None
    task.plan = None
    task.status = "pending"
    task.phase = "planning"
    task.result = None
    task.error_code = None
    task.finished_at = None
    await append_message(
        session,
        task.id,
        "user",
        content,
        task.plan_revision,
        client_id=str(client_id) if client_id else None,
    )
    await insert_event(
        session, task.id, "input_received", {"revision": task.plan_revision}
    )


def check_conversation_budget(task, settings):
    if (
        task.model_call_count >= settings.task_max_model_calls
        or task.tool_call_count >= settings.task_max_tool_calls
    ):
        raise ApiError(409, "call_budget_exceeded", "本次对话调用额度已用完，请新建对话")


async def send_message(session, owner_id, task_id, data, settings):
    async with session.begin():
        # 与创建任务使用同一个用户配额锁，避免已完成对话重开绕过队列上限。
        await lock_owner_queue(session, owner_id)
        task = await owned_command(session, owner_id, task_id)
        previous = await session.scalar(
            select(TaskEvent).where(
                TaskEvent.task_id == task_id,
                TaskEvent.type == "chat_message",
                TaskEvent.payload["client_id"].astext == str(data.client_id),
            )
        )
        if previous:
            if previous.payload["content"] != data.content:
                raise ApiError(
                    409, "idempotency_conflict", "同一消息标识不能发送不同内容"
                )
            return TaskOutput.model_validate(task)
        check_revision(task, data.revision)
        if task.status not in {
            "awaiting_input",
            "awaiting_approval",
            "succeeded",
            "failed",
        }:
            raise ApiError(
                409, "conversation_busy", "请等待当前回复完成；已取消对话请新建"
            )
        check_conversation_budget(task, settings)
        if task.status in {"succeeded", "failed"}:
            await check_queue_capacity(session, owner_id, settings.user_max_open_tasks)
        await _continue_conversation(session, task, data.content, data.client_id)
        await session.flush()
        return TaskOutput.model_validate(task)


async def delete_conversation(session, owner_id, task_id):
    """仅从对话历史移除，保留运行记录和报告。"""
    async with session.begin():
        task = await owned_command(session, owner_id, task_id)
        removed = await session.scalar(select(TaskEvent.id).where(
            TaskEvent.task_id == task.id, TaskEvent.type == "conversation_deleted"
        ).limit(1))
        if removed is None:
            await insert_event(session, task.id, "conversation_deleted", {})


async def retry_task(session, owner_id, task_id, *, max_open_tasks=300):
    async with session.begin():
        await lock_owner_queue(session, owner_id)
        task = await owned_command(session, owner_id, task_id)
        if task.status != "failed":
            raise ApiError(409, "retry_unavailable", "只能重试失败任务")
        await check_queue_capacity(session, owner_id, max_open_tasks)
        if (task.plan or {}).get("operation") == "describe" and not task.related_inputs and not task.knowledge_version_ids:
            from app.modules.analytics.service import explicit_group_sum

            columns = task.plan.get("parameters", {}).get("columns") or []
            if explicit_group_sum(task.question, columns):
                task.plan_revision += 1
                task.plan = None
                task.approved_revision = None
                task.result = None
                task.phase = "planning"
                await insert_event(session, task.id, "group_sum_replan", {"revision": task.plan_revision})
        task.status = "pending"
        task.error_code = None
        task.finished_at = None
        await insert_event(session, task.id, "task_retried", {})
        await session.flush()
        return TaskOutput.model_validate(task)


async def cancel_task(
    session: AsyncSession, owner_id: UUID, task_id: UUID
) -> TaskOutput | None:
    async with session.begin():
        task = await find_owned_task(session, owner_id, task_id, for_update=True)
        if task is None:
            return None
        if task.status in {"cancelled", "cancelling"}:
            return TaskOutput.model_validate(task)
        if task.status not in {
            "pending",
            "running",
            "awaiting_input",
            "awaiting_approval",
        }:
            raise ValueError(task.status)
        if task.status == "running":
            task.status = "cancelling"
        else:
            task.status = "cancelled"
            task.finished_at = datetime.now(timezone.utc)
        await insert_event(session, task.id, "cancel_requested", {})
        await session.flush()
        return TaskOutput.model_validate(task)


async def prepare_evaluation_task(session, owner_id, task_id, plan):
    async with session.begin():
        task = await owned_command(session, owner_id, task_id)
        if task.approved_revision is not None:
            return
        if task.status != "awaiting_approval":
            raise ApiError(409, "evaluation_task_started", "评测任务不处于待确认状态")
        task.plan = plan.model_dump(mode="json")
        task.approved_revision = task.plan_revision
        task.status = "pending"
        task.phase = "execution"
        await insert_event(session, task.id, "evaluation_plan_approved", {})


async def scoring_result(session, owner_id, task_id):
    from app.modules.reports.service import report_content

    task = await find_owned_task(session, owner_id, task_id)
    if task is None:
        raise ApiError(404, "task_not_found", "任务不存在")
    result = task.result or {}
    if result.get("report_id"):
        result = await report_content(session, owner_id, UUID(result["report_id"]))
    return task, result or {}


async def task_result_states(session, owner_id, task_ids):
    """批量只读任务发布状态，不暴露对话、计划正文或跨账户任务。"""
    if not task_ids:
        return {}
    rows = await session.execute(
        select(
            AnalysisTask.id, AnalysisTask.status, AnalysisTask.review_mode,
            AnalysisTask.plan_revision, AnalysisTask.approved_revision,
            AnalysisTask.result["report_id"].astext.label("report_id"),
        ).where(AnalysisTask.owner_id == owner_id, AnalysisTask.id.in_(task_ids))
    )
    return {row["id"]: dict(row) for row in rows.mappings()}


async def references_dataset(session, owner_id, dataset_id):
    from sqlalchemy import or_, select

    return (
        await session.scalar(
            select(AnalysisTask.id)
            .where(
                AnalysisTask.owner_id == owner_id,
                or_(
                    AnalysisTask.dataset_id == dataset_id,
                    AnalysisTask.related_inputs.contains(
                        [{"dataset_id": str(dataset_id)}]
                    ),
                ),
            )
            .limit(1)
        )
        is not None
    )
