"""独立 worker 入口：python -m app.worker。"""

import argparse
import asyncio
import logging
import selectors
import signal
import sys
from datetime import datetime

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.checkpoint import open_checkpointer
from app.core.config import Settings
from app.core.database import create_db_engine
from app.modules.artifacts import models as artifact_models  # noqa: F401
from app.modules.datasets import models as dataset_models  # noqa: F401
from app.modules.identity import models as identity_models  # noqa: F401
from app.modules.sources import models as source_models  # noqa: F401
from app.modules.tasks.worker import WorkerLoop


def created_after_argument(value):
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError
        return parsed
    except ValueError:
        raise argparse.ArgumentTypeError("--created-after必须是含时区的ISO8601时间") from None


async def main(created_after=None):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = Settings()
    engine = create_db_engine(settings.database_url.get_secret_value())
    stopped = asyncio.Event()
    loop = asyncio.get_running_loop()
    for name in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(name, stopped.set)
        except NotImplementedError:
            pass
    try:
        async with open_checkpointer(settings) as saver:
            worker = WorkerLoop(
                async_sessionmaker(engine, expire_on_commit=False), settings, saver,
                created_after=created_after,
            )
            worker.start()
            try:
                await stopped.wait()
            finally:
                await worker.stop()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--created-after", type=created_after_argument)
    args = parser.parse_args()
    if sys.platform == "win32":
        asyncio.run(
            main(args.created_after),
            loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector()),
        )
    else:
        asyncio.run(main(args.created_after))
