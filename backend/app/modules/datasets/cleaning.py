"""白名单数据清洗：预览不写文件，确认生成独立版本，源版本保持不变。"""

import asyncio
import csv
import hashlib
import json
from datetime import datetime
from io import BytesIO, StringIO

from sqlalchemy import select

from app.core.exception_handlers import ApiError
from app.modules.artifacts.errors import UploadRejected
from app.modules.artifacts.service import (
    discard_unregistered_upload,
    get_file_source,
    register_file,
    store_upload,
)
from app.modules.datasets.analysis import read_analysis_rows
from app.modules.datasets.models import DatasetVersion
from app.modules.datasets.repository import (
    find_owned_dataset,
    find_owned_version,
    insert_version,
    latest_version_number,
)
from app.modules.datasets.runner import run_parser
from app.modules.datasets.schemas import DatasetVersionDetail


def transform(rows, columns, operations):
    if len(rows) > 100_000 or len(columns) != len(set(columns)):
        raise ValueError("数据超过行数限制或列名重复")
    rows = [dict(row) for row in rows]
    counts = []
    changed = removed = 0
    for operation in operations:
        selected = operation.get("columns", operation.get("subset") or columns)
        if not set(selected) <= set(columns):
            raise ValueError("清洗操作包含未知列")
        affected = 0
        if operation["kind"] == "deduplicate":
            seen, kept = set(), []
            for row in rows:
                key = tuple(row[name] for name in selected)
                if key in seen:
                    affected += 1
                else:
                    seen.add(key)
                    kept.append(row)
            rows = kept
            removed += affected
        else:
            for index, row in enumerate(rows, 1):
                for column in selected:
                    value = row[column]
                    if operation["kind"] == "trim":
                        replacement = value.strip()
                    elif operation["kind"] == "fill_empty":
                        literal = operation["value"]
                        replacement = (
                            (
                                str(literal).lower()
                                if isinstance(literal, bool)
                                else str(literal)
                            )
                            if not value.strip()
                            else value
                        )
                    elif operation["kind"] == "normalize_date":
                        try:
                            replacement = (
                                datetime.strptime(
                                    value.strip(), operation["input_format"]
                                )
                                .date()
                                .isoformat()
                                if value.strip()
                                else value
                            )
                        except ValueError:
                            raise ValueError(
                                f"第{index}行的{column}不符合指定日期格式"
                            ) from None
                    else:
                        raise ValueError("不支持的清洗操作")
                    if replacement != value:
                        affected += 1
                        row[column] = replacement
            changed += affected
        counts.append({"kind": operation["kind"], "affected": affected})
    return rows, {
        "changed_cells": changed,
        "removed_rows": removed,
        "operation_counts": counts,
    }


