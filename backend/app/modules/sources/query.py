"""PostgreSQL候选SQL的封闭AST策略；成功解析并不代表查询获得执行授权。

参考官方解析/AST文档：https://sqlglot.com/sqlglot.html
所有执行仍受来源表白名单、只读事务、语句/整体时限及快照边界控制。
"""

import asyncio
import csv
import hashlib
import json
from dataclasses import dataclass
from io import BytesIO, StringIO

import sqlglot
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlglot import exp
from sqlglot.errors import ErrorLevel, SqlglotError
from sqlglot.optimizer.normalize_identifiers import normalize_identifiers
from sqlglot.optimizer.scope import Scope, traverse_scope
from sqlglot.tokens import TokenType

from app.core.exception_handlers import ApiError
from app.modules.artifacts.errors import UploadRejected
from app.modules.artifacts.service import discard_upload, store_upload
from app.modules.datasets.errors import DatasetNotFound
from app.modules.datasets.service import (
    create_uploaded_version,
    read_dataset,
    read_dataset_version,
)
from app.modules.datasets.worker import run_batch
from app.modules.sources import service
from app.modules.sources.models import QuerySnapshot
from app.modules.sources.service import bounded_projection, connection

# 精确类型匹配；新增语法必须显式加入并有安全回归，未知节点/函数默认拒绝。
ALLOWED_NODES = frozenset(
    {
        exp.Select,
        exp.From,
        exp.Table,
        exp.TableAlias,
        exp.Identifier,
        exp.Column,
        exp.Alias,
        exp.Star,
        exp.Literal,
        exp.Null,
        exp.Boolean,
        exp.Paren,
        exp.Where,
        exp.Group,
        exp.Having,
        exp.Order,
        exp.Ordered,
        exp.Limit,
        exp.Offset,
        exp.Join,
        exp.CTE,
        exp.With,
        exp.Subquery,
        exp.Distinct,
        exp.Filter,
        exp.And,
        exp.Or,
        exp.Not,
        exp.EQ,
        exp.NEQ,
        exp.GT,
        exp.GTE,
        exp.LT,
        exp.LTE,
        exp.Is,
        exp.In,
        exp.Between,
        exp.Like,
        exp.ILike,
        exp.Exists,
        exp.Tuple,
        exp.Add,
        exp.Sub,
        exp.Mul,
        exp.Div,
        exp.Mod,
        exp.Neg,
        exp.Count,
        exp.Sum,
        exp.Avg,
        exp.Min,
        exp.Max,
        exp.Round,
        exp.Coalesce,
        exp.Case,
        exp.If,
        exp.Cast,
        exp.DataType,
        exp.DataTypeParam,
        exp.Extract,
        exp.TimestampTrunc,
        exp.DateTrunc,
        exp.Var,
        exp.Interval,
        exp.Abs,
        exp.Lower,
        exp.Upper,
        exp.Trim,
        exp.Nullif,
        exp.CurrentDate,
        exp.CurrentTimestamp,
    }
)
CAST_TYPES = frozenset(
    {
        "BOOLEAN",
        "TINYINT",
        "SMALLINT",
        "INT",
        "BIGINT",
        "DECIMAL",
        "FLOAT",
        "DOUBLE",
        "REAL",
        "TEXT",
        "VARCHAR",
        "CHAR",
        "DATE",
        "TIME",
        "TIMESTAMP",
        "TIMESTAMPTZ",
        "UUID",
    }
)
DATE_UNITS = frozenset(
    {
        "YEAR",
        "MONTH",
        "DAY",
        "HOUR",
        "MINUTE",
        "SECOND",
        "WEEK",
        "QUARTER",
        "DOW",
        "DOY",
        "EPOCH",
        "ISODOW",
        "ISOYEAR",
        "DECADE",
        "CENTURY",
        "MILLENNIUM",
        "MILLISECONDS",
        "MICROSECONDS",
    }
)


@dataclass(frozen=True)
class ValidatedQuery:
    sql: str
    tables: tuple[tuple[str, str], ...]


def reject(message="SQL包含当前不允许的语法、函数或表引用"):
    raise ApiError(422, "source_query_rejected", message)


