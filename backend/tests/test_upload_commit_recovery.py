"""真实PG提交后取消不能删除已提交版本的文件；正常回滚仍清理。"""

import asyncio
import os
from io import BytesIO
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSessionTransaction
from task_support import CSV, harness

from app.modules.artifacts.models import Artifact
from app.modules.artifacts.service import get_file_source
from app.modules.datasets import cleaning
from app.modules.datasets import service as datasets
from app.modules.datasets.analysis import read_analysis_rows
from app.modules.datasets.models import DatasetVersion
from app.modules.datasets.schemas import CleaningApplyRequest, CleaningPreviewRequest
from app.modules.sources import query
from app.modules.sources import service as sources

pytestmark = pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="真实独立schema事务回归"
)


@pytest.mark.parametrize("entry", ["cleaning", "query", "table"])
@pytest.mark.parametrize("failure", ["committed_cancel", "rollback"])
def test_upload_cleanup_respects_actual_commit(tmp_path, monkeypatch, entry, failure):
    async def scenario():
        async with harness(tmp_path) as (_, _, factory, settings, dataset, version):
            before = {path.name for path in tmp_path.iterdir()}
            module = cleaning if entry == "cleaning" else datasets
            original_insert = module.insert_version

            async def insert(session, value):
                await original_insert(session, value)
                if failure == "rollback":
                    raise RuntimeError("synthetic transaction failure")
                session.info["cancel_after_upload_commit"] = True

            monkeypatch.setattr(module, "insert_version", insert)
            original_exit = AsyncSessionTransaction.__aexit__

            async def exit_transaction(transaction, *args):
                await original_exit(transaction, *args)
                if args[0] is None and transaction.session.info.pop(
                    "cancel_after_upload_commit", False
                ):
                    raise asyncio.CancelledError()

            monkeypatch.setattr(AsyncSessionTransaction, "__aexit__", exit_transaction)
            async with factory() as session:
                if entry == "cleaning":
                    data = CleaningPreviewRequest(
                        operations=[{"kind": "trim", "columns": ["区域"]}]
                    )
                    preview = await cleaning.clean_version(
                        session,
                        dataset.owner_id,
                        dataset.id,
                        version.id,
                        data,
                        settings,
                    )
                    request = CleaningApplyRequest(
                        **data.model_dump(), preview_token=preview["preview_token"]
                    )
                    call = cleaning.clean_version(
                        session,
                        dataset.owner_id,
                        dataset.id,
                        version.id,
                        request,
                        settings,
                        idempotency_key="commit-recovery-test",
                    )
                else:

                    async def snapshot(*args):
                        return BytesIO(CSV.encode("utf-8"))

                    source = SimpleNamespace(id=dataset.id)
                    request = SimpleNamespace(
                        dataset_id=dataset.id,
                        sql="SELECT synthetic",
                        schema_name="approved",
                        table_name="sales",
                    )
                    if entry == "query":
                        monkeypatch.setattr(query, "query_csv", snapshot)
                        call = query.query_import(
                            session, dataset.owner_id, source, request, settings
                        )
                    else:
                        monkeypatch.setattr(sources, "snapshot_csv", snapshot)
                        call = sources.import_table(
                            session, dataset.owner_id, source, request, settings
                        )
                with pytest.raises(
                    asyncio.CancelledError
                    if failure == "committed_cancel"
                    else RuntimeError
                ):
                    await call
            async with factory() as session:
                versions = list(
                    await session.scalars(
                        select(DatasetVersion)
                        .where(DatasetVersion.dataset_id == dataset.id)
                        .order_by(DatasetVersion.version_no)
                    )
                )
                assert len(versions) == (2 if failure == "committed_cancel" else 1)
                if failure == "committed_cancel":
                    artifact = await session.get(Artifact, versions[-1].artifact_id)
                    source = await get_file_source(
                        session, dataset.owner_id, artifact.id, settings.storage_dir
                    )
                    assert source.path.is_file(), (
                        "committed version must retain its actual file"
                    )
                    assert len(read_analysis_rows(source)) == 4
                    assert artifact.sha256 and source.path.name not in before
                else:
                    assert {path.name for path in tmp_path.iterdir()} == before

    asyncio.run(scenario())


@pytest.mark.parametrize("resolution", ["commit", "timeout"])
def test_cleanup_waits_for_unfinished_registration_and_keeps_uncertain_files(
    tmp_path, resolution
):
    from app.modules.artifacts.service import (
        discard_unregistered_upload,
        register_file,
        store_upload,
    )

    async def scenario():
        async with harness(tmp_path) as (_, _, factory, settings, dataset, _):
            stored = store_upload(
                BytesIO(CSV.encode("utf-8")),
                "unresolved.csv",
                settings.storage_dir,
                settings.upload_max_bytes,
            )
            path = settings.storage_dir / stored.storage_key
            async with factory() as writer:
                transaction = await writer.begin()
                await register_file(writer, dataset.owner_id, stored)
                async with factory() as observer:
                    # This is the previous unsafe cleanup observation: the registered row is not yet visible.
                    assert (
                        await observer.scalar(
                            select(Artifact.id).where(
                                Artifact.storage_key == stored.storage_key
                            )
                        )
                        is None
                    )
                cleanup = asyncio.create_task(
                    discard_unregistered_upload(
                        writer.bind, dataset.owner_id, stored, settings.storage_dir
                    )
                )
                if resolution == "commit":
                    await asyncio.sleep(0.1)
                    assert not cleanup.done(), (
                        "cleanup must wait for the registration transaction"
                    )
                    await transaction.commit()
                    await cleanup
                    assert path.is_file()
                    async with factory() as observer:
                        assert (
                            await observer.scalar(
                                select(Artifact.id).where(
                                    Artifact.storage_key == stored.storage_key
                                )
                            )
                            is not None
                        )
                else:
                    await asyncio.wait_for(cleanup, 4)
                    assert path.is_file(), "lock timeout leaves uncertain files intact"
                    await transaction.rollback()
                    await discard_unregistered_upload(
                        writer.bind, dataset.owner_id, stored, settings.storage_dir
                    )
                    assert not path.exists(), "confirmed rollback still permits cleanup"

    asyncio.run(scenario())
