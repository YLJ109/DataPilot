import asyncio
import os

import pytest
from sqlalchemy import func, select, text
from task_support import harness, new_task

from app.core.config import Settings
from app.core.database import create_db_engine
from app.modules.datasets.models import Dataset

pytestmark = pytest.mark.skipif(os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="需要真实PG并发隔离验证")


async def assert_removed(schema):
    engine = create_db_engine(Settings().database_url.get_secret_value())
    try:
        async with engine.connect() as connection:
            assert not await connection.scalar(text("SELECT EXISTS (SELECT 1 FROM pg_namespace WHERE nspname=:schema)"), {"schema": schema})
    finally:
        await engine.dispose()


def test_fixture_sessions_use_distinct_connections_and_independent_commit_rollback(tmp_path):
    async def scenario():
        async with harness(tmp_path) as (owner, other, factory, settings, dataset, version):
            opened, committed, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
            pids = {}
            async with factory() as session:
                schema = await session.scalar(text("SELECT current_schema()"))

            async def rolled_back_transaction():
                try:
                    async with factory() as session, session.begin():
                        pids["rollback"] = await session.scalar(text("SELECT pg_backend_pid()"))
                        assert await session.scalar(text("SELECT current_schema()")) == schema
                        session.add(Dataset(owner_id=dataset.owner_id, name="rolled-back"))
                        await session.flush()
                        opened.set()
                        await release.wait()
                        raise RuntimeError("controlled rollback")
                except RuntimeError as error:
                    assert str(error) == "controlled rollback"

            async def committed_transaction():
                await opened.wait()
                async with factory() as session, session.begin():
                    pids["commit"] = await session.scalar(text("SELECT pg_backend_pid()"))
                    assert await session.scalar(text("SELECT current_schema()")) == schema
                    session.add(Dataset(owner_id=dataset.owner_id, name="committed"))
                committed.set()

            async def monitor():
                await committed.wait()
                try:
                    async with factory() as session:
                        pids["monitor"] = await session.scalar(text("SELECT pg_backend_pid()"))
                        names = (await session.scalars(select(Dataset.name))).all()
                        assert "committed" in names and "rolled-back" not in names
                finally:
                    release.set()

            async with asyncio.timeout(15), asyncio.TaskGroup() as group:
                for operation in (rolled_back_transaction, committed_transaction, monitor):
                    group.create_task(operation())
            assert pids["rollback"] != pids["commit"] and pids["rollback"] != pids["monitor"]
            async with factory() as session:
                assert await session.scalar(select(func.count()).select_from(Dataset).where(Dataset.name == "committed")) == 1
                assert await session.scalar(select(func.count()).select_from(Dataset).where(Dataset.name == "rolled-back")) == 0
            tasks = await asyncio.gather(new_task(owner, dataset, version), new_task(owner, dataset, version))
            assert tasks[0]["id"] != tasks[1]["id"]
        await assert_removed(schema)

    asyncio.run(scenario())


def test_fixture_drops_only_its_uuid_schema_after_body_failure(tmp_path):
    async def scenario():
        with pytest.raises(RuntimeError, match="controlled body failure"):
            async with harness(tmp_path) as (owner, other, factory, *_):
                async with factory() as session:
                    schema = await session.scalar(text("SELECT current_schema()"))
                raise RuntimeError("controlled body failure")
        await assert_removed(schema)

    asyncio.run(scenario())
