from uuid import UUID

from sqlalchemy import func, or_, select, text

from app.core.exception_handlers import ApiError
from app.modules.datasets.analysis import analysis_version
from app.modules.evaluations.models import EvaluationRun, EvaluationSuite
from app.modules.evaluations.schemas import EvaluationCase
from app.modules.evaluations.scoring import (
    collaboration_result,
    collaboration_summary,
    score_artifact,
)
from app.modules.knowledge.services.analysis import check_analysis_sources
from app.modules.tasks.repository import list_steps, retry_generation, summarize_usage
from app.modules.tasks.schemas import TaskCreate
from app.modules.tasks.service import (
    create_task,
    prepare_evaluation_task,
    scoring_result,
)


async def create_suite(data, owner_id, session):
    async with session.begin():
        for case in data.cases:
            if case.compare_rag and not case.knowledge_version_ids:
                raise ApiError(422, "missing_rag_sources", "RAG 对照需要冻结知识版本")
            version = await analysis_version(
                session, owner_id, case.dataset_id, case.dataset_version_id
            )
            from app.modules.validation.plan import validate_plan_columns

            profiles = {}
            for item in case.related_inputs:
                related = await analysis_version(
                    session, owner_id, item.dataset_id, item.version_id
                )
                profiles[str(item.version_id)] = related.profile
            try:
                validate_plan_columns(case.plan, version.profile, profiles)
            except ValueError as error:
                raise ApiError(422, "invalid_columns", str(error)) from None
            await check_analysis_sources(
                session, owner_id, case.dataset_id, case.knowledge_version_ids
            )
        suite = EvaluationSuite(
            owner_id=owner_id,
            name=data.name,
            cases=[item.model_dump(mode="json") for item in data.cases],
        )
        session.add(suite)
        await session.flush()
        return {"id": suite.id, "name": suite.name, "case_count": len(suite.cases)}


async def list_suites(owner_id, session, page=1):
    total = await session.scalar(
        select(func.count())
        .select_from(EvaluationSuite)
        .where(EvaluationSuite.owner_id == owner_id)
    )
    suites = await session.scalars(
        select(EvaluationSuite)
        .where(EvaluationSuite.owner_id == owner_id)
        .order_by(EvaluationSuite.created_at.desc(), EvaluationSuite.id.desc())
        .offset((page - 1) * 20)
        .limit(20)
    )
    return {
        "items": [
            {
                "id": item.id,
                "name": item.name,
                "case_count": len(item.cases),
                "job_count": sum(
                    4 if case.get("compare_rag") else 2 for case in item.cases
                ),
                "created_at": item.created_at,
            }
            for item in suites
        ],
        "total": total,
        "page": page,
        "page_size": 20,
    }


async def read_suite(suite_id, owner_id, session):
    suite = await session.scalar(
        select(EvaluationSuite).where(
            EvaluationSuite.id == suite_id, EvaluationSuite.owner_id == owner_id
        )
    )
    if suite is None:
        raise ApiError(404, "suite_not_found", "题集不存在")
    return {"name": suite.name, "cases": suite.cases}


async def list_runs(suite_id, owner_id, session):
    rows = await session.scalars(
        select(EvaluationRun)
        .where(EvaluationRun.suite_id == suite_id, EvaluationRun.owner_id == owner_id)
        .order_by(EvaluationRun.created_at.desc())
        .limit(50)
    )
    return [{"id": row.id, "created_at": row.created_at} for row in rows]


