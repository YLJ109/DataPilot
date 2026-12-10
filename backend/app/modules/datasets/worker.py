"""独立执行：python -m app.modules.datasets.worker [--once]。"""

import argparse
import asyncio
import logging
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import create_db_engine
from app.modules.datasets import repository
from app.modules.datasets.service import process_dataset_version

logger = logging.getLogger(__name__)


async def run_batch(engine, storage_dir, version_id=None):
    async with AsyncSession(engine) as session:
        async with session.begin():
            jobs = await repository.pending_versions(session, version_id=version_id)
    processed = 0
    for version_id, owner_id in jobs:
        async with engine.connect() as connection:
            key = func.hashtextextended(f"datapilot:dataset:{version_id}", 0)
            acquired = await connection.scalar(select(func.pg_try_advisory_lock(key)))
            await connection.commit()
            if not acquired:
                continue
            try:
                backend_pid = await connection.scalar(select(func.pg_backend_pid()))
                await connection.commit()
                async with AsyncSession(
                    bind=connection, expire_on_commit=False
                ) as session:
                    async with session.begin():
                        # 原进程退出后锁自动释放，新 Worker 才能接管 processing。
                        await repository.recover_processing_version(session, version_id)
                    saved = await process_dataset_version(
                        session,
                        owner_id,
                        version_id,
                        storage_dir,
                        lock_backend_pid=backend_pid,
                    )
                    processed += int(saved)
            except Exception as error:
                logger.error("版本 %s 处理失败：%s", version_id, type(error).__name__)
                await connection.rollback()
            finally:
                try:
                    await connection.execute(select(func.pg_advisory_unlock(key)))
                    await connection.commit()
                except Exception:
                    # 禁止把带有会话锁的连接归还池中。
                    await connection.invalidate()
    return processed


async def main(once=False, version_id=None):
    settings = Settings()
    engine = create_db_engine(settings.database_url.get_secret_value())
    try:
        while True:
            try:
                processed = await run_batch(engine, settings.storage_dir, version_id)
                if once:
                    print(f"已保存解析结果：{processed} 个版本")
                    return
            except Exception as error:
                logger.error("Worker 本轮失败：%s", type(error).__name__)
                if once:
                    raise SystemExit(1) from None
            await asyncio.sleep(2)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="只处理一批待解析版本")
    parser.add_argument("--version-id", type=UUID, help="仅处理指定版本，用于定向验收")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    try:
        asyncio.run(main(args.once, args.version_id))
    except KeyboardInterrupt:
        pass
