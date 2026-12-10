"""残留文件对账：默认只预览；--apply 才清理超过 24 小时的未登记文件。"""

import argparse
import asyncio
import re
import time
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import create_db_engine
from app.modules.artifacts.repository import registered_storage_keys


async def cleanup_orphan_files(
    session: AsyncSession, storage_dir: Path, *, apply=False
):
    root = storage_dir.resolve()
    if root == Path(root.anchor):
        raise ValueError("存储目录不能是磁盘根目录")
    if not root.exists():
        return []
    candidates = []
    cutoff = time.time() - 24 * 60 * 60
    # 限定专用目录、服务器文件名和年龄；不递归，不跟随符号链接。
    for path in root.iterdir():
        if path.is_symlink() or not path.is_file():
            continue
        if not (
            re.fullmatch(r"[0-9a-f]{32}", path.name) or path.name.startswith(".upload-")
        ):
            continue
        if path.stat().st_mtime < cutoff:
            candidates.append(path)
        if len(candidates) >= 1000:
            break
    registered = await registered_storage_keys(
        session, [path.name for path in candidates]
    )
    orphans = [path for path in candidates if path.name not in registered]
    if apply:
        for path in orphans:
            path.unlink(missing_ok=True)
    return [path.name for path in orphans]


async def main(apply):
    settings = Settings()
    engine = create_db_engine(settings.database_url.get_secret_value())
    try:
        async with AsyncSession(engine) as session:
            async with session.begin():
                files = await cleanup_orphan_files(
                    session, settings.storage_dir, apply=apply
                )
        print(
            f"{'已清理' if apply else '待清理预览'}：{len(files)} 个超过 24 小时的未登记文件"
        )
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    asyncio.run(main(parser.parse_args().apply))