async def start_run(suite_id, owner_id, session, idempotency_key, max_open_tasks=300):
    async with session.begin():
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"eval:{owner_id}:{idempotency_key}"},
        )
        suite = await session.scalar(
            select(EvaluationSuite).where(
                EvaluationSuite.id == suite_id, EvaluationSuite.owner_id == owner_id
            )
        )
        if suite is None:
            raise ApiError(404, "suite_not_found", "题集不存在")
        record = await session.scalar(
            select(EvaluationRun).where(
                EvaluationRun.owner_id == owner_id,
                EvaluationRun.idempotency_key == idempotency_key,
            )
        )
        if record is not None and record.suite_id != suite_id:
            raise ApiError(409, "idempotency_conflict", "请求标识已用于不同题集")
        if record is None:
            record = EvaluationRun(
                owner_id=owner_id, suite_id=suite_id, idempotency_key=idempotency_key
            )
            session.add(record)
            await session.flush()
        run_id, cases = record.id, list(suite.cases)
    jobs = []
    for index, raw in enumerate(cases):
        case = EvaluationCase.model_validate(raw)
        for rag in (
            (True, False) if case.compare_rag else (bool(case.knowledge_version_ids),)
        ):
            plan = case.plan.model_copy(
                update={"evidence_ids": case.plan.evidence_ids if rag else []}
            )
            for mode in ("single", "dual"):
                task, _ = await create_task(
                    session,
                    owner_id,
                    TaskCreate(
                        question=case.question,
                        dataset_id=case.dataset_id,
                        dataset_version_id=case.dataset_version_id,
                        knowledge_version_ids=case.knowledge_version_ids if rag else [],
                        related_inputs=case.related_inputs,
                        review_mode=mode,
                    ),
                    f"eval-{run_id.hex}-{index}-{mode}-{int(rag)}",
                    evaluation_plan=plan,
                    max_open_tasks=max_open_tasks,
                )
                await prepare_evaluation_task(session, owner_id, task.id, plan)
                jobs.append(
                    {
                        "case_index": index,
                        "mode": mode,
                        "rag": rag,
                        "task_id": str(task.id),
                    }
                )
                async with session.begin():
                    record = await session.scalar(
                        select(EvaluationRun)
                        .where(EvaluationRun.id == run_id)
                        .with_for_update()
                    )
                    if not any(item["task_id"] == str(task.id) for item in record.jobs):
                        record.jobs = [*record.jobs, jobs[-1]]
    async with session.begin():
        record = await session.get(EvaluationRun, run_id)
        record.jobs = jobs
    return {"id": run_id, "jobs": jobs}


async def read_run(run_id, owner_id, session):
    record = await session.scalar(
        select(EvaluationRun).where(
            EvaluationRun.id == run_id, EvaluationRun.owner_id == owner_id
        )
    )
    if record is None:
        raise ApiError(404, "evaluation_not_found", "评测运行不存在")
    suite = await session.get(EvaluationSuite, record.suite_id)
    scores = []
    for job in record.jobs:
        task, artifact = await scoring_result(session, owner_id, UUID(job["task_id"]))
        expected = suite.cases[job["case_index"]]
        steps = await list_steps(session, task.id)
        last_failure = next(
            (step for step in reversed(steps) if step.status == "failed"), None
        )
        quality = score_artifact(
            expected,
            artifact,
            task_status=task.status,
            error_code=task.error_code,
            error_message=last_failure.error_message if last_failure else None,
        )
        correct = quality["correct"] and task.status == (
            "failed" if expected.get("expected_error_code") else "succeeded"
        )
        usage = await summarize_usage(session, task.id, task.model_call_count)
        scores.append(
            {
                **job,
                "checks": quality,
                "status": task.status,
                "error_code": task.error_code,
                "collaboration": collaboration_result(
                    task, steps, artifact, await retry_generation(session, task.id)
                ),
                "correct": correct
                if task.status in {"succeeded", "failed", "cancelled"}
                else None,
                "model_calls": task.model_call_count,
                "tool_calls": task.tool_call_count,
                "cost_cents": usage["cost_cents"],
                "seconds": (task.finished_at - task.started_at).total_seconds()
                if task.started_at and task.finished_at
                else None,
            }
        )
    summary = {
        mode: {
            "total": len([row for row in scores if row["mode"] == mode]),
            "correct": sum(
                row["correct"] is True for row in scores if row["mode"] == mode
            ),
            "finished": sum(
                row["correct"] is not None for row in scores if row["mode"] == mode
            ),
        }
        for mode in ("single", "dual")
    }
    configurations = {}
    for row in scores:
        key = row["mode"] + (":rag" if row.get("rag") else ":no-rag")
        group = configurations.setdefault(
            key, {"total": 0, "finished": 0, "correct": 0}
        )
        group["total"] += 1
        group["finished"] += int(row["correct"] is not None)
        group["correct"] += int(row["correct"] is True)
    return {
        "configurations": configurations,
        "id": record.id,
        "suite_id": str(record.suite_id),
        "request_key": record.idempotency_key,
        "suite_name": suite.name,
        "scores": scores,
        "summary": summary,
        "collaboration": collaboration_summary(scores, [
            (index, rag)
            for index, case in enumerate(suite.cases)
            for rag in ((True, False) if case.get("compare_rag")
                        else (bool(case.get("knowledge_version_ids")),))
        ]),
        "expected_jobs": sum(
            4 if case.get("compare_rag") else 2 for case in suite.cases
        ),
    }


async def references_dataset(session, owner_id, dataset_id):
    return (
        await session.scalar(
            select(EvaluationSuite.id)
            .where(
                EvaluationSuite.owner_id == owner_id,
                or_(
                    EvaluationSuite.cases.contains([{"dataset_id": str(dataset_id)}]),
                    EvaluationSuite.cases.contains(
                        [{"related_inputs": [{"dataset_id": str(dataset_id)}]}]
                    ),
                ),
            )
            .limit(1)
        )
        is not None
    )
