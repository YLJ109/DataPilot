import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from app.core.database import Base
from app.modules.artifacts import models as artifact_models  # noqa: F401
from app.modules.dashboards import models as dashboard_models  # noqa: F401
from app.modules.datasets import models as dataset_models  # noqa: F401
from app.modules.evaluations import models as evaluation_models  # noqa: F401
from app.modules.identity import models  # noqa: F401  导入后登记模型
from app.modules.knowledge import models as knowledge_models  # noqa: F401
from app.modules.organizations import models as organization_models  # noqa: F401
from app.modules.reports import models as report_models  # noqa: F401
from app.modules.sources import models as source_models  # noqa: F401
from app.modules.tasks import models as task_models  # noqa: F401
from app.modules.workflows import models as workflow_models  # noqa: F401

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline():
    # 离线模式：生成 SQL 文本
    context.configure(
        url=Settings().database_url.get_secret_value(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection):
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations():
    # 独立迁移命令执行完就释放连接
    engine = create_async_engine(
        Settings().database_url.get_secret_value(),
        poolclass=pool.NullPool,
        hide_parameters=True,
        connect_args={"timeout": 5, "command_timeout": 10},
    )

    try:
        async with engine.connect() as connection:
            await connection.run_sync(do_run_migrations)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_async_migrations())