def validate_sql(sql, allowed_tables):
    if not isinstance(sql, str) or not 1 <= len(sql) <= 20000 or "\x00" in sql:
        reject("SQL为空、过长或含非法字符")
    try:
        tokens = sqlglot.tokenize(sql, read="postgres")
        if not tokens or tokens[0].token_type not in {TokenType.SELECT, TokenType.WITH}:
            reject("只允许SELECT或非递归WITH查询")
        statements = sqlglot.parse(sql, read="postgres", error_level=ErrorLevel.RAISE)
        if len(statements) != 1 or not isinstance(statements[0], exp.Select):
            reject("只允许单条只读SELECT，可使用非递归CTE")
        tree = normalize_identifiers(statements[0], dialect="postgres")
        nodes = list(tree.walk())
        if len(nodes) > 2000:
            reject("SQL表达式数量超过限制")
        for node in nodes:
            if type(node) not in ALLOWED_NODES:
                reject()
            if isinstance(node, exp.Column) and node.catalog:
                reject("列引用不能跨数据库")
            if isinstance(node, exp.With) and node.args.get("recursive"):
                reject("当前不允许递归CTE")
            if isinstance(node, exp.DataType) and node.this.name not in CAST_TYPES:
                reject("CAST目标类型不在允许列表中")
            if isinstance(node, exp.Var) and str(node.this).upper() not in DATE_UNITS:
                reject("日期单位不在允许列表中")
        allowed = {(item["schema_name"], item["table_name"]) for item in allowed_tables}
        physical = set()
        for scope in traverse_scope(tree):
            if not isinstance(scope.expression, exp.Select):
                reject()
            names = []
            for projection in scope.expression.expressions:
                if (
                    isinstance(projection, exp.Star)
                    or isinstance(projection, exp.Column)
                    and projection.is_star
                ):
                    continue
                name = projection.alias_or_name
                if not name:
                    reject("计算表达式必须设置明确的列别名")
                names.append(name)
            if len(names) != len(set(names)):
                reject("SELECT列名或别名不能重复")
            for _, source in scope.selected_sources.values():
                if isinstance(source, Scope):
                    continue
                if not isinstance(source, exp.Table) or not isinstance(
                    source.this, exp.Identifier
                ):
                    reject()
                schema, table = source.db, source.name
                if (
                    source.catalog
                    or not schema
                    or schema.lower().startswith("pg_")
                    or schema.lower() == "information_schema"
                    or (schema, table) not in allowed
                ):
                    reject(
                        "所有物理表必须显式指定已授权schema，禁止系统表或跨数据库引用"
                    )
                physical.add((schema, table))
        if not physical or len(physical) > 8:
            reject("查询必须引用1–8个明确授权的物理表")
        canonical = tree.sql(
            dialect="postgres",
            identify=True,
            comments=False,
            unsupported_level=ErrorLevel.RAISE,
        )
        return ValidatedQuery(canonical, tuple(sorted(physical)))
    except SqlglotError, RecursionError:
        reject("SQL无法按受支持的PostgreSQL语法解析")


async def prepare_query(client, query):
    # 禁止视图/外部表隐藏额外物理来源或远程连接；只接受普通表和分区表。
    for schema, table in query.tables:
        kind = await client.fetchval(
            "SELECT c.relkind::text FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=$1 AND c.relname=$2",
            schema,
            table,
        )
        if kind not in {"r", "p"}:
            reject("当前SQL执行只支持已授权普通表或分区表，不支持视图与外部表")
    prepared = await client.prepare(
        f"SELECT * FROM ({query.sql}) AS _dp_result LIMIT 0"
    )
    attributes = prepared.get_attributes()
    names = [attribute.name for attribute in attributes]
    if (
        not names
        or len(names) > 200
        or len(names) != len(set(names))
        or any(not name.strip() or name != name.strip() for name in names)
    ):
        reject("查询结果需要1–200个非空、无重复且无首尾空格的列名")
    return [
        {
            "column_name": attribute.name,
            "data_type": attribute.type.name,
            "is_nullable": "UNKNOWN",
        }
        for attribute in attributes
    ]


