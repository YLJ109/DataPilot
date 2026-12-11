"""独立授权工作流派发器：只建立任务，不运行分析或调用模型。"""

import asyncio
import logging
import selectors
import signal
import sys
from uuid import uuid4

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import Settings
from app.core.database import create_db_engine
from app.main import create_app
from app.modules.workflows.service import run_once


async def main():
    settings = Settings(worker_enabled=False)
    create_app(settings)  # 注册现有业务模型；不启动API生命周期或任何分析worker。
    engine = create_db_engine(settings.database_url.get_secret_value())
    factory = async_sessionmaker(engine, expire_on_commit=False)
    stopped = asyncio.Event()
    worker_id = "workflow-" + uuid4().hex
    loop = asyncio.get_running_loop()
    for name in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(name, stopped.set)
        except NotImplementedError:
            pass
    try:
        while not stopped.is_set():
            try:
                await run_once(factory, settings, worker_id)
            except Exception as error:
                logging.error("workflow_scheduler_failed type=%s", type(error).__name__)
            try:
                await asyncio.wait_for(stopped.wait(), timeout=2)
            except TimeoutError:
                pass
    finally:
        await engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    if sys.platform == "win32":
        asyncio.run(
            main(),
            loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()),
        )
    else:
        asyncio.run(main())
