"""独立已提交schema验证快照原子性与重启恢复，不领取其他版本。"""

import asyncio
from uuid import uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.database import Base
from app.core.exception_handlers import ApiError
from app.modules.datasets.models import Dataset, DatasetVersion
from app.modules.identity.models import User
from app.modules.sources import query, service
from app.modules.sources.models import DataSource, QuerySnapshot


async def verify_freeze(settings, source, tmp_path, monkeypatch):
    schema = "freeze_" + uuid4().hex
    engine = create_async_engine(
        settings.database_url.get_secret_value(),
        hide_parameters=True,
        # public仅用于读取pgvector类型；checkfirst=False和下面OID断言阻止表回落。
        connect_args={"server_settings": {"search_path": f'"{schema}", public'}},
    )
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        await connection.run_sync(
            lambda sync: Base.metadata.create_all(sync, checkfirst=False)
        )
        assert await connection.scalar(text("SELECT current_schema()")) == schema
        assert await connection.scalar(
            text("SELECT 'users'::regclass::oid = to_regclass(:qualified)::oid"),
            {"qualified": f'"{schema}".users'},
        )
    try:
        async with factory() as session, session.begin():
            owner = User(email=uuid4().hex + "@example.com", password_hash="synthetic")
            session.add(owner)
            await session.flush()
            dataset = Dataset(owner_id=owner.id, name="查询快照")
            duplicate = DataSource(
                owner_id=owner.id,
                **{
                    name: getattr(source, name)
                    for name in (
                        "name",
                        "host",
                        "port",
                        "database",
                        "username",
                        "encrypted_password",
                        "ssl_mode",
                        "allowed_tables",
                    )
                },
            )
            session.add_all([dataset, duplicate])
            await session.flush()
        sql = "SELECT count(*) AS n, sum(amount) AS total FROM approved.sales"
        tables = [{"schema_name": "approved", "table_name": "sales"}]

        async def freeze(key="freeze-stable-key", statement=sql):
            async with factory() as session:
                return await query.freeze_query(
                    session,
                    owner.id,
                    duplicate.id,
                    dataset.id,
                    statement,
                    tables,
                    settings,
                    idempotency_key=key,
                )

        create = query.create_uploaded_version

        async def fail_callback(*args, after_create, **kwargs):
            async def fail(transaction, version_id):
                await after_create(transaction, version_id)
                raise RuntimeError("synthetic-before-commit")

            return await create(*args, after_create=fail, **kwargs)

        before_files = set(tmp_path.rglob("*"))
        with monkeypatch.context() as patch:
            patch.setattr(query, "create_uploaded_version", fail_callback)
            with pytest.raises(RuntimeError, match="synthetic-before-commit"):
                await freeze()
        async with factory() as session:
            assert (
                await session.scalar(select(func.count()).select_from(DatasetVersion))
                == 0
            )
            assert (
                await session.scalar(select(func.count()).select_from(QuerySnapshot))
                == 0
            )
        assert {path for path in tmp_path.rglob("*") if path.is_file()} == {
            path for path in before_files if path.is_file()
        }

        async def committed_then_cancel(*args, **kwargs):
            await create(*args, **kwargs)
            raise asyncio.CancelledError("synthetic-committed-then-cancel")

        with monkeypatch.context() as patch:
            patch.setattr(query, "create_uploaded_version", committed_then_cancel)
            with pytest.raises(asyncio.CancelledError):
                await freeze()

        async def crash_parser(*args, **kwargs):
            raise RuntimeError("synthetic-after-commit")

        with monkeypatch.context() as patch:
            patch.setattr(query, "run_batch", crash_parser)
            with pytest.raises(RuntimeError, match="synthetic-after-commit"):
                await freeze()
        async with factory() as session:
            saved = await session.scalar(select(QuerySnapshot))
            assert saved is not None
            saved_id = saved.version_id
            version = await session.get(DatasetVersion, saved_id)
            assert version.status == "uploaded"
        recovered = await freeze()
        assert recovered.id == saved_id and recovered.status == "ready"
        assert recovered.profile["preview"] == [{"n": "3", "total": "100.00"}]
        replay = await freeze()
        assert replay.id == recovered.id
        async with factory() as session, session.begin():
            version = await session.get(DatasetVersion, saved_id)
            version.status = "processing"
        resumed = await freeze()
        assert resumed.id == saved_id and resumed.status == "ready"
        async with factory() as session, session.begin():
            provenance = await query.snapshot_for_version(session, owner.id, saved_id)
            assert provenance["tables"] == tables and "password" not in provenance
            assert await query.snapshot_for_version(session, uuid4(), saved_id) is None
        with pytest.raises(ApiError) as conflict:
            await freeze(statement="SELECT count(*) AS n FROM approved.sales")
        assert conflict.value.code == "idempotency_conflict"
        async with factory() as session, session.begin():
            row = await session.get(DataSource, duplicate.id)
            row.allowed_tables = [{"schema_name": "approved", "table_name": "secret"}]
        with pytest.raises(ApiError):
            await freeze()
        async with factory() as session:
            assert (
                await session.scalar(select(func.count()).select_from(DatasetVersion))
                == 1
            )
        async with factory() as session:
            await service.delete_source(session, owner.id, duplicate.id)
        async with factory() as session, session.begin():
            history = await query.snapshot_for_version(session, owner.id, saved_id)
            assert history["source_id"] is None and history["sql"] == provenance["sql"]
            assert (
                await session.scalar(select(func.count()).select_from(QuerySnapshot))
                == 1
            )
    finally:
        async with engine.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await engine.dispose()