async def query_preview(source, settings, sql, limit):
    if not 1 <= limit <= 100:
        reject("预览行数必须为1–100")
    query = validate_sql(sql, source.allowed_tables)
    async with connection(source, settings) as client:
        fields = await prepare_query(client, query)
        rows = await client.fetch(
            f"SELECT {bounded_projection(fields, 2000)} FROM ({query.sql}) AS _dp_result LIMIT $1",
            limit + 1,
        )
        result = {
            "sql": query.sql,
            "columns": fields,
            "rows": [dict(row) for row in rows[:limit]],
            "limit": limit,
            "truncated": len(rows) > limit,
        }
        if (
            sum(
                len(str(value).encode("utf-8"))
                for row in rows
                for value in row.values()
                if value is not None
            )
            > settings.upload_max_bytes
        ):
            raise ApiError(413, "source_size_limit", "查询预览超过大小限制")
        return result


async def query_csv(source, settings, sql):
    query = validate_sql(sql, source.allowed_tables)
    async with connection(source, settings) as client:
        fields = await prepare_query(client, query)
        output = BytesIO(b"\xef\xbb\xbf")
        output.seek(0, 2)
        count = 0
        async for row in client.cursor(
            f"SELECT {bounded_projection(fields, 65537)} FROM ({query.sql}) AS _dp_result LIMIT 100001",
            prefetch=10,
        ):
            count += 1
            if count > 100000:
                raise ApiError(
                    422, "source_row_limit", "查询结果超过100000行，未导入截断结果"
                )
            buffer = StringIO(newline="")
            writer = csv.writer(buffer)
            if count == 1:
                writer.writerow([field["column_name"] for field in fields])
            values = ["" if value is None else value for value in row.values()]
            if any(len(value) > 65536 for value in values):
                raise ApiError(422, "source_cell_limit", "查询结果单元格超过长度限制")
            writer.writerow(values)
            raw = buffer.getvalue().encode("utf-8")
            if output.tell() + len(raw) > settings.upload_max_bytes:
                raise ApiError(
                    413, "source_size_limit", "查询结果超过文件大小限制，未导入截断结果"
                )
            output.write(raw)
        if not count:
            raise ApiError(422, "source_table_empty", "查询未返回可导入记录")
        output.seek(0)
        return output


async def query_import(session, owner_id, source, data, settings):
    try:
        await read_dataset(session, owner_id, data.dataset_id)
        raw = await query_csv(source, settings, data.sql)
        stored = await asyncio.to_thread(
            store_upload,
            raw,
            f"postgres-query-{source.id.hex}.csv",
            settings.storage_dir,
            settings.upload_max_bytes,
        )
        try:
            return await create_uploaded_version(
                session, owner_id, data.dataset_id, stored
            )
        except BaseException:
            await asyncio.to_thread(discard_upload, stored, settings.storage_dir)
            raise
    except DatasetNotFound:
        raise ApiError(404, "dataset_not_found", "数据集不存在") from None
    except UploadRejected as error:
        raise ApiError(error.status_code, error.code, error.message) from None


async def owned_metadata(session, owner_id, source_id, settings):
    """仅返回当前用户来源已授权的表/列；不向调用方暴露连接凭据。"""
    async with session.begin():
        source = await service.owned(session, owner_id, source_id)
    return await service.tables(source, settings)


async def snapshot_for_version(session, owner_id, version_id):
    """在调用方事务内读取查询溯源，不返回连接信息。"""
    snapshot = await session.scalar(
        select(QuerySnapshot).where(
            QuerySnapshot.owner_id == owner_id, QuerySnapshot.version_id == version_id
        )
    )
    if snapshot is None:
        return None
    return {
        "source_id": str(snapshot.source_id) if snapshot.source_id else None,
        "snapshot_id": str(snapshot.id),
        "sql": snapshot.sql,
        "tables": snapshot.tables,
        "created_at": snapshot.created_at.isoformat(),
    }


async def preview_owned_query(session, owner_id, source_id, sql, settings, *, limit=20):
    async with session.begin():
        source = await service.owned(session, owner_id, source_id)
    return await query_preview(source, settings, sql, limit)


async def import_owned_query(session, owner_id, source_id, data, settings):
    async with session.begin():
        source = await service.owned(session, owner_id, source_id)
    return await query_import(session, owner_id, source, data, settings)


