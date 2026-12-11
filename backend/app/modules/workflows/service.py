"""固定版本分析模板与授权派发。只通过tasks公开服务创建和批准任务。"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, or_, select, text

from app.core.exception_handlers import ApiError
from app.modules.agents.contracts import parse_plan
from app.modules.datasets.analysis import analysis_version
from app.modules.sources import query as source_query
from app.modules.sources import service as source_service
from app.modules.tasks.schemas import TaskCreate
from app.modules.tasks.service import (
    approve_task,
    create_task,
    scoring_result,
    task_result_states,
)
from app.modules.validation.plan import validate_plan_columns
from app.modules.workflows.models import AnalysisWorkflow, WorkflowRun
from app.modules.workflows.periods import freeze_periods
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
        (
            template["plan"].get("analysis_kind") != "analytics"
            and not template.get("rolling_period")
        )
        or template.get("related_inputs")
    ):
        raise ApiError(
            422,
            "workflow_version_policy_unsupported",
            "最新版本策略仅支持无关联表的通用分析或滚动期间销售分析",
        )
    if policy == "refresh_source" and template.get("related_inputs"):
        raise ApiError(
            422, "workflow_version_policy_unsupported", "来源刷新暂不支持关联表"
        )
    try:
        freeze_periods(template, datetime.now(UTC))
    except ValueError as error:
        raise ApiError(422, "workflow_period_invalid", str(error)) from None


async def refresh_recipe(session, owner_id, template, policy):
    template = dict(template)
    if policy != "refresh_source":
        template.pop("source_refresh", None)
        return template
    recipe = await source_query.snapshot_for_version(
        session, owner_id, UUID(template["dataset_version_id"])
    )
    if not recipe or not recipe.get("source_id"):
        raise ApiError(
            422,
            "workflow_source_refresh_unavailable",
            "来源版本没有可用且已确认的数据库查询快照",
        )
    source = await source_service.owned(session, owner_id, UUID(recipe["source_id"]))
    checked = source_query.validate_sql(recipe["sql"], source.allowed_tables)
    if set(checked.tables) != {
        (item["schema_name"], item["table_name"]) for item in recipe["tables"]
    }:
        raise ApiError(
            422, "workflow_source_refresh_unavailable", "查询快照与授权表不一致"
        )
    return {**template, "source_refresh": recipe}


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
            "rolling_period": data.rolling_period.model_dump()
            if data.rolling_period
            else None,
        }
        parse_plan(template["plan"])
        validate_version_policy(template, data.version_policy)
        template = await refresh_recipe(
            session, owner_id, template, data.version_policy
        )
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
        if not values or any(
            value is None for key, value in values.items() if key != "rolling_period"
        ):
            raise ApiError(422, "invalid_workflow_update", "请指定有效的更新字段")
        if values.get("max_runs", row.max_runs) < row.run_count:
            raise ApiError(
                409, "workflow_run_limit", "运行上限不能小于已接受的运行次数"
            )
        template = dict(row.template)
        if "rolling_period" in values:
            template["rolling_period"] = values.pop("rolling_period")
        policy = values.get("version_policy", row.version_policy)
        validate_version_policy(template, policy)
        row.template = await refresh_recipe(session, owner_id, template, policy)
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
            **freeze_periods(row.template, now),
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


async def require_report_binding(session, owner_id, workflow_id, report_id):
    """供看板使用的只读契约，不扩大报告/底层数据权限。调用方拥有事务。"""
    row = await owned(session, owner_id, workflow_id)
    if row.status == "archived":
        raise ApiError(409, "workflow_unavailable", "工作流已归档")
    if row.template.get("source_report_id") != str(report_id):
        raise ApiError(422, "dashboard_workflow_mismatch", "工作流与原始报告锚点不匹配")
    return row


async def dashboard_latest_report(session, owner_id, workflow_id, report_id):
    from app.modules.reports.service import dashboard_report_snapshot

    result = {
        "report": None,
        "resolved_report_id": None,
        "workflow_name": None,
        "workflow_run_id": None,
        "workflow_revision": None,
        "latest_run_status": None,
        "reason": None,
    }
    try:
        workflow = await require_report_binding(
            session, owner_id, workflow_id, report_id
        )
    except ApiError:
        return {**result, "reason": "workflow_unavailable"}
    result["workflow_name"] = workflow.name
    runs = list(
        await session.scalars(
            select(WorkflowRun)
            .where(WorkflowRun.workflow_id == workflow.id)
            .order_by(WorkflowRun.created_at.desc(), WorkflowRun.id.desc())
        )
    )
    states = await task_result_states(
        session, owner_id, [run.task_id for run in runs if run.task_id is not None]
    )
    for run in runs:
        task = states.get(run.task_id)
        if result["latest_run_status"] is None:
            result.update(
                workflow_run_id=str(run.id),
                workflow_revision=run.workflow_revision,
                latest_run_status=task["status"] if task else run.status,
            )
        if task is None or task["status"] != "succeeded" or run.status != "dispatched":
            continue
        result.update(
            workflow_run_id=str(run.id), workflow_revision=run.workflow_revision
        )
        if (
            task["review_mode"] != "dual"
            or task["approved_revision"] != task["plan_revision"]
            or not task["report_id"]
        ):
            return {**result, "reason": "report_unavailable"}
        candidate = task["report_id"]
        result["resolved_report_id"] = candidate
        snapshot = await dashboard_report_snapshot(session, owner_id, UUID(candidate))
        if snapshot is None:
            return {**result, "reason": "report_unavailable"}
        content = snapshot["content"]
        if (
            snapshot["task_id"] != str(task["id"])
            or snapshot["plan_revision"] != task["plan_revision"]
            or content.get("validation", {}).get("passed") is not True
            or content.get("verification", {}).get("status") != "passed"
        ):
            return {**result, "reason": "report_unavailable"}
        return {**result, "report": snapshot}
    return {**result, "reason": "workflow_no_success"}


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
    # 整次派发持有此run行锁；即使外部刷新超过lease，SKIP LOCKED也不能接管并双派发。
    async with factory() as fence, fence.begin():
        row = await fence.scalar(
            select(WorkflowRun)
            .where(
                WorkflowRun.id == claim["id"],
                WorkflowRun.status == "dispatching",
                WorkflowRun.dispatch_token == claim["token"],
            )
            .with_for_update()
        )
        if row is None:
            return
        workflow = await fence.get(AnalysisWorkflow, row.workflow_id)
        task_id, error_code = None, None
        try:
            template = dict(row.template)
            if template.get("execution_authorized") is not True:
                raise ApiError(409, "workflow_not_authorized", "运行没有执行授权")
            if template.get("version_policy") == "refresh_source":
                recipe = template.get("source_refresh") or {}
                if not recipe.get("source_id"):
                    raise ApiError(
                        422, "workflow_source_refresh_unavailable", "来源刷新配置已失效"
                    )
                async with factory() as source_session:
                    version = await source_query.freeze_query(
                        source_session,
                        workflow.owner_id,
                        UUID(recipe["source_id"]),
                        UUID(template["dataset_id"]),
                        recipe["sql"],
                        recipe["tables"],
                        settings,
                        idempotency_key="workflow-source-" + row.id.hex,
                    )
                template = {
                    **template,
                    "dataset_version_id": str(version.id),
                    "resolved_version_id": str(version.id),
                }
                row.template = template
                try:
                    validate_plan_columns(
                        parse_plan(template["plan"]), version.profile, {}
                    )
                except ValueError, TypeError, KeyError:
                    raise ApiError(
                        422,
                        "workflow_columns_changed",
                        "来源刷新后的字段与已确认分析计划不匹配",
                    ) from None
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
                frozen_plan = parse_plan(template["plan"])
                task, _ = await create_task(
                    session,
                    workflow.owner_id,
                    data,
                    "workflow-" + row.id.hex,
                    evaluation_plan=frozen_plan,
                    max_open_tasks=settings.user_max_open_tasks,
                    settings=settings,
                )
                task_id = task.id
                await approve_task(
                    session,
                    workflow.owner_id,
                    task.id,
                    1,
                    expected_plan=frozen_plan,
                    expected_input=data,
                )
        except ApiError as error:
            error_code = (
                "workflow_task_changed"
                if error.code == "task_approval_changed"
                else error.code
            )
        except Exception:
            error_code = "workflow_dispatch_failed"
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
