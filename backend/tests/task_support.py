from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.core.database import Base, get_session
from app.main import create_app
from app.modules.artifacts.models import Artifact
from app.modules.datasets.models import Dataset, DatasetVersion
from app.modules.datasets.parser import inspect_csv

PLAN = {"metric": "销售额", "definition": "有效订单销售额求和", "date_column": "日期", "amount_column": "金额", "dimension_column": "区域", "currency": "CNY", "baseline": {"start": "2026-04-01", "end": "2026-06-30"}, "comparison": {"start": "2026-07-01", "end": "2026-09-30"}, "filters": {}, "evidence_ids": [], "limitations": ["不推断因果"]}
CSV = "日期,金额,区域\n2026-04-01,100.00,华东\n2026-04-02,200.00,华西\n2026-07-01,80.00,华东\n2026-07-02,120.00,华西\n"


@asynccontextmanager
async def harness(tmp_path):
    import hashlib
    settings = Settings(storage_dir=tmp_path, worker_enabled=False)
    schema = "test_" + uuid4().hex
    engine = create_async_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,
        hide_parameters=True,
        connect_args={"timeout": 5, "command_timeout": 10,
                      "server_settings": {"search_path": f'"{schema}", public'}},
    )
    factory = async_sessionmaker(engine, expire_on_commit=False)
    created = False
    try:
        async with engine.begin() as connection:
            await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
            assert await connection.scalar(text("SELECT current_schema()")) == schema
            # public只解析pgvector类型；绝不复用public中同名业务表。
            await connection.run_sync(lambda sync: Base.metadata.create_all(sync, checkfirst=False))
            for table in Base.metadata.sorted_tables:
                assert await connection.scalar(
                    text("SELECT to_regclass(:unqualified)::oid = to_regclass(:qualified)::oid"),
                    {"unqualified": f'"{table.name}"', "qualified": f'"{schema}"."{table.name}"'},
                )
        created = True
        app = create_app(settings)
        async def session_dependency():
            async with factory() as session:
                yield session
        app.dependency_overrides[get_session] = session_dependency
        marker = uuid4().hex
        transport = httpx.ASGITransport(app=app, client=(marker, 1234))
        options = dict(transport=transport, base_url="http://127.0.0.1:8000", headers={"Origin": "http://127.0.0.1:5173"})
        async with httpx.AsyncClient(**options) as owner, httpx.AsyncClient(**options) as other:
            identities = []
            for index, client in enumerate((owner, other)):
                data = {"email": f"rewrite-{marker}-{index}@example.com", "password": "Rewrite-2026!"}
                response = await client.post("/api/v1/auth/register", json=data)
                assert response.status_code == 201, response.text
                response = await client.post("/api/v1/auth/login", json=data)
                assert response.status_code == 200, response.text
                response = await client.get("/api/v1/auth/me")
                identities.append(response.json()["id"])
            from uuid import UUID
            async with factory() as session, session.begin():
                source = tmp_path / marker
                source.write_text(CSV, encoding="utf-8")
                raw = source.read_bytes()
                artifact = Artifact(owner_id=UUID(identities[0]), original_name="sales.csv", storage_key=marker, size_bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
                dataset = Dataset(owner_id=UUID(identities[0]), name="销售明细")
                session.add_all([artifact, dataset])
                await session.flush()
                version = DatasetVersion(dataset_id=dataset.id, artifact_id=artifact.id, version_no=1, status="ready", profile=inspect_csv(source))
                session.add(version)
                await session.flush()
            yield owner, other, factory, settings, dataset, version
    finally:
        try:
            if created:
                # schema完全来自本函数生成的UUID；不得对public或开发业务schema清理。
                assert len(schema) == 37 and schema.startswith("test_") and all(character in "0123456789abcdef" for character in schema[5:])
                async with engine.begin() as connection:
                    await connection.execute(text("SET LOCAL lock_timeout = '5s'"))
                    await connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        finally:
            await engine.dispose()



async def new_task(client, dataset, version, key=None):
    response = await client.post("/api/v1/tasks", json={"question": "2026年第三季度较第二季度销售额变化", "dataset_id": str(dataset.id), "dataset_version_id": str(version.id)}, headers={"Idempotency-Key": key or uuid4().hex})
    assert response.status_code == 201, response.text
    return response.json()
