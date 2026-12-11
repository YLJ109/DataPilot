"""固定版本分析模板与授权派发。只通过tasks公开服务创建和批准任务。"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, or_, select, text

from app.core.exception_handlers import ApiError
from app.modules.agents.contracts import parse_plan
from app.modules.datasets.analysis import analysis_version
from app.modules.tasks.schemas import TaskCreate
from app.modules.tasks.service import approve_task, create_task, scoring_result
from app.modules.validation.plan import validate_plan_columns
from app.modules.workflows.models import AnalysisWorkflow, WorkflowRun
from app.modules.workflows.schemas import WorkflowOutput, WorkflowRunOutput


async def owned(session, owner_id, workflow_id, *, lock=False):
    query = select(AnalysisWorkflow).where(
        AnalysisWorkflow.id == workflow_id, AnalysisWorkflow.owner_id == owner_id
    )
    row = await session.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise ApiError(404, "workflow_not_found", "分析工作流不存在")
    return row


def validate_version_policy(template, policy):
    if policy == "latest_ready" and (
        template["plan"].get("analysis_kind") != "analytics"
        or template.get("related_inputs")
    ):
        raise ApiError(
            422,
            "workflow_version_policy_unsupported",
            "最新版本策略仅支持无关联表的通用分析，销售固定期间分析请使用固定版本",
        )


async def create(session, owner_id, data):
    async with session.begin():
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
            {"key": f"workflow-owner:{owner_id}"},
        )
        total = await session.scalar(
            select(func.count())
            .select_from(AnalysisWorkflow)
            .where(
                AnalysisWorkflow.owner_id == owner_id,
                AnalysisWorkflow.status != "archived",
            )
        )
        if total >= 100:
            raise ApiError(409, "workflow_limit", "每个账户最多管理100个分析工作流")
        source, artifact = await scoring_result(session, owner_id, data.source_task_id)
        if (
            source.status != "succeeded"
            or source.review_mode != "dual"
            or not (source.result or {}).get("report_id")
            or source.approved_revision != source.plan_revision
            or not source.plan
            or artifact.get("verification", {}).get("status") != "passed"
        ):
            raise ApiError(
                409,
                "workflow_source_unverified",
                "请选择已确认计划且成功发布双Agent报告的任务",
            )
        if len(source.question) > 2000:
            raise ApiError(
                422,
                "workflow_question_too_long",
                "来源任务累计问题超过2000字，请使用较短的独立分析任务作为模板",
            )
        template = {
            "source_task_id": str(source.id),
            "source_plan_revision": source.plan_revision,
            "source_report_id": source.result["report_id"],
            "question": source.question,
            "dataset_id": str(source.dataset_id),
            "dataset_version_id": str(source.dataset_version_id),
            "knowledge_version_ids": source.knowledge_version_ids,
            "related_inputs": source.related_inputs,
            "plan": source.plan,
        }
        parse_plan(template["plan"])
        validate_version_policy(template, data.version_policy)
        row = AnalysisWorkflow(
            owner_id=owner_id,
            name=data.name,
            source_task_id=source.id,
            source_plan_revision=source.plan_revision,
            template=template,
            version_policy=data.version_policy,
            interval_minutes=data.interval_minutes,
            max_runs=data.max_runs,
            budget_cents=data.budget_cents,
            status="active" if data.execution_authorized else "paused",
            execution_authorized=data.execution_authorized,
            next_run_at=datetime.now(UTC) + timedelta(minutes=data.interval_minutes)
            if data.execution_authorized
            else None,
        )
        session.add(row)
        await session.flush()
        return WorkflowOutput.model_validate(row)


async def listing(session, owner_id):
    rows = await session.scalars(
        select(AnalysisWorkflow)
        .where(
            AnalysisWorkflow.owner_id == owner_id, AnalysisWorkflow.status != "archived"
        )
        .order_by(AnalysisWorkflow.created_at.desc())
        .limit(100)
    )
    return [WorkflowOutput.model_validate(row) for row in rows]


async def read(session, owner_id, workflow_id):
    return WorkflowOutput.model_validate(await owned(session, owner_id, workflow_id))


async def update(session, owner_id, workflow_id, data):
    async with session.begin():
        row = await owned(session, owner_id, workflow_id, lock=True)
        if row.status == "archived":
            raise ApiError(409, "workflow_archived", "工作流已归档")
        values = data.model_dump(exclude_unset=True)
        if not values or any(value is None for value in values.values()):
            raise ApiError(422, "invalid_workflow_update", "请指定有效的更新字段")
        if values.get("max_runs", row.max_runs) < row.run_count:
            raise ApiError(
                409, "workflow_run_limit", "运行上限不能小于已接受的运行次数"
            )
        validate_version_policy(
            row.template, values.get("version_policy", row.version_policy)
        )
        for key, value in values.items():
            setattr(row, key, value)
        row.revision += 1
        # 修改自动执行的配置必须重新明确授权，不将旧授权扩展到新预算。
        row.status = "paused" if row.run_count < row.max_runs else "exhausted"
        row.execution_authorized = False
        row.next_run_at = None
        return WorkflowOutput.model_validate(row)


async def change_state(session, owner_id, workflow_id, action):
    async with session.begin():
        row = await owned(session, owner_id, workflow_id, lock=True)
        if row.status == "archived":
            raise ApiError(409, "workflow_archived", "工作流已归档")
        if action == "resume":
            if row.run_count >= row.max_runs:
                raise ApiError(409, "workflow_run_limit", "已达到运行次数上限")
            row.status, row.execution_authorized = "active", True
            row.next_run_at = datetime.now(UTC) + timedelta(
                minutes=row.interval_minutes
            )
        else:
            row.status = "archived" if action == "archive" else "paused"
            row.execution_authorized = False
            row.next_run_at = None
        return WorkflowOutput.model_validate(row)


def enqueue(session, row, trigger_key, due_at, now):
    run = WorkflowRun(
        workflow_id=row.id,
        workflow_revision=row.revision,
        template={
            **row.template,
            "budget_cents": row.budget_cents,
            "version_policy": row.version_policy,
            "execution_authorized": True,
        },
        trigger_key=trigger_key,
        due_at=due_at,
    )
    session.add(run)
    row.run_count += 1
    if row.run_count >= row.max_runs:
        row.status, row.execution_authorized, row.next_run_at = "exhausted", False, None
    elif row.status == "active" and trigger_key.startswith("scheduled:"):
        # 停机错过多个周期只接受一次，避免恢复时瞬间派发历史积压并产生费用。
        row.next_run_at = now + timedelta(minutes=row.interval_minutes)
    return run


async def run_now(session, owner_id, workflow_id, key):
    async with session.begin():
        row = await owned(session, owner_id, workflow_id, lock=True)
        trigger = "manual:" + key
        existing = await session.scalar(
            select(WorkflowRun).where(
                WorkflowRun.workflow_id == workflow_id,
                WorkflowRun.trigger_key == trigger,
            )
        )
        if existing is not None:
            return WorkflowRunOutput.model_validate(existing)
        if row.status == "archived" or row.run_count >= row.max_runs:
            raise ApiError(409, "workflow_run_limit", "工作流已归档或达到运行次数上限")
        now = datetime.now(UTC)
        run = enqueue(session, row, trigger, now, now)
        await session.flush()
        return WorkflowRunOutput.model_validate(run)


async def history(session, owner_id, workflow_id, page=1):
    await owned(session, owner_id, workflow_id)
    rows = await session.scalars(
        select(WorkflowRun)
        .where(WorkflowRun.workflow_id == workflow_id)
        .order_by(WorkflowRun.created_at.desc(), WorkflowRun.id.desc())
        .offset((page - 1) * 20)
        .limit(20)
    )
    return [WorkflowRunOutput.model_validate(row) for row in rows]


async def schedule_due(factory, now):
    async with factory() as session, session.begin():
        rows = await session.scalars(
            select(AnalysisWorkflow)
            .where(
                AnalysisWorkflow.status == "active",
                AnalysisWorkflow.execution_authorized.is_(True),
                AnalysisWorkflow.next_run_at <= now,
            )
            .order_by(AnalysisWorkflow.next_run_at)
            .with_for_update(skip_locked=True)
            .limit(10)
        )
        count = 0
        for row in rows:
            if row.run_count >= row.max_runs:
                row.status, row.execution_authorized, row.next_run_at = (
                    "exhausted",
                    False,
                    None,
                )
                continue
            trigger = "scheduled:" + row.next_run_at.isoformat()
            existing = await session.scalar(
                select(WorkflowRun.id).where(
                    WorkflowRun.workflow_id == row.id,
                    WorkflowRun.trigger_key == trigger,
                )
            )
            if existing is None:
                enqueue(session, row, trigger, row.next_run_at, now)
                count += 1
        return count


async def claim_dispatch(factory, worker_id, now):
    async with factory() as session, session.begin():
        row = await session.scalar(
            select(WorkflowRun)
            .where(
                or_(
                    WorkflowRun.status == "queued",
                    (WorkflowRun.status == "dispatching")
                    & (WorkflowRun.lease_expires_at < now),
                )
            )
            .order_by(WorkflowRun.due_at, WorkflowRun.id)
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if row is None:
            return None
        row.status, row.lease_owner, row.lease_expires_at = (
            "dispatching",
            worker_id,
            now + timedelta(seconds=60),
        )
        row.dispatch_token += 1
        workflow = await session.get(AnalysisWorkflow, row.workflow_id)
        if row.template.get(
            "version_policy"
        ) == "latest_ready" and not row.template.get("resolved_version_id"):
            try:
                validate_version_policy(row.template, "latest_ready")
                version = await analysis_version(
                    session, workflow.owner_id, UUID(row.template["dataset_id"])
                )
                row.template = {
                    **row.template,
                    "dataset_version_id": str(version.id),
                    "resolved_version_id": str(version.id),
                }
                validate_plan_columns(
                    parse_plan(row.template["plan"]), version.profile, {}
                )
            except (ApiError, ValueError) as error:
                row.status = "failed"
                row.error_code = (
                    error.code
                    if isinstance(error, ApiError)
                    else "workflow_columns_changed"
                )
                row.lease_owner = row.lease_expires_at = None
                return None
        return {
            "id": row.id,
            "token": row.dispatch_token,
            "owner_id": workflow.owner_id,
            "template": row.template,
        }


async def dispatch(factory, settings, claim):
    task_id, error_code = None, None
    try:
        template = claim["template"]
        if template.get("execution_authorized") is not True:
            raise ApiError(409, "workflow_not_authorized", "运行没有执行授权")
        data = TaskCreate(
            question=template["question"],
            dataset_id=template["dataset_id"],
            dataset_version_id=template["dataset_version_id"],
            knowledge_version_ids=template["knowledge_version_ids"],
            related_inputs=template["related_inputs"],
            budget_cents=template["budget_cents"],
            review_mode="dual",
        )
        async with factory() as session:
            task, _ = await create_task(
                session,
                claim["owner_id"],
                data,
                "workflow-" + claim["id"].hex,
                evaluation_plan=parse_plan(template["plan"]),
                max_open_tasks=settings.user_max_open_tasks,
                settings=settings,
            )
            task_id = task.id
            await approve_task(session, claim["owner_id"], task.id, task.plan_revision)
    except ApiError as error:
        error_code = error.code
    except Exception:
        error_code = "workflow_dispatch_failed"
    async with factory() as session, session.begin():
        row = await session.scalar(
            select(WorkflowRun)
            .where(
                WorkflowRun.id == claim["id"],
                WorkflowRun.status == "dispatching",
                WorkflowRun.dispatch_token == claim["token"],
            )
            .with_for_update()
        )
        if row is not None:
            row.status, row.task_id, row.error_code = (
                "failed" if error_code else "dispatched",
                task_id,
                error_code,
            )
            row.lease_owner = row.lease_expires_at = None


async def run_once(factory, settings, worker_id, now=None):
    now = now or datetime.now(UTC)
    scheduled = await schedule_due(factory, now)
    claim = await claim_dispatch(factory, worker_id, now)
    if claim is not None:
        await dispatch(factory, settings, claim)
    return bool(scheduled or claim)
