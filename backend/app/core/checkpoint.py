"""LangGraph checkpointer 的生命周期。它自己建表，不掺进 Alembic 业务迁移。"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from app.core.config import Settings


def psycopg_dsn(settings: Settings) -> str:
    """业务连接走 asyncpg，checkpointer 走 psycopg，DSN 必须去掉驱动后缀。"""
    dsn = settings.database_url.get_secret_value()
    return dsn.replace("postgresql+asyncpg://", "postgresql://", 1)


@asynccontextmanager
async def open_checkpointer(settings: Settings) -> AsyncIterator[Any]:
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
    from psycopg import AsyncConnection
    from psycopg.rows import dict_row

    async with await AsyncConnection.connect(psycopg_dsn(settings), autocommit=True, prepare_threshold=0, row_factory=dict_row) as connection:
        # 独立 schema，避免 Alembic 将框架表误判成应删除的业务表。
        await connection.execute("CREATE SCHEMA IF NOT EXISTS datapilot_checkpoints")
        await connection.execute("SET search_path TO datapilot_checkpoints")
        saver = AsyncPostgresSaver(
            connection,
            serde=JsonPlusSerializer(
                allowed_msgpack_modules=[
                    ("app.modules.agents.contracts", name)
                    for name in (
                        "Proposal", "AnalysisPlan", "Period", "JoinPlan", "Claim",
                        "AnalysisResult", "VerificationIssue", "VerificationResult",
                        "AnalyticsPlan", "QueryTable", "SourceQueryPlan", "SourceQueryProposal",
                    )
                ] + [
                    ("app.modules.analytics.schemas", name)
                    for name in ("GroupSumParameters", "DescribeParameters", "CorrelationParameters", "AnomalyParameters", "ForecastParameters")
                ]
            ),
        )
        # setup() 幂等：表已存在时不会重复创建
        await saver.setup()
        yield saver
