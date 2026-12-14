import asyncio
import os
from hashlib import sha256
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.core.config import Settings
from app.core.database import create_db_engine
from app.modules.artifacts.service import ArtifactSource
from app.modules.datasets.runner import run_parser


def test_isolated_parser_and_integrity_check(tmp_path):
    content = b"code,value\n001,10\n002,\n"
    path = tmp_path / "input"
    path.write_bytes(content)
    source = ArtifactSource(
        path, "sales.csv", len(content), sha256(content).hexdigest()
    )
    profile, error = run_parser(source)
    assert error is None
    assert profile["row_count"] == 2
    assert profile["preview"][0]["code"] == "001"
    path.write_bytes(b"changed")
    profile, error = run_parser(source)
    assert profile is None
    assert "校验失败" in error


@pytest.mark.parametrize(
    "content", [b"co\x00de,value\n001,10\n", b"code,value\n001,1\x000\n"]
)
def test_isolated_parser_rejects_nul_without_returning_unsafe_profile(
    tmp_path, content
):
    path = tmp_path / "input"
    path.write_bytes(content)
    source = ArtifactSource(path, "nul.csv", len(content), sha256(content).hexdigest())
    profile, error = run_parser(source)
    assert profile is None
    assert "NUL" in error
    assert "\x00" not in error


@pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="需要 PostgreSQL"
)
def test_worker_lock_exclusion_and_crash_release():
    async def scenario():
        engine = create_db_engine(Settings().database_url.get_secret_value())
        key = func.hashtextextended(f"datapilot:test:{uuid4()}", 0)
        try:
            async with engine.connect() as first, engine.connect() as second:
                assert await first.scalar(select(func.pg_try_advisory_lock(key)))
                await first.commit()
                assert not await second.scalar(select(func.pg_try_advisory_lock(key)))
                await second.commit()
                # 实际关闭持锁连接，模拟 Worker 连接丢失。
                await first.invalidate()
                acquired = False
                for _ in range(20):
                    acquired = await second.scalar(
                        select(func.pg_try_advisory_lock(key))
                    )
                    await second.commit()
                    if acquired:
                        break
                    await asyncio.sleep(0.01)
                assert acquired
                await second.execute(select(func.pg_advisory_unlock(key)))
                await second.commit()
        finally:
            await engine.dispose()

    asyncio.run(scenario())