async def freeze_query(
    session, owner_id, source_id, dataset_id, sql, tables, settings, *, idempotency_key
):
    """固定查询结果为ready版本；同key重试只恢复原版本，不重查并覆盖结果。"""
    if not isinstance(idempotency_key, str) or not 8 <= len(idempotency_key) <= 160:
        raise ApiError(422, "invalid_idempotency_key", "快照请求标识长度应为8至160")
    async with session.begin():
        source = await service.owned(session, owner_id, source_id)
    validated = validate_sql(sql, source.allowed_tables)
    declared = {(item["schema_name"], item["table_name"]) for item in tables}
    if declared != set(validated.tables) or len(declared) != len(tables):
        raise ApiError(422, "source_query_tables_mismatch", "查询表与确认计划不一致")
    await read_dataset(session, owner_id, dataset_id)
    # 即使复用已生成快照，也重新检查管理员连接许可、来源表权限及元数据。
    available = await service.tables(source, settings)
    if not declared.issubset(
        {(item["schema_name"], item["table_name"]) for item in available}
    ):
        raise ApiError(403, "source_table_denied", "来源表权限已改变")
    request_hash = hashlib.sha256(
        json.dumps(
            [str(source_id), str(dataset_id), validated.sql, validated.tables],
            ensure_ascii=False,
        ).encode()
    ).hexdigest()
    engine = session.bind
    # 独立事务锁只协调这个持久key，创建版本仍走datasets自己的公开事务。
    async with engine.connect() as guard, guard.begin():
        acquired = await guard.scalar(
            select(
                func.pg_try_advisory_xact_lock(
                    func.hashtextextended(
                        f"source-freeze:{owner_id}:{idempotency_key}", 0
                    )
                )
            )
        )
        if not acquired:
            raise ApiError(409, "source_query_busy", "该查询快照正在生成，请稍后重试")
        async with session.begin():
            snapshot = await session.scalar(
                select(QuerySnapshot).where(
                    QuerySnapshot.owner_id == owner_id,
                    QuerySnapshot.idempotency_key == idempotency_key,
                )
            )
            if snapshot is not None and snapshot.request_hash != request_hash:
                raise ApiError(
                    409, "idempotency_conflict", "同一请求标识已用于不同查询或目标"
                )
            version_id = snapshot.version_id if snapshot is not None else None
        if version_id is None:
            raw = await query_csv(source, settings, validated.sql)
            stored = await asyncio.to_thread(
                store_upload,
                raw,
                f"postgres-query-{source.id.hex}.csv",
                settings.storage_dir,
                settings.upload_max_bytes,
            )

            async def record_snapshot(transaction, new_version_id):
                transaction.add(
                    QuerySnapshot(
                        owner_id=owner_id,
                        source_id=source_id,
                        dataset_id=dataset_id,
                        version_id=new_version_id,
                        idempotency_key=idempotency_key,
                        request_hash=request_hash,
                        sql=validated.sql,
                        tables=[
                            {"schema_name": schema, "table_name": table}
                            for schema, table in validated.tables
                        ],
                    )
                )
                await transaction.flush()

            try:
                version = await create_uploaded_version(
                    session, owner_id, dataset_id, stored, after_create=record_snapshot
                )
                version_id = version.id
            except BaseException:
                # commit可能已成功而响应在返回前被取消；不得删除已被固定key引用的文件。
                async def cleanup_if_uncommitted():
                    try:
                        async with AsyncSession(engine) as check:
                            committed = await check.scalar(
                                select(QuerySnapshot.id).where(
                                    QuerySnapshot.owner_id == owner_id,
                                    QuerySnapshot.idempotency_key == idempotency_key,
                                )
                            )
                    except Exception:
                        return  # 提交结果不确定时保留文件，避免损坏已提交快照。
                    if committed is None:
                        await asyncio.to_thread(
                            discard_upload, stored, settings.storage_dir
                        )

                await asyncio.shield(cleanup_if_uncommitted())
                raise
        detail = await read_dataset_version(session, owner_id, dataset_id, version_id)
        if detail.status in {"uploaded", "processing"}:
            # 仅领取本快照，沿用dataset worker的锁与processing崩溃恢复。
            await run_batch(engine, settings.storage_dir, version_id=version_id)
            detail = await read_dataset_version(
                session, owner_id, dataset_id, version_id
            )
        if detail.status != "ready":
            raise ApiError(
                409,
                "source_snapshot_not_ready",
                "查询快照尚未就绪或解析失败，请检查版本状态",
            )
        return detail