def prepare(source, columns, operations, version_id, max_bytes):
    rows = read_analysis_rows(source)
    cleaned, stats = transform(rows, columns, operations)
    buffer = StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=columns)
    writer.writeheader()
    writer.writerows(cleaned)
    raw = buffer.getvalue().encode("utf-8-sig")
    if len(raw) > max_bytes:
        raise UploadRejected(413, "file_too_large", "清洗结果超过文件大小限制")
    digest = hashlib.sha256(
        json.dumps(
            {
                "source_version_id": str(version_id),
                "source_sha256": source.sha256,
                "operations": operations,
            },
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    return raw, {
        "preview_token": digest,
        "input_rows": len(rows),
        "output_rows": len(cleaned),
        "columns": columns,
        "preview": [
            {name: value[:200] for name, value in row.items()} for row in cleaned[:5]
        ],
        **stats,
    }


async def source_version(session, owner_id, dataset_id, version_id, settings):
    async with session.begin():
        dataset = await find_owned_dataset(session, owner_id, dataset_id)
        version = await find_owned_version(session, owner_id, dataset_id, version_id)
        if dataset is None or version is None or version.dataset_id != dataset_id:
            raise ApiError(404, "dataset_version_not_found", "数据版本不存在")
        if version.status != "ready":
            raise ApiError(409, "dataset_not_ready", "只有已解析版本可以清洗")
        source = await get_file_source(
            session, owner_id, version.artifact_id, settings.storage_dir
        )
        columns = (version.profile or {}).get("columns")
        if not columns:
            raise ApiError(409, "profile_unavailable", "数据版本缺少列信息")
    return source, columns


async def clean_version(
    session, owner_id, dataset_id, version_id, data, settings, *, idempotency_key=None
):
    operations = [operation.model_dump() for operation in data.operations]
    source, columns = await source_version(
        session, owner_id, dataset_id, version_id, settings
    )
    try:
        raw, preview = await asyncio.to_thread(
            prepare, source, columns, operations, version_id, settings.upload_max_bytes
        )
    except ValueError as error:
        raise ApiError(422, "invalid_cleaning", str(error)) from None
    if idempotency_key is None:
        return preview
    if data.preview_token != preview["preview_token"]:
        raise ApiError(
            409, "cleaning_preview_changed", "清洗操作与预览不一致，请重新预览"
        )
    stored = None
    committed = False
    try:
        # 数据集锁串行分配版本并检查幂等；同键重放不会再保存文件。
        async with session.begin():
            if (
                await find_owned_dataset(session, owner_id, dataset_id, for_update=True)
                is None
            ):
                raise ApiError(404, "dataset_not_found", "数据集不存在")
            existing = await session.scalar(
                select(DatasetVersion).where(
                    DatasetVersion.dataset_id == dataset_id,
                    DatasetVersion.profile["cleaning"]["idempotency_key"].astext
                    == idempotency_key,
                )
            )
            if existing is not None:
                if (
                    existing.profile["cleaning"]["request_hash"]
                    != preview["preview_token"]
                ):
                    raise ApiError(
                        409, "idempotency_conflict", "同一请求标识已用于其他清洗操作"
                    )
                return DatasetVersionDetail.model_validate(existing)
            version = await find_owned_version(
                session, owner_id, dataset_id, version_id
            )
            if version is None or version.status != "ready":
                raise ApiError(409, "dataset_not_ready", "来源版本已不可用")
            latest = await latest_version_number(session, dataset_id)
            if latest >= 100:
                raise UploadRejected(
                    409, "version_limit", "一个数据集最多保留100个版本"
                )
            stored = await asyncio.to_thread(
                store_upload,
                BytesIO(raw),
                "cleaned.csv",
                settings.storage_dir,
                settings.upload_max_bytes,
            )
            from app.modules.artifacts.service import ArtifactSource

            output_source = ArtifactSource(
                settings.storage_dir / stored.storage_key,
                stored.original_name,
                stored.size_bytes,
                stored.sha256,
            )
            profile, error = await asyncio.to_thread(run_parser, output_source)
            if error or profile is None:
                raise ApiError(
                    422, "cleaning_parse_failed", "清洗结果解析失败，未创建版本"
                )
            profile["cleaning"] = {
                "source_version_id": str(version_id),
                "source_sha256": source.sha256,
                "operations": operations,
                "request_hash": preview["preview_token"],
                "idempotency_key": idempotency_key,
                "input_rows": preview["input_rows"],
                "output_rows": preview["output_rows"],
                **{
                    name: preview[name]
                    for name in ("changed_cells", "removed_rows", "operation_counts")
                },
            }
            artifact_id = await register_file(session, owner_id, stored)
            result = DatasetVersion(
                dataset_id=dataset_id,
                artifact_id=artifact_id,
                version_no=latest + 1,
                status="ready",
                profile=profile,
            )
            await insert_version(session, result)
            output = DatasetVersionDetail.model_validate(result)
        committed = True
        return output
    finally:
        if stored is not None and not committed:
            await asyncio.shield(
                discard_unregistered_upload(
                    session.bind, owner_id, stored, settings.storage_dir
                )
            )
