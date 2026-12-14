"""Invalid text reaches a terminal parse failure and cannot poison the worker queue."""

import asyncio
import os
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DataError
from task_support import harness

from app.modules.datasets.models import DatasetVersion
from app.modules.datasets.worker import run_batch

pytestmark = pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="需要显式启用数据库测试"
)


def test_nul_upload_fails_once_and_does_not_block_next_upload(tmp_path):
    async def scenario():
        async with harness(tmp_path) as (owner, _, factory, settings, dataset, _):
            endpoint = f"/api/v1/datasets/{dataset.id}/versions"
            bad = await owner.post(
                endpoint, files={"file": ("invalid.csv", b"name,value\nA,1\x002\n")}
            )
            good = await owner.post(
                endpoint, files={"file": ("valid.csv", b"name,value\nB,42\n")}
            )
            assert bad.status_code == good.status_code == 201
            async with factory() as session:
                engine = session.bind
                # Demonstrate the actual JSONB boundary that previously aborted saving.
                with pytest.raises(DataError) as rejected:
                    await session.execute(text('SELECT \'{"value":"\\u0000"}\'::jsonb'))
                assert rejected.value.orig.sqlstate == "22P05"
                await session.rollback()
            assert await run_batch(engine, settings.storage_dir) == 2
            async with factory() as session:
                invalid = await session.get(DatasetVersion, UUID(bad.json()["id"]))
                valid = await session.get(DatasetVersion, UUID(good.json()["id"]))
                assert invalid.status == "failed"
                assert invalid.profile is None
                assert (
                    "NUL" in invalid.error_message
                    and "\x00" not in invalid.error_message
                )
                assert valid.status == "ready" and valid.profile["row_count"] == 1
            assert await run_batch(engine, settings.storage_dir) == 0

    asyncio.run(scenario())
