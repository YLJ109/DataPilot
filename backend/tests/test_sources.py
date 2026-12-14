import asyncio
import os
import secrets
from uuid import UUID, uuid4

import asyncpg
import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr, ValidationError
from sqlalchemy import select
from sqlalchemy.engine import make_url
from task_support import harness

from app.core.config import Settings
from app.core.exception_handlers import ApiError
from app.modules.datasets.service import process_dataset_version
from app.modules.sources import service
from app.modules.sources.models import DataSource
from app.modules.sources.schemas import SourceCreate


def test_sources_need_real_key_allowlist_and_structured_hosts():
    settings = Settings(sources_encryption_key=None, sources_allowed_hosts=())
    with pytest.raises(ApiError) as error:
        service.cipher(settings)
    assert error.value.status_code == 503
    with pytest.raises(ApiError) as error:
        service.allowed_host(settings, "127.0.0.1")
    assert error.value.status_code == 403
    with pytest.raises(ValidationError):
        SourceCreate(
            name="test",
            host="postgresql://secret@localhost/db",
            database="db",
            username="ro",
            password="secret",
            allowed_tables=[{"schema_name": "public", "table_name": "t"}],
        )
    assert service.identifier('sales"; DELETE') == '"sales""; DELETE"'


@pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1",
    reason="真实独立PostgreSQL源数据库验收",
)
def test_real_readonly_source_ownership_metadata_preview_snapshot_and_limits(
    tmp_path, monkeypatch
):
    async def scenario():
        base = Settings()
        url = make_url(base.database_url.get_secret_value()).set(
            drivername="postgresql"
        )
        marker = uuid4().hex[:12]
        database, role, password = (
            "datapilot_source_test_" + marker,
            "dp_source_ro_" + marker,
            secrets.token_urlsafe(32),
        )
        admin = await asyncpg.connect(
            url.set(database="postgres").render_as_string(hide_password=False)
        )
        source_admin = None
        try:
            await admin.execute(f'CREATE DATABASE "{database}"')
            await admin.execute(f"CREATE ROLE \"{role}\" LOGIN PASSWORD '{password}'")
            await admin.execute(
                f'ALTER ROLE "{role}" SET default_transaction_read_only=on'
            )
            source_admin = await asyncpg.connect(
                url.set(database=database).render_as_string(hide_password=False)
            )
            await source_admin.execute(
                "CREATE SCHEMA approved; CREATE TABLE approved.sales (id integer, amount numeric(12,2), day date); INSERT INTO approved.sales VALUES(1,0,'2026-04-01'),(2,100,'2026-07-01'),(3,NULL,NULL); CREATE TABLE approved.secret (hidden text); CREATE TABLE approved.too_many AS SELECT generate_series(1,100001) AS id"
            )
            await source_admin.execute(
                f'GRANT USAGE ON SCHEMA approved TO "{role}"; GRANT SELECT ON ALL TABLES IN SCHEMA approved TO "{role}"'
            )
            async with harness(tmp_path) as (
                owner,
                other,
                factory,
                settings,
                dataset,
                version,
            ):
                settings.sources_encryption_key = SecretStr(
                    Fernet.generate_key().decode()
                )
                settings.sources_allowed_hosts = (url.host,)
                body = {
                    "name": "合成只读源",
                    "host": url.host,
                    "port": url.port or 5432,
                    "database": database,
                    "username": role,
                    "password": password,
                    "ssl_mode": "disable",
                    "allowed_tables": [
                        {"schema_name": "approved", "table_name": "sales"},
                        {"schema_name": "approved", "table_name": "too_many"},
                    ],
                }
                created = await owner.post("/api/v1/sources", json=body)
                assert created.status_code == 201, created.status_code
                payload = created.json()
                assert "password" not in payload and "encrypted_password" not in payload
                assert password not in created.text
                endpoint = "/api/v1/sources/" + payload["id"]
                assert (await other.get("/api/v1/sources")).json() == []
                assert (await other.post(endpoint + "/test")).status_code == 404
                checked = await owner.post(endpoint + "/test")
                assert checked.status_code == 200 and checked.json() == {
                    "connected": True,
                    "read_only": True,
                }
                metadata = await owner.get(endpoint + "/tables")
                assert metadata.status_code == 200
                assert {row["table_name"] for row in metadata.json()} == {
                    "sales",
                    "too_many",
                }
                preview = await owner.get(
                    endpoint + "/preview",
                    params={
                        "schema_name": "approved",
                        "table_name": "sales",
                        "limit": 2,
                    },
                )
                assert preview.status_code == 200 and len(preview.json()["rows"]) == 2
                assert preview.json()["rows"][0]["amount"] == "0.00"
                aggregate = "WITH totals AS (SELECT COUNT(*) AS n, SUM(amount) AS total FROM approved.sales) SELECT n,total FROM totals"
                queried = await owner.post(
                    endpoint + "/query-preview", json={"sql": aggregate, "limit": 20}
                )
                assert queried.status_code == 200, queried.text
                assert queried.json()["rows"] == [{"n": "3", "total": "100.00"}]
                assert not queried.json()["truncated"]
                assert (
                    await other.post(
                        endpoint + "/query-preview", json={"sql": aggregate}
                    )
                ).status_code == 404
                for unsafe in [
                    "SELECT * FROM approved.secret",
                    "SELECT pg_sleep(1) AS x FROM approved.sales",
                    "SELECT /* harmless */ pg_read_file('/etc/passwd') AS x FROM approved.sales",
                    "SELECT * FROM approved.sales; DELETE FROM approved.sales",
                    "WITH x AS (DELETE FROM approved.sales RETURNING *) SELECT * FROM x",
                    "SELECT * FROM approved.sales FOR UPDATE",
                    "SELECT * FROM approved.sales s JOIN approved.sales r ON s.id=r.id",
                ]:
                    blocked = await owner.post(
                        endpoint + "/query-preview", json={"sql": unsafe}
                    )
                    assert blocked.status_code == 422, blocked.text
                    assert blocked.json()["error"]["code"] == "source_query_rejected"
                forbidden = await owner.get(
                    endpoint + "/preview",
                    params={"schema_name": "approved", "table_name": "secret"},
                )
                assert forbidden.status_code == 403
                assert (
                    await owner.get(
                        endpoint + "/preview",
                        params={
                            "schema_name": "approved",
                            "table_name": "sales",
                            "limit": 101,
                        },
                    )
                ).status_code == 422
                async with factory() as session:
                    source = await session.scalar(
                        select(DataSource).where(DataSource.id == UUID(payload["id"]))
                    )
                    assert (
                        source.encrypted_password != password
                        and password not in source.encrypted_password
                    )
                    assert (
                        service.cipher(settings)
                        .decrypt(source.encrypted_password.encode())
                        .decode()
                        == password
                    )
                async with service.connection(source, settings) as client:
                    assert await client.fetchval("SHOW statement_timeout") == "5s"
                readonly_client = await asyncpg.connect(
                    host=body["host"],
                    port=body["port"],
                    database=database,
                    user=role,
                    password=password,
                    ssl=False,
                )
                try:
                    with pytest.raises(asyncpg.ReadOnlySQLTransactionError):
                        await readonly_client.execute(
                            "INSERT INTO approved.sales(id) VALUES (4)"
                        )
                finally:
                    await readonly_client.close()
                with pytest.raises(ApiError) as denied:
                    async with service.connection(source, settings) as client:
                        await client.execute(
                            "INSERT INTO approved.sales(id) VALUES (4)"
                        )
                assert denied.value.code == "source_connection_failed"
                assert (
                    await source_admin.fetchval("SELECT count(*) FROM approved.sales")
                    == 3
                )
                imported = await owner.post(
                    endpoint + "/import",
                    json={
                        "dataset_id": str(dataset.id),
                        "schema_name": "approved",
                        "table_name": "sales",
                    },
                )
                assert (
                    imported.status_code == 201
                    and imported.json()["status"] == "uploaded"
                )
                async with factory() as session:
                    me = (await owner.get("/api/v1/auth/me")).json()
                    assert await process_dataset_version(
                        session,
                        UUID(me["id"]),
                        UUID(imported.json()["id"]),
                        settings.storage_dir,
                    )
                detail = await owner.get(
                    f"/api/v1/datasets/{dataset.id}/versions/{imported.json()['id']}"
                )
                assert (
                    detail.json()["status"] == "ready"
                    and detail.json()["profile"]["row_count"] == 3
                )
                assert detail.json()["profile"]["preview"][0]["amount"] == "0.00"
                query_import = await owner.post(
                    endpoint + "/query-import",
                    json={"sql": aggregate, "dataset_id": str(dataset.id)},
                )
                assert query_import.status_code == 201, query_import.text
                async with factory() as session:
                    assert await process_dataset_version(
                        session,
                        UUID(me["id"]),
                        UUID(query_import.json()["id"]),
                        settings.storage_dir,
                    )
                query_detail = (
                    await owner.get(
                        f"/api/v1/datasets/{dataset.id}/versions/{query_import.json()['id']}"
                    )
                ).json()
                assert (
                    query_detail["status"] == "ready"
                    and query_detail["profile"]["row_count"] == 1
                )
                assert query_detail["profile"]["preview"][0] == {
                    "n": "3",
                    "total": "100.00",
                }
                excessive = await owner.post(
                    endpoint + "/import",
                    json={
                        "dataset_id": str(dataset.id),
                        "schema_name": "approved",
                        "table_name": "too_many",
                    },
                )
                assert (
                    excessive.status_code == 422
                    and excessive.json()["error"]["code"] == "source_row_limit"
                )
                size = settings.upload_max_bytes
                query_excessive = await owner.post(
                    endpoint + "/query-import",
                    json={
                        "sql": "SELECT id FROM approved.too_many",
                        "dataset_id": str(dataset.id),
                    },
                )
                assert query_excessive.status_code == 422, query_excessive.text
                assert query_excessive.json()["error"]["code"] == "source_row_limit"
                # A legal large result streams completely without losing its last row.
                from app.modules.sources.query import query_csv

                large = await query_csv(source, settings, "SELECT id FROM approved.too_many LIMIT 100000")
                lines = large.getvalue().decode("utf-8-sig").splitlines()
                assert len(lines) == 100001 and lines[0] == "id" and lines[-1] == "100000"
                same_name = await query_csv(
                    source, settings, "SELECT id AS _dp_snapshot_count FROM approved.sales ORDER BY id"
                )
                assert same_name.getvalue().decode("utf-8-sig").splitlines() == ["_dp_snapshot_count", "1", "2", "3"]
                settings.upload_max_bytes = 5
                rejected = await owner.post(
                    endpoint + "/import",
                    json={
                        "dataset_id": str(dataset.id),
                        "schema_name": "approved",
                        "table_name": "sales",
                    },
                )
                assert rejected.status_code == 413
                query_size = await owner.post(
                    endpoint + "/query-import",
                    json={"sql": aggregate, "dataset_id": str(dataset.id)},
                )
                assert query_size.status_code == 413
                settings.upload_max_bytes = size
                from source_freeze_support import verify_freeze

                await verify_freeze(settings, source, tmp_path, monkeypatch)
                assert (await other.delete(endpoint)).status_code == 404
                settings.sources_allowed_hosts = ()
                assert (await owner.post(endpoint + "/test")).status_code == 403
                assert (await owner.delete(endpoint)).status_code == 204
        finally:
            if source_admin is not None:
                await source_admin.close()
            await admin.execute(f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)')
            await admin.execute(f'DROP ROLE IF EXISTS "{role}"')
            await admin.close()

    asyncio.run(scenario())
