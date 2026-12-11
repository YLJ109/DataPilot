"""真实隔离PG来源与持久派发；只生成已批准任务，不执行Agent或领取开发队列。"""

import asyncio
import os
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import asyncpg
import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr
from sqlalchemy import func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from task_support import PLAN

from app.core.config import Settings
from app.core.database import Base
from app.modules.agents.contracts import parse_plan
from app.modules.datasets.analysis import read_analysis_rows
from app.modules.datasets.models import Dataset, DatasetVersion
from app.modules.datasets.service import version_source
from app.modules.execution.calculator import calculate
from app.modules.identity.models import User
from app.modules.reports.service import publish_report
from app.modules.sources import query as source_query
from app.modules.sources import service as sources
from app.modules.sources.schemas import SourceCreate
from app.modules.tasks.models import AnalysisTask
from app.modules.tasks.schemas import PlanUpdate, TaskCreate
from app.modules.tasks.service import create_task, update_plan
from app.modules.workflows import service
from app.modules.workflows.models import WorkflowRun
from app.modules.workflows.schemas import WorkflowCreate

pytestmark = pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1",
    reason="真实独立PG来源及已提交隔离schema",
)


def test_refresh_source_new_versions_recovery_fencing_and_permission_boundaries(
    tmp_path, monkeypatch
):
    async def scenario():
        class AcceptanceClock(datetime):
            @classmethod
            def now(cls, tz=None):
                anchor = datetime(2026, 10, 1, tzinfo=UTC)
                return anchor.astimezone(tz) if tz else anchor.replace(tzinfo=None)

        monkeypatch.setattr(service, "datetime", AcceptanceClock)
        settings = Settings(
            storage_dir=tmp_path,
            worker_enabled=False,
            sources_encryption_key=SecretStr(Fernet.generate_key().decode()),
        )
        url = make_url(settings.database_url.get_secret_value())
        marker = uuid4().hex[:12]
        database, role, password, schema = (
            "dp_workflow_source_" + marker,
            "dp_workflow_ro_" + marker,
            secrets.token_urlsafe(24),
            "workflow_" + marker,
        )
        admin = await asyncpg.connect(
            url.set(drivername="postgresql", database="postgres").render_as_string(
                hide_password=False
            )
        )
        origin = None
        engine = create_async_engine(
            settings.database_url.get_secret_value(),
            hide_parameters=True,
            connect_args={"server_settings": {"search_path": f'"{schema}", public'}},
        )
        factory = async_sessionmaker(engine, expire_on_commit=False)
        try:
            await admin.execute(f'CREATE DATABASE "{database}"')
            await admin.execute(f"CREATE ROLE \"{role}\" LOGIN PASSWORD '{password}'")
            await admin.execute(
                f'ALTER ROLE "{role}" SET default_transaction_read_only=on'
            )
            origin = await asyncpg.connect(
                url.set(drivername="postgresql", database=database).render_as_string(
                    hide_password=False
                )
            )
            await origin.execute(
                "CREATE SCHEMA business; CREATE TABLE business.sales (\"日期\" date, \"金额\" numeric(12,2), \"区域\" text); INSERT INTO business.sales VALUES ('2026-04-01',100,'华东'),('2026-07-01',80,'华东')"
            )
            await origin.execute(
                f'GRANT USAGE ON SCHEMA business TO "{role}"; GRANT SELECT ON business.sales TO "{role}"'
            )
            settings.sources_allowed_hosts = (url.host,)
            async with engine.begin() as connection:
                await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
                await connection.run_sync(
                    lambda sync: Base.metadata.create_all(sync, checkfirst=False)
                )
                assert await connection.scalar(
                    text("SELECT 'users'::regclass::oid=to_regclass(:qualified)::oid"),
                    {"qualified": f'"{schema}".users'},
                )
            async with factory() as session, session.begin():
                owner = User(
                    email=marker + "@example.com", password_hash="synthetic-workflow"
                )
                session.add(owner)
                await session.flush()
                dataset = Dataset(owner_id=owner.id, name="来源刷新合成数据")
                session.add(dataset)
                await session.flush()
            async with factory() as session:
                source = await sources.save_source(
                    session,
                    owner.id,
                    SourceCreate(
                        name="只读合成来源",
                        host=url.host,
                        port=url.port or 5432,
                        database=database,
                        username=role,
                        password=password,
                        ssl_mode="disable",
                        allowed_tables=[
                            {"schema_name": "business", "table_name": "sales"}
                        ],
                    ),
                    settings,
                )
                original = await source_query.freeze_query(
                    session,
                    owner.id,
                    source.id,
                    dataset.id,
                    "SELECT * FROM business.sales",
                    [{"schema_name": "business", "table_name": "sales"}],
                    settings,
                    idempotency_key="initial-approved-source",
                )
                seed, _ = await create_task(
                    session,
                    owner.id,
                    TaskCreate(
                        question="比较原固定期间的销售额",
                        dataset_id=dataset.id,
                        dataset_version_id=original.id,
                    ),
                    "published-source-template",
                    evaluation_plan=parse_plan(PLAN),
                )
            # 受控的已发布模板夹具，只验证持久调度，不冒充真实模型生成质量。
            async with factory() as session, session.begin():
                task = await session.get(AnalysisTask, seed.id)
                task.status, task.approved_revision = "succeeded", task.plan_revision
                report = await publish_report(
                    session,
                    owner_id=owner.id,
                    task_id=task.id,
                    revision=task.plan_revision,
                    content={
                        "dataset_id": str(dataset.id),
                        "dataset_version_id": str(original.id),
                        "knowledge_version_ids": [],
                        "validation": {"passed": True},
                        "verification": {"status": "passed"},
                        "analysis": {"title": "受控成功来源"},
                    },
                )
                task.result = {"report_id": str(report.id)}
            async with factory() as session:
                workflow = await service.create(
                    session,
                    owner.id,
                    WorkflowCreate(
                        name="滚动并刷新",
                        source_task_id=seed.id,
                        version_policy="refresh_source",
                        rolling_period={
                            "unit": "month",
                            "count": 3,
                            "timezone": "Asia/Shanghai",
                        },
                        interval_minutes=15,
                        max_runs=10,
                    ),
                )
            assert workflow.template["source_refresh"]["source_id"] == str(source.id)

            async def enqueue(key):
                async with factory() as session:
                    accepted = await service.run_now(
                        session, owner.id, workflow.id, key
                    )
                claim = await service.claim_dispatch(factory, key, datetime.now(UTC))
                assert claim is not None
                return accepted, claim

            async def read_run(identifier):
                async with factory() as session:
                    row = await session.get(WorkflowRun, identifier)
                    return row.status, row.task_id, row.error_code, row.template

            async def task_count():
                async with factory() as session:
                    return await session.scalar(
                        select(func.count()).select_from(AnalysisTask)
                    )

            await origin.execute(
                "INSERT INTO business.sales VALUES ('2026-07-02',20,'华东')"
            )
            first, claim = await enqueue("refresh-one")
            await service.dispatch(factory, settings, claim)
            status, task_id, error, first_template = await read_run(first.id)
            assert status == "dispatched" and error is None
            assert first_template["period_anchor"] == first.template["period_anchor"]
            async with factory() as session:
                first_version = await session.get(
                    DatasetVersion, UUID(first_template["resolved_version_id"])
                )
                assert first_version.profile["row_count"] == 3
                old = await session.get(DatasetVersion, original.id)
                assert old.profile["row_count"] == 2
                task = await session.get(AnalysisTask, task_id)
                assert (
                    task.status == "pending"
                    and task.approved_revision == task.plan_revision
                )
                assert (
                    task.plan == first_template["plan"]
                    and task.question == first_template["question"]
                )
            async with factory() as session:
                actual_csv = await version_source(
                    session,
                    owner.id,
                    dataset.id,
                    first_version.id,
                    settings.storage_dir,
                )
            calculation = calculate(
                read_analysis_rows(actual_csv),
                parse_plan(first_template["plan"]).model_dump(mode="json"),
            )
            assert first_template["plan"]["baseline"] == {
                "start": "2026-04-01",
                "end": "2026-06-30",
            }
            assert first_template["plan"]["comparison"] == {
                "start": "2026-07-01",
                "end": "2026-09-30",
            }
            assert (
                calculation["baseline_total"] == "100.00"
                and calculation["comparison_total"] == "100.00"
            )

            await origin.execute(
                "INSERT INTO business.sales VALUES ('2026-07-03',30,'华东')"
            )
            second, claim = await enqueue("refresh-two")

            async def crash_after_snapshot(*args, **kwargs):
                raise asyncio.CancelledError("synthetic-crash-after-freeze")

            with monkeypatch.context() as patch:
                patch.setattr(service, "create_task", crash_after_snapshot)
                with pytest.raises(asyncio.CancelledError):
                    await service.dispatch(factory, settings, claim)
            async with factory() as session:
                versions_before = await session.scalar(
                    select(func.count()).select_from(DatasetVersion)
                )
            await origin.execute(
                "INSERT INTO business.sales VALUES ('2026-07-04',40,'华东')"
            )
            recovered = await service.claim_dispatch(
                factory, "recover", datetime.now(UTC) + timedelta(minutes=2)
            )
            assert recovered["token"] > claim["token"]
            await service.dispatch(
                factory, settings, claim
            )  # 过期token不能创建或批准任务。
            assert await task_count() == 2
            await service.dispatch(factory, settings, recovered)
            status, task_id, error, second_template = await read_run(second.id)
            assert status == "dispatched" and error is None
            assert (
                second_template["resolved_version_id"]
                != first_template["resolved_version_id"]
            )
            async with factory() as session:
                fixed = await session.get(
                    DatasetVersion, UUID(second_template["resolved_version_id"])
                )
                assert fixed.profile["row_count"] == 4  # 重试不得重读新增的第5行。
                assert (
                    await session.scalar(
                        select(func.count()).select_from(DatasetVersion)
                    )
                    == versions_before
                )
            await service.dispatch(factory, settings, recovered)
            assert await task_count() == 3

            third, claim = await enqueue("refresh-concurrent")
            entered, release = asyncio.Event(), asyncio.Event()
            freeze = source_query.freeze_query

            async def slow_freeze(*args, **kwargs):
                entered.set()
                await release.wait()
                return await freeze(*args, **kwargs)

            with monkeypatch.context() as patch:
                patch.setattr(source_query, "freeze_query", slow_freeze)
                running = asyncio.create_task(
                    service.dispatch(factory, settings, claim)
                )
                try:
                    await entered.wait()
                    assert (
                        await service.claim_dispatch(
                            factory,
                            "expired-peer",
                            datetime.now(UTC) + timedelta(days=1),
                        )
                        is None
                    )
                finally:
                    release.set()
                    await running
            assert (await read_run(third.id))[0] == "dispatched"
            assert await task_count() == 4

            await origin.execute(f'REVOKE SELECT ON business.sales FROM "{role}"')
            denied, claim = await enqueue("refresh-denied")
            await service.dispatch(factory, settings, claim)
            assert (await read_run(denied.id))[:3] == (
                "failed",
                None,
                "source_table_denied",
            )
            assert await task_count() == 4
            await origin.execute(f'GRANT SELECT ON business.sales TO "{role}"')
            await origin.execute(
                'ALTER TABLE business.sales RENAME COLUMN "金额" TO "新金额"'
            )
            changed, claim = await enqueue("refresh-fields-changed")
            await service.dispatch(factory, settings, claim)
            assert (await read_run(changed.id))[:3] == (
                "failed",
                None,
                "workflow_columns_changed",
            )
            failed_template = (await read_run(changed.id))[3]
            assert (
                failed_template["resolved_version_id"]
                != second_template["resolved_version_id"]
            )
            async with factory() as session:
                failed_version = await session.get(
                    DatasetVersion, UUID(failed_template["resolved_version_id"])
                )
                assert "新金额" in failed_version.profile["columns"]
            assert await task_count() == 4
            exceptional, claim = await enqueue("refresh-exception")

            async def failed_refresh(*args, **kwargs):
                raise RuntimeError("synthetic-source-failure")

            with monkeypatch.context() as patch:
                patch.setattr(source_query, "freeze_query", failed_refresh)
                await service.dispatch(factory, settings, claim)
            assert (await read_run(exceptional.id))[:3] == (
                "failed",
                None,
                "workflow_dispatch_failed",
            )
            assert await task_count() == 4
            await origin.execute(
                'ALTER TABLE business.sales RENAME COLUMN "新金额" TO "金额"'
            )
            interrupted, claim = await enqueue("refresh-human-edited-plan")

            async def cancel_before_approval(*args, **kwargs):
                raise asyncio.CancelledError("synthetic-after-task-created")

            with monkeypatch.context() as patch:
                patch.setattr(service, "approve_task", cancel_before_approval)
                with pytest.raises(asyncio.CancelledError):
                    await service.dispatch(factory, settings, claim)
            async with factory() as session:
                interrupted_task = await session.scalar(
                    select(AnalysisTask).where(
                        AnalysisTask.idempotency_key == "workflow-" + interrupted.id.hex
                    )
                )
                assert (
                    interrupted_task.status == "awaiting_approval"
                    and interrupted_task.approved_revision is None
                )
                edited_plan = {
                    **interrupted_task.plan,
                    "definition": "人工修改后的独立口径",
                }
            async with factory() as session:
                edited = await update_plan(
                    session,
                    owner.id,
                    interrupted_task.id,
                    PlanUpdate(revision=1, plan=parse_plan(edited_plan)),
                )
            assert edited.plan_revision == 2 and edited.approved_revision is None
            recovered = await service.claim_dispatch(
                factory,
                "recover-after-human-edit",
                datetime.now(UTC) + timedelta(minutes=2),
            )
            await service.dispatch(factory, settings, recovered)
            assert (await read_run(interrupted.id))[:3] == (
                "failed",
                interrupted_task.id,
                "workflow_task_changed",
            )
            async with factory() as session:
                protected = await session.get(AnalysisTask, interrupted_task.id)
                assert (
                    protected.plan_revision == 2 and protected.approved_revision is None
                )
                assert (
                    protected.status == "awaiting_approval"
                    and protected.plan == edited_plan
                )
            assert await task_count() == 5
        finally:
            async with engine.begin() as connection:
                await connection.execute(
                    text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
                )
            await engine.dispose()
            if origin is not None:
                await origin.close()
            await admin.execute(f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)')
            await admin.execute(f'DROP ROLE IF EXISTS "{role}"')
            await admin.close()

    asyncio.run(scenario())
