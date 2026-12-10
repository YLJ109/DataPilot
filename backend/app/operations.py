"""运维命令：只读检查，以及停写后的数据库/文件联合快照和隔离恢复。"""

import argparse
import asyncio
import hashlib
import json
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx
from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.core.config import Settings
from app.core.database import create_db_engine


def checksum(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def file_manifest(root):
    result = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError("快照目录不接受符号链接")
        if path.is_file():
            result[path.relative_to(root).as_posix()] = checksum(path)
    return result


def database_command(settings, container, command, *arguments, output=None):
    url = make_url(settings.database_url.get_secret_value())
    return subprocess.run(
        [
            "docker",
            "exec",
            container,
            command,
            "--username",
            url.username or "datapilot",
            *arguments,
        ],
        stdout=output if output is not None else subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True,
        timeout=600,
    )


def snapshot(settings, container, destination, *, quiesced):
    if not quiesced:
        raise ValueError("联合快照要求先停止 API、分析与解析 worker，再传 --quiesced")
    destination = destination.resolve()
    storage = settings.storage_dir.resolve()
    if destination == storage or storage in destination.parents:
        raise ValueError("快照不能写入应用文件目录")
    destination.mkdir(parents=True, exist_ok=False)
    url = make_url(settings.database_url.get_secret_value())
    # 失败保留未完成快照以便排错；只有最后写出的 manifest 才代表完整备份。
    with (destination / "database.dump").open("wb") as output:
        database_command(
            settings,
            container,
            "pg_dump",
            "--format=custom",
            "--no-owner",
            "--dbname",
            url.database,
            output=output,
        )
    if any(path.is_symlink() for path in storage.rglob("*")):
        raise ValueError("应用文件目录不能包含符号链接")
    shutil.copytree(storage, destination / "storage")
    manifest = {
        "format": 1,
        "created_at": datetime.now(UTC).isoformat(),
        "files": file_manifest(destination),
        "quiesced": True,
    }
    (destination / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
    )
    return {"snapshot": str(destination), "files": len(manifest["files"])}


def restore(settings, container, source, database, storage):
    import re

    if not re.fullmatch(r"datapilot_restore_[a-z0-9_]{1,48}", database):
        raise ValueError("恢复仅允许全新 datapilot_restore_ 前缀数据库")
    source, storage = source.resolve(), storage.resolve()
    if storage.exists() or source == storage or source in storage.parents:
        raise ValueError("恢复文件目录必须是快照之外的全新目录")
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    actual = file_manifest(source)
    actual.pop("manifest.json", None)
    if manifest.get("format") != 1 or manifest.get("files") != actual:
        raise ValueError("快照清单或文件校验不匹配，拒绝恢复")
    # createdb 遇已存在数据库即失败；绝不清库、覆盖或自动回滚业务数据库。
    database_command(settings, container, "createdb", database)
    # dump 通过 stdin 导入，不要求备份文件位于容器内。
    url = make_url(settings.database_url.get_secret_value())
    with (source / "database.dump").open("rb") as dump:
        subprocess.run(
            [
                "docker",
                "exec",
                "-i",
                container,
                "pg_restore",
                "--exit-on-error",
                "--no-owner",
                "--username",
                url.username or "datapilot",
                "--dbname",
                database,
            ],
            stdin=dump,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=600,
        )
    shutil.copytree(source / "storage", storage)
    return {"database": database, "storage": str(storage)}


async def status(settings):
    engine = create_db_engine(settings.database_url.get_secret_value())
    result = {"checked_at": datetime.now(UTC).isoformat(), "alerts": []}
    try:
        async with asyncio.timeout(10), engine.connect() as connection:
            result["tasks"] = dict(
                (
                    await connection.execute(
                        text(
                            "SELECT status, count(*) FROM analysis_tasks GROUP BY status"
                        )
                    )
                ).all()
            )
            row = (
                (
                    await connection.execute(
                        text("""
                SELECT count(*) FILTER (WHERE status IN ('running','cancelling')
                    AND lease_expires_at < now()) AS stale_leases,
                count(*) FILTER (WHERE status = 'pending'
                    AND created_at < now() - interval '10 minutes') AS delayed,
                count(*) FILTER (WHERE status = 'failed'
                    AND finished_at > now() - interval '1 hour') AS failed_last_hour
                FROM analysis_tasks
            """)
                    )
                )
                .mappings()
                .one()
            )
            result.update(dict(row))
            for table, key in (
                ("dataset_versions", "dataset_versions"),
                ("knowledge_index_generations", "knowledge_indexes"),
            ):
                result[key] = dict(
                    (
                        await connection.execute(
                            text(
                                f"SELECT status, count(*) FROM {table} GROUP BY status"
                            )
                        )
                    ).all()
                )
                if result[key].get("failed"):
                    result["alerts"].append(key + "_failed")
            for name in ("stale_leases", "delayed", "failed_last_hour"):
                if result[name]:
                    result["alerts"].append(name)
    except Exception:
        result["alerts"].append("database_unavailable")
    finally:
        await engine.dispose()
    try:
        key = settings.execution_token
        async with httpx.AsyncClient(timeout=5, trust_env=False) as client:
            response = await client.get(
                settings.execution_url.rstrip("/") + "/health",
                headers={
                    "Authorization": "Bearer " + (key.get_secret_value() if key else "")
                },
            )
            response.raise_for_status()
            result["executor"] = response.json()
    except Exception:
        result["alerts"].append("executor_unavailable")
    storage = settings.storage_dir
    result["storage_bytes"] = sum(
        path.stat().st_size
        for path in storage.rglob("*")
        if path.is_file() and not path.is_symlink()
    )
    disk = shutil.disk_usage(storage if storage.exists() else storage.parent)
    result["disk_free_bytes"] = disk.free
    if disk.free < 1024**3:
        result["alerts"].append("disk_space_low")
    return result


async def release(settings, manifest_path, compose_files):
    """同一入口发布或切回旧镜像；仅接受明确兼容当前数据库的不可变镜像。"""
    import re
    import tempfile

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    images = manifest.get("images", {})
    services = {"api", "worker", "dataset_worker", "executor", "web"}
    if set(images) != services or any(
        not re.fullmatch(r"[a-zA-Z0-9./:_-]+@sha256:[0-9a-f]{64}", value)
        for value in images.values()
    ):
        raise ValueError("发布清单必须列出五个服务的不可变镜像摘要")
    if len({images[name] for name in ("api", "worker", "dataset_worker")}) != 1:
        raise ValueError("API 与后台进程必须使用相同版本")
    engine = create_db_engine(settings.database_url.get_secret_value())
    try:
        async with engine.connect() as connection:
            heads = set(
                (
                    await connection.execute(
                        text("SELECT version_num FROM alembic_version")
                    )
                ).scalars()
            )
    finally:
        await engine.dispose()
    if not heads or heads != set(manifest.get("database_heads", [])):
        raise ValueError("镜像声明兼容的数据库版本与当前版本不匹配，拒绝发布/回退")
    # 显式传 compose 文件，不查找其他工作区；不降级数据库、不自动拉取或迁移。
    with tempfile.TemporaryDirectory(prefix="datapilot-release-") as directory:
        override = Path(directory) / "images.json"
        override.write_text(
            json.dumps(
                {"services": {name: {"image": image} for name, image in images.items()}}
            ),
            encoding="utf-8",
        )
        arguments = ["docker", "compose"]
        for path in compose_files:
            arguments.extend(["-f", str(path.resolve())])
        arguments.extend(
            [
                "-f",
                str(override),
                "up",
                "-d",
                "--no-build",
                "--pull",
                "never",
                "--wait",
                "--wait-timeout",
                "120",
                *sorted(services),
            ]
        )
        subprocess.run(
            arguments,
            check=True,
            timeout=180,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    return {"release": manifest.get("version"), "database_heads": sorted(heads)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status")
    deployment = commands.add_parser("release")
    deployment.add_argument("--manifest", type=Path, required=True)
    deployment.add_argument("--compose", type=Path, action="append", required=True)
    backup = commands.add_parser("snapshot")
    backup.add_argument("--container", required=True)
    backup.add_argument("--output", type=Path, required=True)
    backup.add_argument("--quiesced", action="store_true")
    recovery = commands.add_parser("restore")
    recovery.add_argument("--container", required=True)
    recovery.add_argument("--source", type=Path, required=True)
    recovery.add_argument("--database", required=True)
    recovery.add_argument("--storage", type=Path, required=True)
    args = parser.parse_args()
    settings = Settings()
    try:
        if args.command in {"status", "release"}:
            operation = (
                status(settings)
                if args.command == "status"
                else release(settings, args.manifest, args.compose)
            )
            if sys.platform == "win32":
                import selectors

                with asyncio.Runner(
                    loop_factory=lambda: asyncio.SelectorEventLoop(
                        selectors.SelectSelector()
                    )
                ) as runner:
                    result = runner.run(operation)
            else:
                result = asyncio.run(operation)
        elif args.command == "snapshot":
            result = snapshot(
                settings, args.container, args.output, quiesced=args.quiesced
            )
        else:
            result = restore(
                settings, args.container, args.source, args.database, args.storage
            )
        print(json.dumps(result, ensure_ascii=False))
        return 2 if result.get("alerts") else 0
    except Exception:
        print(
            "运维操作失败；检查参数、容器状态与快照完整性。未自动覆盖现有数据库。",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
