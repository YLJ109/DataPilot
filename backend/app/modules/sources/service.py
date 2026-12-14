"""仅支持PostgreSQL的只读、表白名单快照连接；凭据不进入模型或公开响应。"""

import asyncio
import csv
from contextlib import asynccontextmanager
from io import BytesIO, StringIO

import asyncpg
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import func, select, text

from app.core.exception_handlers import ApiError
from app.modules.artifacts.errors import UploadRejected
from app.modules.artifacts.service import discard_unregistered_upload, store_upload
from app.modules.datasets.errors import DatasetNotFound
from app.modules.datasets.service import create_uploaded_version, read_dataset
from app.modules.sources.models import DataSource
from app.modules.sources.schemas import SourceOutput


def cipher(settings):
    key = settings.sources_encryption_key
    if key is None:
        raise ApiError(503, "sources_not_configured", "尚未配置数据源凭据加密密钥")
    try:
        return Fernet(key.get_secret_value().encode())
    except ValueError, TypeError:
        raise ApiError(
            503, "sources_not_configured", "数据源凭据加密密钥配置无效"
        ) from None


def allowed_host(settings, host):
    if host.lower() not in {item.lower() for item in settings.sources_allowed_hosts}:
        raise ApiError(
            403, "source_host_not_allowed", "目标主机不在管理员配置的允许列表中"
        )


async def owned(session, owner_id, source_id, *, lock=False):
    statement = select(DataSource).where(
        DataSource.id == source_id, DataSource.owner_id == owner_id
    )
    row = await session.scalar(statement.with_for_update() if lock else statement)
    if row is None:
        raise ApiError(404, "source_not_found", "数据源不存在")
    return row


async def list_sources(session, owner_id):
    rows = await session.scalars(
        select(DataSource)
        .where(DataSource.owner_id == owner_id)
        .order_by(DataSource.created_at.desc())
        .limit(100)
    )
    return [SourceOutput.model_validate(row) for row in rows]


async def save_source(session, owner_id, data, settings, source_id=None):
    encryption = cipher(settings)
    allowed_host(settings, data.host)
    values = data.model_dump(exclude={"password"})
    async with session.begin():
        if source_id is None:
            await session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                {"key": f"source-owner:{owner_id}"},
            )
            total = await session.scalar(
                select(func.count())
                .select_from(DataSource)
                .where(DataSource.owner_id == owner_id)
            )
            if total >= 100:
                raise ApiError(409, "source_limit", "每个账户最多管理100个数据源")
            row = DataSource(
                owner_id=owner_id,
                **values,
                encrypted_password=encryption.encrypt(
                    data.password.get_secret_value().encode()
                ).decode(),
            )
            session.add(row)
        else:
            row = await owned(session, owner_id, source_id, lock=True)
            for name, value in values.items():
                setattr(row, name, value)
            if data.password is not None:
                row.encrypted_password = encryption.encrypt(
                    data.password.get_secret_value().encode()
                ).decode()
        await session.flush()
        return SourceOutput.model_validate(row)


async def delete_source(session, owner_id, source_id):
    async with session.begin():
        await session.delete(await owned(session, owner_id, source_id, lock=True))


@asynccontextmanager
async def connection(source, settings):
    encryption = cipher(settings)
    allowed_host(settings, source.host)
    try:
        password = encryption.decrypt(source.encrypted_password.encode()).decode()
    except InvalidToken, ValueError:
        raise ApiError(
            503,
            "source_credentials_unavailable",
            "数据源凭据无法解密，请检查密钥或重新保存凭据",
        ) from None
    client = None
    try:
        client = await asyncpg.connect(
            host=source.host,
            port=source.port,
            database=source.database,
            user=source.username,
            password=password,
            ssl=source.ssl_mode,
            timeout=5,
            command_timeout=5,
            server_settings={
                "default_transaction_read_only": "on",
                "statement_timeout": "5000",
                "lock_timeout": "1000",
                "search_path": "pg_catalog",
                "DateStyle": "ISO, YMD",
                "standard_conforming_strings": "on",
            },
        )
        async with (
            asyncio.timeout(30),
            client.transaction(isolation="repeatable_read", readonly=True),
        ):
            yield client
    except asyncpg.PostgresError, OSError, asyncio.TimeoutError:
        raise ApiError(
            503,
            "source_connection_failed",
            "数据源连接或只读查询失败，请检查连接、权限与服务状态",
        ) from None
    finally:
        if client is not None:
            await client.close(timeout=2)


def require_table(source, schema_name, table_name):
    if not any(
        item["schema_name"] == schema_name and item["table_name"] == table_name
        for item in source.allowed_tables
    ):
        raise ApiError(403, "source_table_not_allowed", "该表不在数据源允许列表中")


