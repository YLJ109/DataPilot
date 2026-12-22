import asyncio
import logging
import time
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import func, update

from app.modules.agents.contracts import (
    AnalysisResult,
    Proposal,
    VerificationResult,
    parse_plan,
)
from app.modules.agents.runtime import run_role
from app.modules.artifacts.service import get_file_source
from app.modules.datasets.analysis import analysis_version, read_analysis_rows
from app.modules.execution.client import claim_execution_lease, execute
from app.modules.knowledge.services.analysis import (
    analysis_evidence,
    check_analysis_sources,
)
from app.modules.reports.service import publish_report
from app.modules.tasks.billing import reserve, settle
from app.modules.tasks.conversation import append_message, conversation_messages
from app.modules.tasks.errors import LeaseLost, StepFailed
from app.modules.tasks.models import AnalysisTask, TaskStep
from app.modules.tasks.repository import (
    fail_step,
    finish_step,
    insert_event,
    list_succeeded_steps,
    lock_fenced_task,
    retry_generation,
    start_step,
    summarize_usage,
)
from app.modules.validation.checks import (
    check_claims,
    has_verified_execution,
    independent_check,
    render_claims,
)

logger = logging.getLogger(__name__)


async def execute_pipeline(session_factory, settings, claim, checkpointer):
    async with session_factory() as session:
        task = await session.get(AnalysisTask, claim.id)
        pending_source = task.source_id is not None and task.dataset_version_id is None
        if task.dataset_version_id is None and not pending_source:
            raise StepFailed(
                "legacy_task", "旧任务没有冻结数据版本，请保留记录并新建分析"
            )
        version = None if pending_source else await analysis_version(
            session, claim.owner_id, task.dataset_id, task.dataset_version_id
        )
        profile = version.profile if version is not None else {}
        source_id = task.source_id
        related_profiles, related_sources = {}, {}
        for item in task.related_inputs:
            related = await analysis_version(
                session,
                claim.owner_id,
                UUID(item["dataset_id"]),
                UUID(item["version_id"]),
            )
            related_profiles[item["version_id"]] = related.profile
            related_sources[item["version_id"]] = await get_file_source(
                session, claim.owner_id, related.artifact_id, settings.storage_dir
            )
        related_inputs = list(task.related_inputs)
        source = None if version is None else await get_file_source(
            session, claim.owner_id, version.artifact_id, settings.storage_dir
        )
        revision, approved, plan = task.plan_revision, task.approved_revision, task.plan
        review_mode = task.review_mode
        version_id, knowledge_ids = (
            task.dataset_version_id,
            list(task.knowledge_version_ids),
        )
        done = await list_succeeded_steps(session, claim.id)
        retry_no = await retry_generation(session, claim.id)
        conversation = await conversation_messages(session, task)
        done = {
            number: saved
            for number, saved in done.items()
            if saved.kind not in {"analysis", "verification", "repair"}
            or (saved.input_payload or {}).get("retry_generation", 0) == retry_no
        }
    offset = revision * 100
    if retry_no and (plan or {}).get("analysis_kind") == "analytics" and plan.get("operation") == "describe":
        # An explicit user retry may upgrade old cached statistics, without
        # rewriting the old attempts or changing the approved plan/revision.
        cached = done.get(offset + 3)
        columns = (cached.output_payload or {}).get("columns") if cached else None
        if cached and (not isinstance(columns, dict) or not columns or any(
            not isinstance(column, dict) or not {"sum", "non_empty_count", "distinct_count"} <= set(column)
            for column in columns.values()
        )):
            done.pop(offset + 3, None)
            done.pop(offset + 4, None)
        cached_validation = done.get(offset + 4)
        if cached_validation and not {"describe_source_counts", "describe_numeric_sum", "describe_mean_denominator"} <= set(
            (cached_validation.output_payload or {}).get("checks", {})
        ):
            done.pop(offset + 4, None)

    async def step(number, kind, operation):
        number += offset
        if number in done:
            return done[number].output_payload
        async with session_factory() as session:
            attempt_no = await start_step(
                session,
                claim.id,
                claim.fencing_token,
                step_no=number,
                kind=kind,
                input_payload={
                    "revision": revision,
                    "dataset_version_id": str(version_id),
                    "retry_generation": retry_no,
                },
            )
        started = time.monotonic()
        context = "task_id=%s revision=%s step=%s kind=%s attempt=%s fence=%s"
        values = (claim.id, revision, number, kind, attempt_no, claim.fencing_token)
        logger.info(context + " status=started", *values)
        try:
            result = await operation()
        except asyncio.CancelledError:
            logger.info(context + " status=interrupted", *values)
            raise
        except Exception as error:
            code = getattr(error, "code", None) or "step_failed"
            message = getattr(error, "message", "步骤执行失败，请查看服务日志")
            async with session_factory() as session:
                await fail_step(
                    session,
                    claim.id,
                    claim.fencing_token,
                    step_no=number,
                    error_code=code,
                    error_message=message,
                )
            logger.warning(context + " status=failed code=%s duration_ms=%.1f", *values, code,
                           (time.monotonic() - started) * 1000)
            raise
        async with session_factory() as session:
            await finish_step(
                session,
                claim.id,
                claim.fencing_token,
                step_no=number,
                output_payload=result,
            )
        logger.info(context + " status=succeeded duration_ms=%.1f", *values,
                    (time.monotonic() - started) * 1000)
        return result

    async def role(name, schema, payload, attempt=1):
        # 人工重试开启新角色线程；租约恢复仍复用原线程，总调用预算不重置。
        attempt += retry_no * 2

        async def reserve_call(kind):
            async with session_factory() as session, session.begin():
                current = await lock_fenced_task(session, claim.id, claim.fencing_token)
                if current is None:
                    raise LeaseLost
                field = "model_call_count" if kind == "model" else "tool_call_count"
                limit = (
                    settings.task_max_model_calls
                    if kind == "model"
                    else settings.task_max_tool_calls
                )
                if getattr(current, field) >= limit:
                    raise StepFailed("call_budget_exceeded", "任务调用预算已用完")
                reservation = (
                    await reserve(
                        session, current, settings, role=name, revision=revision
                    )
                    if kind == "model"
                    else None
                )
                setattr(current, field, getattr(current, field) + 1)
                return reservation

        async def record_usage(data):
            async with session_factory() as session, session.begin():
                # 已发出的供应商请求即使丢失租约，仍需要对账；业务发布另受 fencing 约束。
                await session.get(AnalysisTask, claim.id, with_for_update=True)
                await settle(
                    session,
                    claim.id,
                    data.get("reservation_id"),
                    data.get("usage"),
                    data.get("model"),
                )
                await insert_event(
                    session,
                    claim.id,
                    "model_usage",
                    {**data, "role": name, "revision": revision, "attempt": attempt},
                )

        return await run_role(
            settings,
            session_factory,
            checkpointer,
            task_id=claim.id,
            owner_id=claim.owner_id,
            dataset_id=claim.dataset_id,
            dataset_version_id=version_id,
            role=name,
            revision=revision,
            attempt=attempt,
            payload=payload,
            schema=schema,
            reserve_call=reserve_call,
            execute_code=execute_code if name == "analyst" and not is_analytics else None,
            execute_analytics=execute_analytics if name == "analyst" and is_analytics else None,
            record_usage=record_usage,
        )

    async def execute_code(code):
        from hashlib import sha256

        identifier = f"{claim.id.hex}-r{revision}-f{claim.fencing_token}-c{sha256(code.encode()).hexdigest()[:16]}"
        try:
            result = await execute(settings, identifier, rows, plan, code=code)
            checks = await asyncio.to_thread(independent_check, rows, plan, result)
            if not checks["passed"]:
                return {"error": "计算与独立核算不一致", "checks": checks}
            return {
                "verified": True,
                "execution_id": identifier,
                # 数值核算允许分组重排；引用索引必须始终绑定管线的统一结果。
                "calculation": calculation,
                "validation": checks,
            }
        except (ValueError, KeyError, TypeError, ArithmeticError, StepFailed) as error:
            return {"error": getattr(error, "message", "计算结果格式或内容无效")}

    async def execute_analytics():
        result = await calculate_analytics()
        from app.modules.analytics.validation import validate_result

        checks = await asyncio.to_thread(validate_result, rows, plan, result)
        if not checks["passed"]:
            return {"error": "通用分析程序不变量检查未通过", "validation": checks}
        return {"verified": True, "calculation": result, "validation": checks}

    async def calculate_analytics():
        from app.modules.analytics import service as analytics

        try:
            result = await asyncio.to_thread(getattr(analytics, plan["operation"]), rows, plan["parameters"])
            if related_inputs:
                result["limitations"] = [*result["limitations"], "本计划仅使用冻结主表，未合并已绑定的关联表。"]
            return result
        except (ValueError, ArithmeticError) as error:
            raise StepFailed("analytics_not_computable", str(error)) from None

    async def retrieve():
        from app.modules.rag.embeddings import track_embedding_usage

        async def reserve_embedding(input_tokens):
            async with session_factory() as session, session.begin():
                current = await lock_fenced_task(session, claim.id, claim.fencing_token)
                if current is None:
                    raise LeaseLost
                return await reserve(
                    session,
                    current,
                    settings,
                    role="retrieval",
                    revision=revision,
                    embeddings=True,
                    input_tokens=input_tokens,
                )

        async def settle_embedding(identifier, usage):
            async with session_factory() as session, session.begin():
                await session.get(AnalysisTask, claim.id, with_for_update=True)
                await settle(
                    session,
                    claim.id,
                    identifier,
                    usage,
                    settings.bailian_embedding_model,
                )

        with track_embedding_usage(reserve_embedding, settle_embedding):
            items = await analysis_evidence(
                session_factory,
                settings,
                claim.owner_id,
                claim.dataset_id,
                knowledge_ids,
                claim.question,
            )
        return {"items": items}

    is_analytics = (plan or {}).get("analysis_kind") == "analytics"
    if pending_source:
        from app.modules.tasks.source_query import run_source_stage

        await run_source_stage(session_factory, settings, claim, source_id=source_id,
                               revision=revision, approved=approved, plan=plan,
                               conversation=conversation, step=step, role=role)
        return
    if approved == revision and not is_analytics:
        # 执行器不可用时先停止，不先支付检索/模型费用。
        await claim_execution_lease(settings, claim.id.hex, claim.fencing_token)
    evidence = (await step(1, "retrieval", retrieve))["items"]

    def validated_plan(value):
        parsed = parse_plan(value)
        from app.modules.validation.plan import validate_plan_columns

        try:
            validate_plan_columns(parsed, profile, related_profiles)
        except ValueError as error:
            raise StepFailed("invalid_plan", str(error)) from None
        if not set(parsed.evidence_ids) <= {item["id"] for item in evidence}:
            raise StepFailed("invalid_plan", "分析计划引用了当前资料中不存在的知识证据")
        return parsed

    if approved != revision:
        async def propose():
            if not related_inputs and not evidence and (revision == 1 or retry_no):
                from app.modules.analytics.service import explicit_group_sum

                params = explicit_group_sum(claim.question, profile["columns"])
                if params:
                    proposal = Proposal(status="ready", plan={
                        "analysis_kind": "analytics", "operation": "group_sum", "parameters": params,
                    })
                    return {"data": proposal.model_dump(mode="json"), "method": "explicit_group_sum"}
            return await role(
                "planner",
                Proposal,
                {
                    "question": claim.question,
                    "conversation": conversation,
                    "profile": profile,
                    "related_profiles": related_profiles,
                    "evidence": evidence,
                },
            )

        proposal = await step(2, "planning", propose)
        data = proposal["data"]
        if data["plan"]:
            validated_plan(data["plan"])
        async with session_factory() as session, session.begin():
            current = await lock_fenced_task(session, claim.id, claim.fencing_token)
            if current is None:
                raise LeaseLost
            current.plan = data["plan"]
            current.result = {
                "analysis_kind": "analytics"
                if (data["plan"] or {}).get("analysis_kind") == "analytics"
                else "sales",
                "questions": data["questions"],
                "conflicts": data.get("conflicts", []),
                "evidence": evidence,
            }
            current.status = (
                "awaiting_approval" if data["status"] == "ready" else "awaiting_input"
            )
            current.phase = "approval" if data["status"] == "ready" else "clarification"
            current.lease_owner = None
            current.lease_expires_at = None
            await insert_event(
                session, claim.id, current.status, {"revision": revision}
            )
            if data["status"] != "ready":
                await append_message(
                    session,
                    claim.id,
                    "assistant",
                    "\n".join(
                        [
                            *(
                                "口径冲突：" + item
                                for item in data.get("conflicts", [])
                            ),
                            *data["questions"],
                        ]
                    ),
                    revision,
                )
            else:
                await append_message(
                    session,
                    claim.id,
                    "system",
                    "分析计划已生成，请核对并确认执行。",
                    revision,
                    plan=data["plan"],
                )
        return

    validated_plan(plan)
    rows = await asyncio.to_thread(read_analysis_rows, source)
    from app.modules.execution.joins import prepare_rows

    related_rows = {
        identifier: await asyncio.to_thread(read_analysis_rows, value)
        for identifier, value in related_sources.items() if not is_analytics
    }
    rows, join_validation = await asyncio.to_thread(
        prepare_rows, rows, related_rows, [] if is_analytics else plan.get("joins", [])
    )
    execution_id = f"{claim.id.hex}-r{revision}-f{claim.fencing_token}"
    calculation = await step(
        3, "calculation", calculate_analytics if is_analytics else lambda: execute(settings, execution_id, rows, plan)
    )

    async def validate():
        if is_analytics:
            from app.modules.analytics.validation import validate_result
            result = await asyncio.to_thread(validate_result, rows, plan, calculation)
        else:
            result = await asyncio.to_thread(independent_check, rows, plan, calculation)
        if not result["passed"]:
            raise StepFailed("validation_failed", "独立数值核算不一致，报告未发布")
        return result

    validation = await step(4, "validation", validate)
    if not is_analytics and "recomputed" not in validation:
        # 旧步骤仍保留；为旧任务补充新版公开核算证据，不覆盖历史记录。
        validation = await validate()
    payload = {
        "question": claim.question,
        "plan": plan,
        "calculation": calculation,
        "join_validation": join_validation,
        "evidence": evidence,
        "result_contract": {
            "reference_order": "所有groups.N、trend.N引用均绑定calculation原始数组顺序。execute_analysis核算通过后返回相同的权威calculation；可以按变化幅度挑选分组，但必须回到权威数组确定该分组的索引，不能引用自定义排序后的索引。",
            "sandbox_calculator": "沙箱已有只读/app/calculator.py，公开calculate(rows, plan)支持计划的全部标准指标、统计和趋势。可用runpy.run_path加载并调用，读取stdin真实输入后输出{result: calculate(rows, plan)}；需要扩展时仍可编写标准库代码，但不得复制calculation或核算反馈数值作为结果。",
            "trend_instructions": "calculate已支持plan.trend。先按原始记录日期确定比较期间，再聚合日/月/周桶；周一为周开始，桶起始日允许早于期间开始（例如4月1日的周起始为3月30日），不能再用桶日期过滤掉有效记录。只保留有有效记录的桶，不虚构补零；标准计划无需覆盖计算器的trend。",
            "statistics_instructions": "statistics必须按计划字段计算全部八项：sales金额列求和，refunds为refund_column求和，deductions为subtract_columns求和，net_sales=sales-refunds-deductions，orders按order_column去重，row_count为行数，average_order=net_sales/orders并保留两位，refund_rate=refunds/sales保留Decimal除法精度。即使当前metric_kind=sales，也必须读取计划明确指定的退款/优惠字段，不能把它们设成零；未配置订单字段时orders=0、average_order=null。先执行完整过滤再计算，所有统计必须来自rows。顶层baseline_count/comparison_count始终是各期行数，不是当前指标值；currency始终为plan.currency，unit才在orders时为笔、refund_rate时为比例，其他指标为plan.currency。",
            "instructions": "执行工具必须根据stdin的rows和plan完整计算，stdout输出result对象，形状与calculation一致。统计指标见plan.metric_kind。delta=对比期-基期；growth_rate=delta/基期；分组contribution=该组delta/总delta，绝不能除以基期金额。非可加指标average_order/refund_rate的贡献率为null。使用Decimal；金额保留两位，增长率/退款率/贡献率保留Decimal除法精度并用str序列化，严禁转float或预先round。比例是小数比值，不乘100。零分母返回null；不要直接复制已知合计作为执行结果。"
        },
    }
    if is_analytics:
        payload["result_contract"] = {
            "instructions": "必须调用execute_analytics获得确认计划的实际结果；字段路径以calculation对象为根，可用JSON Pointer引用中文/含点字段。有限程序不变量不是完整独立统计核算；必须披露结果limitations、排除记录、相关不代表因果、异常不等于错误、预测留出误差不代表未来保证。",
        }
    candidate = await step(
        5, "analysis", lambda: role("analyst", AnalysisResult, payload)
    )
    execution_tool = "execute_analytics" if is_analytics else "execute_analysis"
    if not has_verified_execution(candidate, tool_name=execution_tool):
        raise StepFailed(
            "analysis_not_executed", "分析 Agent 未提交经过独立核算的执行结果"
        )
    if review_mode == "single":
        if check_claims(candidate["data"], calculation, evidence):
            raise StepFailed("claim_validation_failed", "单 Agent 结果引用校验未通过")
        async with session_factory() as session, session.begin():
            current = await lock_fenced_task(session, claim.id, claim.fencing_token)
            if current is None:
                raise LeaseLost
            current.result = {
                "experimental": True,
                "calculation": calculation,
                "analysis": render_claims(candidate["data"], calculation),
                "evidence": evidence,
                "validation": validation,
            }
            current.status = "succeeded"
            current.phase = "completed"
            current.finished_at = datetime.now(timezone.utc)
            current.lease_owner = None
            current.lease_expires_at = None
            await insert_event(session, claim.id, "experiment_completed", {})
        return
    verification = None
    for repair in range(2):
        issues = check_claims(candidate["data"], calculation, evidence)
        verification = await step(
            6 + repair * 2,
            "verification",
            lambda: role(
                "verifier",
                VerificationResult,
                {
                    **payload,
                    "candidate": candidate["data"],
                    "independent_validation": validation,
                    "program_issues": issues,
                },
                repair + 1,
            ),
        )
        if verification["data"]["status"] == "passed" and not issues:
            break
        if repair == 1:
            review_issues = verification["data"]["issues"]
            if (is_analytics and plan.get("operation") == "describe" and validation["passed"]
                and not issues and review_issues and all(
                    item["category"] in {"definition", "missing_evidence"} for item in review_issues
                )):
                questions = ["请补充业务定义或依据后继续；本次基础计算已保留，报告尚未发布。",
                             *dict.fromkeys(item["message"].strip() for item in review_issues if item["message"].strip())]
                async with session_factory() as session, session.begin():
                    current = await lock_fenced_task(session, claim.id, claim.fencing_token)
                    if current is None:
                        raise LeaseLost
                    current.status, current.phase = "awaiting_input", "clarification"
                    current.result = {"analysis_kind": "analytics", "questions": questions, "conflicts": []}
                    current.error_code = current.finished_at = None
                    current.lease_owner = current.lease_expires_at = None
                    await insert_event(session, claim.id, "awaiting_input", {
                        "revision": revision, "reason": "verification_definition_required",
                    })
                    await append_message(session, claim.id, "assistant", "\n".join(questions), revision)
                return
            raise StepFailed(
                "verification_failed", "独立复核未通过；保留问题和候选结果，未发布报告"
            )
        candidate = await step(
            7,
            "repair",
            lambda: role(
                "analyst",
                AnalysisResult,
                {
                    **payload,
                    "previous": candidate["data"],
                    "previous_tool_calls": candidate.get("tool_calls", []),
                    "issues": verification["data"]["issues"],
                    "program_issues": issues,
                },
                2,
            ),
        )
        if not has_verified_execution(candidate, tool_name=execution_tool):
            raise StepFailed(
                "repair_not_executed", "修正结果未经独立执行核算，报告未发布"
            )

    publication_step = offset + 9
    async with session_factory() as session:
        await start_step(
            session, claim.id, claim.fencing_token, step_no=publication_step,
            kind="publication", input_payload={"revision": revision, "dataset_version_id": str(version_id), "retry_generation": retry_no},
        )
    async with session_factory() as session, session.begin():
        current = await lock_fenced_task(session, claim.id, claim.fencing_token)
        if current is None:
            raise LeaseLost
        current.phase = "publishing"
    try:
        content = {
            "analysis_kind": "analytics" if is_analytics else "sales",
            "dataset_id": str(claim.dataset_id),
            "dataset_version_id": str(version_id),
            "source_sha256": source.sha256,
            "related_inputs": [] if is_analytics else related_inputs,
            "related_sha256": {
                identifier: value.sha256 for identifier, value in related_sources.items() if not is_analytics
            },
            "join_validation": join_validation,
            "knowledge_version_ids": knowledge_ids,
            "question": claim.question,
            "plan": plan,
            "calculation": calculation,
            "validation": validation,
            "verification": verification["data"],
            "analysis": render_claims(candidate["data"], calculation),
            "evidence": evidence,
            "model": candidate["model"],
            "cost_cents": None,
        }
        async with session_factory() as session, session.begin():
            current = await lock_fenced_task(session, claim.id, claim.fencing_token)
            if (
                current is None
                or current.approved_revision != revision
                or current.plan_revision != revision
            ):
                raise LeaseLost
            await check_analysis_sources(
                session, claim.owner_id, claim.dataset_id, knowledge_ids, for_update=True
            )
            content["usage"] = await summarize_usage(
                session, claim.id, current.model_call_count
            )
            content["cost_cents"] = content["usage"]["cost_cents"]
            if (
                current.budget_cents
                and content["usage"]["reserved_cost_cents"] > current.budget_cents
            ):
                raise StepFailed(
                    "cost_budget_exceeded", "供应商回传用量超过预留，已停止报告发布"
                )
            report = await publish_report(
                session,
                owner_id=claim.owner_id,
                task_id=claim.id,
                revision=revision,
                content=content,
            )
            await session.execute(
                update(TaskStep).where(
                    TaskStep.task_id == claim.id,
                    TaskStep.step_no == publication_step,
                    TaskStep.status == "running",
                ).values(status="succeeded", output_payload={"report_id": str(report.id)}, finished_at=func.now())
            )
            await insert_event(session, claim.id, "step_succeeded", {"step_no": publication_step})
            current.result = {"report_id": str(report.id)}
            current.status = "succeeded"
            current.phase = "completed"
            current.finished_at = datetime.now(timezone.utc)
            current.lease_owner = None
            current.lease_expires_at = None
            await insert_event(
                session, claim.id, "report_ready", {"report_id": str(report.id)}
            )
            await append_message(
                session,
                claim.id,
                "assistant",
                "\n".join(item["text"] for item in content["analysis"]["claims"]),
                revision,
                report_id=str(report.id),
            )
    except (LeaseLost, asyncio.CancelledError):
        raise
    except Exception as error:
        import traceback
        from pathlib import Path

        from app.modules.agents.runtime import exception_type_chain

        code = getattr(error, "code", None) or "report_publish_failed"
        message = getattr(error, "message", "报告保存未完成，计算和复核记录已保留，请查看运行详情后重试。")
        async with session_factory() as session:
            await fail_step(
                session, claim.id, claim.fencing_token, step_no=publication_step,
                error_code=code, error_message=message,
            )
        frames = traceback.extract_tb(error.__traceback__)[-6:]
        logger.warning("task_id=%s revision=%s publication_failed type_chain=%s locations=%s",
                       claim.id, revision, "->".join(exception_type_chain(error)),
                       ",".join(f"{Path(frame.filename).name}:{frame.lineno}:{frame.name}" for frame in frames))
        if getattr(error, "code", None):
            raise
        raise StepFailed(code, message) from None
