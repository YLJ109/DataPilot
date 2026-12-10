"""数据集输入边界与两个真实账户之间的资源隔离。"""

import asyncio
import os
import time
from hashlib import sha256
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import create_db_engine, get_session
from app.main import create_app
from app.modules.artifacts.cleanup import cleanup_orphan_files
from app.modules.artifacts.models import Artifact
from app.modules.datasets import repository
from app.modules.datasets.models import Dataset, DatasetVersion
from app.modules.datasets.schemas import DatasetCreate
from app.modules.datasets.service import process_dataset_version


@pytest.mark.parametrize("name", ["", "   ", "a" * 121])
def test_invalid_dataset_name(name):
    with pytest.raises(ValidationError):
        DatasetCreate(name=name)


def test_dataset_name_is_trimmed():
    assert DatasetCreate(name="  销售数据  ").name == "销售数据"


def test_client_cannot_supply_owner():
    with pytest.raises(ValidationError):
        DatasetCreate.model_validate({"name": "销售数据", "owner_id": str(uuid4())})


@pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1",
    reason="需要显式启用本地数据库回滚测试",
)
def test_postgres_two_user_dataset_isolation(tmp_path):
    async def scenario():
        engine = create_db_engine(Settings().database_url.get_secret_value())
        marker = uuid4().hex
        try:
            async with engine.connect() as connection:
                transaction = await connection.begin()
                try:
                    app = create_app(Settings(storage_dir=tmp_path))

                    async def isolated_session():
                        async with AsyncSession(
                            bind=connection,
                            expire_on_commit=False,
                            join_transaction_mode="create_savepoint",
                        ) as session:
                            yield session

                    app.dependency_overrides[get_session] = isolated_session
                    transport = httpx.ASGITransport(
                        app=app,
                        client=(f"datasets-test-{marker}", 12345),
                        raise_app_exceptions=False,
                    )
                    options = {
                        "transport": transport,
                        "base_url": "http://127.0.0.1:8000",
                        "headers": {"Origin": "http://127.0.0.1:5173"},
                        "trust_env": False,
                    }
                    async with (
                        httpx.AsyncClient(**options) as a,
                        httpx.AsyncClient(**options) as b,
                    ):
                        # 无身份时，合法来源也不能创建或读取。
                        assert (
                            await a.post("/api/v1/datasets", json={"name": "测试"})
                        ).status_code == 401
                        assert (
                            await a.get(f"/api/v1/datasets/{uuid4()}")
                        ).status_code == 401

                        user_ids = []
                        for index, client in enumerate((a, b)):
                            account = {
                                "email": f"datasets-{marker}-{index}@example.com",
                                "password": "DatasetTest-2026!",
                            }
                            registered = await client.post(
                                "/api/v1/auth/register", json=account
                            )
                            assert registered.status_code == 201
                            user_ids.append(UUID(registered.json()["id"]))
                            assert (
                                await client.post("/api/v1/auth/login", json=account)
                            ).status_code == 200

                        paths = []
                        for index, client in enumerate((a, b)):
                            created = await client.post(
                                "/api/v1/datasets",
                                json={"name": f"  销售数据{index}  "},
                            )
                            assert created.status_code == 201
                            assert created.json()["name"] == f"销售数据{index}"
                            dataset_id = UUID(created.json()["id"])
                            owner = await connection.scalar(
                                select(Dataset.owner_id).where(Dataset.id == dataset_id)
                            )
                            assert owner == user_ids[index]
                            paths.append(f"/api/v1/datasets/{dataset_id}")
                            own = await client.get(paths[-1])
                            assert own.status_code == 200
                            assert own.json() == created.json()
                            assert own.headers["Cache-Control"] == "no-store"

                        # 上传经过真实存储、文件登记与版本事务。
                        content = b"region,sales\nEast,100\n"
                        upload_path = f"{paths[0]}/versions"
                        for number in (1, 2):
                            uploaded = await a.post(
                                upload_path,
                                files={"file": ("sales.csv", content, "text/csv")},
                            )
                            assert uploaded.status_code == 201
                            assert uploaded.json()["version_no"] == number
                            assert uploaded.json()["status"] == "uploaded"
                            artifact = (
                                await connection.execute(
                                    select(
                                        Artifact.storage_key,
                                        Artifact.sha256,
                                        Artifact.size_bytes,
                                        Artifact.owner_id,
                                    )
                                    .join(
                                        DatasetVersion,
                                        DatasetVersion.artifact_id == Artifact.id,
                                    )
                                    .where(
                                        DatasetVersion.id == UUID(uploaded.json()["id"])
                                    )
                                )
                            ).one()
                            assert artifact.owner_id == user_ids[0]
                            assert artifact.size_bytes == len(content)
                            assert artifact.sha256 == sha256(content).hexdigest()
                            assert (
                                tmp_path / artifact.storage_key
                            ).read_bytes() == content

                        # 越权和非法文件都不增加磁盘文件或版本。
                        for client, filename, body, expected in (
                            (b, "sales.csv", content, 404),
                            (a, "bad.exe", content, 415),
                            (a, "empty.csv", b"", 422),
                        ):
                            failed = await client.post(
                                upload_path, files={"file": (filename, body)}
                            )
                            assert failed.status_code == expected
                        app.state.settings.upload_max_bytes = 3
                        oversized = await a.post(
                            upload_path, files={"file": ("big.csv", content)}
                        )
                        assert oversized.status_code == 413
                        app.state.settings.upload_max_bytes = 10 * 1024 * 1024
                        assert len(list(tmp_path.iterdir())) == 2

                        # 文件登记后版本插入失败，数据库两张表一起回滚。
                        with patch(
                            "app.modules.datasets.service.insert_version",
                            new=AsyncMock(
                                side_effect=RuntimeError("injected insert failure")
                            ),
                        ):
                            failed = await a.post(
                                upload_path, files={"file": ("retry.csv", content)}
                            )
                        assert failed.status_code == 500
                        assert (
                            await connection.scalar(
                                select(func.count())
                                .select_from(Artifact)
                                .where(Artifact.owner_id == user_ids[0])
                            )
                            == 2
                        )
                        assert (
                            await connection.scalar(
                                select(func.count())
                                .select_from(DatasetVersion)
                                .where(
                                    DatasetVersion.dataset_id
                                    == UUID(paths[0].rsplit("/", 1)[1])
                                )
                            )
                            == 2
                        )
                        # 完整文件保留待对账；临时目录由测试框架清理。
                        assert len(list(tmp_path.iterdir())) == 3

                        # 解析的领取和结果提交使用真实数据库，文件为临时 CSV。
                        version_id = UUID(uploaded.json()["id"])
                        async with AsyncSession(
                            bind=connection,
                            expire_on_commit=False,
                            join_transaction_mode="create_savepoint",
                        ) as processing_session:
                            assert not await process_dataset_version(
                                processing_session, user_ids[1], version_id, tmp_path
                            )
                            assert await process_dataset_version(
                                processing_session, user_ids[0], version_id, tmp_path
                            )
                            # 已完成版本不重复解析，也不覆盖原结果。
                            assert not await process_dataset_version(
                                processing_session, user_ids[0], version_id, tmp_path
                            )
                        parsed = (
                            await connection.execute(
                                select(
                                    DatasetVersion.status,
                                    DatasetVersion.profile,
                                    DatasetVersion.error_message,
                                ).where(DatasetVersion.id == version_id)
                            )
                        ).one()
                        assert parsed.status == "ready"
                        assert parsed.profile["row_count"] == 1
                        assert parsed.profile["preview"] == [
                            {"region": "East", "sales": "100"}
                        ]
                        assert parsed.error_message is None

                        # 在持有真实会话锁时接管遗留 processing，模拟旧 Worker 退出。
                        lock_key = func.hashtextextended(
                            f"datapilot:dataset:{version_id}", 0
                        )
                        assert await connection.scalar(
                            select(func.pg_try_advisory_lock(lock_key))
                        )
                        try:
                            await connection.execute(
                                update(DatasetVersion)
                                .where(DatasetVersion.id == version_id)
                                .values(status="processing")
                            )
                            async with AsyncSession(
                                bind=connection,
                                expire_on_commit=False,
                                join_transaction_mode="create_savepoint",
                            ) as processing_session:
                                async with processing_session.begin():
                                    await repository.recover_processing_version(
                                        processing_session, version_id
                                    )
                                assert await process_dataset_version(
                                    processing_session,
                                    user_ids[0],
                                    version_id,
                                    tmp_path,
                                )
                        finally:
                            await connection.execute(
                                select(func.pg_advisory_unlock(lock_key))
                            )

                        invalid_csv = await a.post(
                            upload_path, files={"file": ("invalid.csv", b"a,a\n1,2\n")}
                        )
                        assert invalid_csv.status_code == 201
                        failed_version_id = UUID(invalid_csv.json()["id"])
                        async with AsyncSession(
                            bind=connection,
                            expire_on_commit=False,
                            join_transaction_mode="create_savepoint",
                        ) as processing_session:
                            assert await process_dataset_version(
                                processing_session,
                                user_ids[0],
                                failed_version_id,
                                tmp_path,
                            )
                        rejected = (
                            await connection.execute(
                                select(
                                    DatasetVersion.status,
                                    DatasetVersion.profile,
                                    DatasetVersion.error_message,
                                ).where(DatasetVersion.id == failed_version_id)
                            )
                        ).one()
                        assert rejected.status == "failed"
                        assert rejected.profile is None
                        assert "重复列名" in rejected.error_message

                        detail_path = f"{upload_path}/{version_id}"
                        detail = await a.get(detail_path)
                        assert detail.status_code == 200
                        assert detail.json()["profile"]["row_count"] == 1
                        assert "artifact_id" not in detail.json()
                        assert (await b.get(detail_path)).status_code == 404
                        assert (
                            await a.get(f"{paths[1]}/versions/{version_id}")
                        ).status_code == 404
                        downloaded = await a.get(f"{detail_path}/download")
                        assert downloaded.status_code == 200
                        assert downloaded.content == content
                        assert downloaded.headers["X-Content-Type-Options"] == "nosniff"
                        assert (
                            await b.get(f"{detail_path}/download")
                        ).status_code == 404

                        listed = await a.get(
                            "/api/v1/datasets", params={"page_size": 1}
                        )
                        assert listed.status_code == 200
                        assert listed.json()["total"] == 1
                        assert listed.json()["items"][0]["version_count"] == 3
                        assert listed.json()["items"][0]["latest_status"] == "failed"
                        assert (
                            await a.get("/api/v1/datasets", params={"status": "failed"})
                        ).json()["total"] == 1
                        assert (
                            await b.get("/api/v1/datasets", params={"status": "failed"})
                        ).json()["total"] == 0
                        assert (
                            await a.get("/api/v1/datasets", params={"q": "%"})
                        ).json()["total"] == 0
                        assert (
                            await a.get("/api/v1/datasets", params={"page": 0})
                        ).status_code == 422
                        paged_versions = await a.get(
                            upload_path, params={"page_size": 1}
                        )
                        assert paged_versions.json()["total"] == 3
                        assert paged_versions.json()["items"][0]["version_no"] == 3
                        assert (await b.get(upload_path)).status_code == 404

                        extra = await a.post(
                            "/api/v1/datasets", json={"name": "额外数据集"}
                        )
                        extra_path = f"/api/v1/datasets/{extra.json()['id']}"
                        page_one = (
                            await a.get(
                                "/api/v1/datasets", params={"page_size": 1, "page": 1}
                            )
                        ).json()
                        page_two = (
                            await a.get(
                                "/api/v1/datasets", params={"page_size": 1, "page": 2}
                            )
                        ).json()
                        assert page_one["total"] == page_two["total"] == 2
                        assert page_one["items"][0]["id"] != page_two["items"][0]["id"]
                        assert (
                            await b.patch(extra_path, json={"name": "越权"})
                        ).status_code == 404
                        assert (
                            await a.patch(extra_path, json={"name": "更新后的数据集"})
                        ).json()["name"] == "更新后的数据集"
                        assert (await a.delete(extra_path)).status_code == 204

                        # 解析期间不能删除；失败重试必须是当前所有者。
                        await connection.execute(
                            update(DatasetVersion)
                            .where(DatasetVersion.id == version_id)
                            .values(status="processing")
                        )
                        assert (await a.delete(paths[0])).status_code == 409
                        await connection.execute(
                            update(DatasetVersion)
                            .where(DatasetVersion.id == version_id)
                            .values(status="ready")
                        )
                        assert (
                            await b.post(f"{upload_path}/{failed_version_id}/retry")
                        ).status_code == 404
                        assert (
                            await a.post(f"{upload_path}/{failed_version_id}/retry")
                        ).json()["status"] == "uploaded"
                        assert (await a.post(f"{detail_path}/retry")).status_code == 409

                        # 双向隔离；无权与不存在的响应一致。
                        missing = await a.get(f"/api/v1/datasets/{uuid4()}")
                        assert missing.status_code == 404
                        for client, path in ((a, paths[1]), (b, paths[0])):
                            denied = await client.get(path)
                            assert denied.status_code == 404
                            assert denied.json() == missing.json()

                        for body in (
                            {"name": "伪造归属", "owner_id": str(user_ids[1])},
                            {"name": "  "},
                        ):
                            assert (
                                await a.post("/api/v1/datasets", json=body)
                            ).status_code == 422
                        assert (
                            await a.get("/api/v1/datasets/not-a-uuid")
                        ).status_code == 422
                        forbidden = await a.post(
                            "/api/v1/datasets",
                            headers={"Origin": "https://untrusted.example"},
                            json={"name": "拒绝创建"},
                        )
                        assert forbidden.status_code == 403
                        assert (await a.delete(paths[0])).status_code == 204
                        assert (await a.get(paths[0])).status_code == 404
                        # 只剩故障注入时刻意保留的一个完整孤儿文件。
                        assert len(list(tmp_path.iterdir())) == 1
                        async with AsyncSession(
                            bind=connection, join_transaction_mode="create_savepoint"
                        ) as cleanup_session:
                            async with cleanup_session.begin():
                                # 新文件不清理；仅对过期、未登记的专用文件执行对账。
                                assert (
                                    await cleanup_orphan_files(
                                        cleanup_session, tmp_path
                                    )
                                    == []
                                )
                                orphan = next(tmp_path.iterdir())
                                old = time.time() - 25 * 60 * 60
                                os.utime(orphan, (old, old))
                                assert await cleanup_orphan_files(
                                    cleanup_session, tmp_path
                                ) == [orphan.name]
                                assert orphan.exists()
                                assert await cleanup_orphan_files(
                                    cleanup_session, tmp_path, apply=True
                                ) == [orphan.name]
                                assert not orphan.exists()
                        assert (await a.post("/api/v1/auth/logout")).status_code == 204
                        assert (await a.get(paths[0])).status_code == 401
                        # 通过另一个已登录客户端，只删除自己创建的空数据集。
                        assert (await b.delete(paths[0])).status_code == 404
                        assert (await b.delete(paths[1])).status_code == 204
                finally:
                    await transaction.rollback()
        finally:
            await engine.dispose()

    asyncio.run(scenario())