def identifier(value):
    # 标识符绝不作为SQL片段使用；双引号内转义只生成一个标识符。
    return '"' + value.replace('"', '""') + '"'


async def columns(client, schema_name, table_name):
    rows = await client.fetch(
        "SELECT column_name, data_type, is_nullable FROM information_schema.columns WHERE table_schema=$1 AND table_name=$2 ORDER BY ordinal_position",
        schema_name,
        table_name,
    )
    if not rows:
        raise ApiError(403, "source_table_unavailable", "表不存在或当前账号无可见权限")
    if len(rows) > 200:
        raise ApiError(422, "source_column_limit", "源表超过200列限制")
    return [dict(row) for row in rows]


def bounded_projection(fields, cell_limit):
    return ", ".join(
        f"left({identifier(field['column_name'])}::text, {cell_limit}) AS {identifier(field['column_name'])}"
        for field in fields
    )


def snapshot_prefetch(fields):
    # Narrow results avoid thousands of round trips. At most 200 projected
    # cells per narrow batch; wide results retain the existing ten-row batch.
    # This stays below the previous worst case of 200 columns x 10 rows.
    return max(10, min(100, 200 // len(fields)))


async def test_connection(source, settings):
    async with connection(source, settings) as client:
        await client.fetchval("SELECT 1")
        return {
            "connected": True,
            "read_only": await client.fetchval("SHOW transaction_read_only") == "on",
        }


async def tables(source, settings):
    result = []
    async with connection(source, settings) as client:
        for table in source.allowed_tables:
            try:
                fields = await columns(
                    client, table["schema_name"], table["table_name"]
                )
            except ApiError:
                continue
            selectable = await client.fetchval(
                "SELECT has_table_privilege(to_regclass($1), 'SELECT')",
                identifier(table["schema_name"])
                + "."
                + identifier(table["table_name"]),
            )
            if selectable:
                result.append({**table, "columns": fields})
    return result


async def preview(source, settings, schema_name, table_name, limit):
    require_table(source, schema_name, table_name)
    async with connection(source, settings) as client:
        fields = await columns(client, schema_name, table_name)
        rows = await client.fetch(
            f"SELECT {bounded_projection(fields, 2000)} FROM {identifier(schema_name)}.{identifier(table_name)} LIMIT $1",
            limit + 1,
        )
        return {
            "columns": fields,
            "rows": [
                {
                    key: None if value is None else str(value)[:2000]
                    for key, value in row.items()
                }
                for row in rows[:limit]
            ],
            "limit": limit,
            "truncated": len(rows) > limit,
        }


async def snapshot_csv(source, settings, schema_name, table_name):
    require_table(source, schema_name, table_name)
    async with connection(source, settings) as client:
        fields = await columns(client, schema_name, table_name)
        output = BytesIO()
        output.write(b"\xef\xbb\xbf")
        count = 0
        async for row in client.cursor(
            f"SELECT {bounded_projection(fields, 65537)} FROM {identifier(schema_name)}.{identifier(table_name)} LIMIT 100001",
            prefetch=snapshot_prefetch(fields),
        ):
            count += 1
            if count > 100_000:
                raise ApiError(
                    422, "source_row_limit", "源表超过100000行，未导入截断快照"
                )
            buffer = StringIO(newline="")
            writer = csv.writer(buffer)
            if count == 1:
                writer.writerow([field["column_name"] for field in fields])
            values = ["" if value is None else str(value) for value in row.values()]
            if any(len(value) > 65_536 for value in values):
                raise ApiError(422, "source_cell_limit", "源表单元格超过长度限制")
            writer.writerow(values)
            encoded = buffer.getvalue().encode("utf-8")
            if output.tell() + len(encoded) > settings.upload_max_bytes:
                raise ApiError(
                    413, "source_size_limit", "快照超过文件大小限制，未导入截断快照"
                )
            output.write(encoded)
        if count == 0:
            raise ApiError(422, "source_table_empty", "空表没有可导入记录")
        output.seek(0)
        return output


async def import_table(session, owner_id, source, data, settings):
    try:
        await read_dataset(session, owner_id, data.dataset_id)
        raw = await snapshot_csv(source, settings, data.schema_name, data.table_name)
        stored = await asyncio.to_thread(
            store_upload,
            raw,
            f"postgres-{source.id.hex}.csv",
            settings.storage_dir,
            settings.upload_max_bytes,
        )
        try:
            return await create_uploaded_version(
                session, owner_id, data.dataset_id, stored
            )
        except BaseException:
            await asyncio.shield(
                discard_unregistered_upload(
                    session.bind, owner_id, stored, settings.storage_dir
                )
            )
            raise
    except DatasetNotFound:
        raise ApiError(404, "dataset_not_found", "数据集不存在") from None
    except UploadRejected as error:
        raise ApiError(error.status_code, error.code, error.message) from None
