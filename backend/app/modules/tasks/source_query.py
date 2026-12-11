"""Confirmed source SQL uses the existing task budget, steps and fencing."""

from app.core.exception_handlers import ApiError
from app.modules.agents.contracts import SourceQueryPlan, SourceQueryProposal
from app.modules.sources.query import owned_metadata, validate_sql
from app.modules.tasks.conversation import append_message
from app.modules.tasks.errors import LeaseLost, StepFailed
from app.modules.tasks.repository import insert_event, lock_fenced_task


def validate_query_plan(value, allowed_tables):
    plan = SourceQueryPlan.model_validate(value)
    query = validate_sql(plan.sql, allowed_tables)
    declared = [(item.schema_name, item.table_name) for item in plan.tables]
    if len(set(declared)) != len(declared) or set(declared) != set(query.tables):
        raise ApiError(422, "query_table_mismatch", "计划物理表列表与SQL实际引用不一致")
    return plan


async def run_source_stage(session_factory, settings, claim, *, source_id, revision,
                           approved, plan, conversation, step, role):
    async with session_factory() as session:
        metadata = await owned_metadata(session, claim.owner_id, source_id, settings)
    if approved != revision:
        proposal = await step(1, "source_planning", lambda: role(
            "source_planner", SourceQueryProposal,
            {"question": claim.question, "conversation": conversation, "tables": metadata},
        ))
        data = proposal["data"]
        if data.get("plan"):
            validate_query_plan(data["plan"], metadata)
        async with session_factory() as session, session.begin():
            current = await lock_fenced_task(session, claim.id, claim.fencing_token)
            if current is None:
                raise LeaseLost
            current.plan = data.get("plan")
            current.result = {"analysis_kind": "source_query", "questions": data["questions"]}
            current.status = "awaiting_approval" if data["status"] == "ready" else "awaiting_input"
            current.phase = "query_approval" if data["status"] == "ready" else "query_clarification"
            current.lease_owner = None
            current.lease_expires_at = None
            await insert_event(session, claim.id, current.status, {"revision": revision})
            await append_message(session, claim.id, "assistant",
                                 "请确认查询SQL与读取范围；确认后将冻结结果，再规划具体分析。" if data["status"] == "ready" else "\n".join(data["questions"]),
                                 revision, **({"plan": data["plan"]} if data.get("plan") else {}))
        return
    parsed = validate_query_plan(plan, metadata)

    async def snapshot():
        from app.modules.sources.query import freeze_query

        async with session_factory() as session:
            version = await freeze_query(session, claim.owner_id, source_id, claim.dataset_id,
                                         parsed.sql, [item.model_dump() for item in parsed.tables], settings,
                                         idempotency_key=f"task:{claim.id}:query:r{revision}")
        if version.status != "ready":
            raise StepFailed("source_snapshot_not_ready", "查询快照尚未完成受控解析")
        return {"dataset_version_id": str(version.id)}

    frozen = await step(2, "source_snapshot", snapshot)
    from uuid import UUID

    from app.modules.datasets.analysis import analysis_version

    async with session_factory() as session, session.begin():
        current = await lock_fenced_task(session, claim.id, claim.fencing_token)
        if current is None:
            raise LeaseLost
        # 绑定必须与确认的SQL revision保持一致，恢复不重置预算或历史步骤。
        if current.approved_revision != revision or current.plan != plan:
            raise LeaseLost
        version = await analysis_version(session, claim.owner_id, claim.dataset_id, UUID(frozen["dataset_version_id"]))
        current.dataset_version_id = version.id
        current.plan_revision += 1
        current.approved_revision, current.plan, current.result = None, None, None
        current.status, current.phase = "pending", "planning"
        current.lease_owner, current.lease_expires_at = None, None
        await append_message(session, claim.id, "system", "已按确认SQL冻结查询结果，接下来生成分析计划供再次确认。", current.plan_revision)
        await insert_event(session, claim.id, "source_snapshot_frozen", frozen)
