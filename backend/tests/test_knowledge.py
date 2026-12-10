"""知识导入元数据、文件生命周期与真实账户隔离。"""

import asyncio
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import create_db_engine, get_session
from app.main import create_app
from app.modules.artifacts.models import Artifact
from app.modules.knowledge.models import (
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeIndexGeneration,
    KnowledgeReview,
    KnowledgeVersion,
)
from app.modules.knowledge.schemas import KnowledgeImport
from app.modules.knowledge.services.ingestion import create_imported_document


def metadata():
    return {
        "title": "  销售规则  ",
        "source_description": "  项目合成测试资料  ",
        "business_scope": "  电商销售  ",
        "valid_from": "2026-12-01T00:00:00+08:00",
        "valid_until": "2027-01-01T00:00:00+08:00",
    }


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("title", " "),
        ("source_description", " "),
        ("business_scope", " "),
        ("title", "bad\x00title"),
        ("source_description", "bad\x00source"),
        ("valid_from", "2026-12-01T00:00:00"),
        ("valid_until", "2027-01-01T00:00:00"),
        ("valid_until", "2026-12-01T00:00:00+08:00"),
        ("valid_until", "2026-11-30T00:00:00+08:00"),
        ("dataset_id", "invalid-uuid"),
        ("trust_level", "authoritative"),
    ],
)
def test_invalid_metadata(field, value):
    with pytest.raises(ValidationError):
        KnowledgeImport.model_validate({**metadata(), field: value})


def test_metadata_trimmed_and_open_ended():
    data = KnowledgeImport.model_validate({**metadata(), "valid_until": None})
    assert data.title == "销售规则"
    assert data.source_description == "项目合成测试资料"
    assert data.business_scope == "电商销售"
    assert data.valid_until is None


@pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1",
    reason="需要显式启用本地数据库回滚测试",
)
def test_postgres_knowledge_import_and_isolation(tmp_path):
    async def scenario():
        engine = create_db_engine(Settings().database_url.get_secret_value())
        marker = uuid4().hex
        content = (
            Path(__file__).parent / "fixtures/knowledge/sales-rules.md"
        ).read_bytes()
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
                        client=(f"knowledge-{marker}", 12345),
                        raise_app_exceptions=False,
                    )
                    options = dict(
                        transport=transport,
                        base_url="http://127.0.0.1:8000",
                        headers={"Origin": "http://127.0.0.1:5173"},
                        trust_env=False,
                    )
                    async with (
                        httpx.AsyncClient(**options) as a,
                        httpx.AsyncClient(**options) as b,
                    ):
                        endpoint = "/api/v1/knowledge/documents"

                        async def upload(
                            client, data=None, body=content, name="rules.md"
                        ):
                            return await client.post(
                                endpoint,
                                data=data if data is not None else metadata(),
                                files={"file": (name, body, "text/plain")},
                            )

                        assert (await upload(a)).status_code == 401
                        user_ids = []
                        for index, client in enumerate((a, b)):
                            account = {
                                "email": f"knowledge-{marker}-{index}@example.com",
                                "password": "KnowledgeTest-2026!",
                            }
                            registered = await client.post(
                                "/api/v1/auth/register", json=account
                            )
                            assert registered.status_code == 201
                            user_ids.append(UUID(registered.json()["id"]))
                            assert (
                                await client.post("/api/v1/auth/login", json=account)
                            ).status_code == 200

                        datasets = []
                        for client in (a, b):
                            result = await client.post(
                                "/api/v1/datasets", json={"name": "测试数据集"}
                            )
                            assert result.status_code == 201
                            datasets.append(result.json()["id"])

                        async def stats():
                            doc_ids = select(KnowledgeDocument.id).where(
                                KnowledgeDocument.owner_id.in_(user_ids)
                            )
                            version_ids = select(KnowledgeVersion.id).where(
                                KnowledgeVersion.document_id.in_(doc_ids)
                            )
                            conditions = [
                                (Artifact, Artifact.owner_id.in_(user_ids)),
                                (KnowledgeDocument, KnowledgeDocument.id.in_(doc_ids)),
                                (
                                    KnowledgeVersion,
                                    KnowledgeVersion.id.in_(version_ids),
                                ),
                                (
                                    KnowledgeChunk,
                                    KnowledgeChunk.version_id.in_(version_ids),
                                ),
                            ]
                            return tuple(
                                [
                                    await connection.scalar(
                                        select(func.count())
                                        .select_from(model)
                                        .where(condition)
                                    )
                                    for model, condition in conditions
                                ]
                            )

                        baseline = await stats()
                        bad_cases = [
                            (
                                {**metadata(), "source_description": " "},
                                content,
                                "x.md",
                                422,
                            ),
                            (
                                {**metadata(), "valid_until": "2026-01-01T00:00:00Z"},
                                content,
                                "x.md",
                                422,
                            ),
                            (
                                {**metadata(), "valid_from": "2026-12-01T00:00:00"},
                                content,
                                "x.md",
                                422,
                            ),
                            (
                                {**metadata(), "dataset_id": datasets[1]},
                                content,
                                "x.md",
                                404,
                            ),
                            (
                                {**metadata(), "dataset_id": str(uuid4())},
                                content,
                                "x.md",
                                404,
                            ),
                            (metadata(), b"\xff\xfe", "x.md", 422),
                            (metadata(), b" \n ", "x.md", 422),
                            (metadata(), b"a\x00b", "x.md", 422),
                            (metadata(), content, "x.csv", 415),
                            (metadata(), b"x" * (1024 * 1024 + 1), "x.txt", 413),
                        ]
                        for data, body, name, status in bad_cases:
                            result = await upload(a, data, body, name)
                            assert result.status_code == status, (
                                name,
                                data,
                                body[:30],
                                result.text,
                            )
                            assert await stats() == baseline
                            assert not list(tmp_path.iterdir())

                        denied = await a.post(
                            endpoint,
                            data=metadata(),
                            files={"file": ("x.md", content)},
                            headers={"Origin": "https://untrusted.invalid"},
                        )
                        assert denied.status_code == 403

                        result = await upload(
                            a, {**metadata(), "dataset_id": datasets[0]}
                        )
                        assert result.status_code == 201, result.text
                        payload = result.json()
                        assert payload["chunk_count"] == 2
                        version_id = UUID(payload["version_id"])
                        version = (
                            (
                                await connection.execute(
                                    select(KnowledgeVersion.__table__).where(
                                        KnowledgeVersion.id == version_id
                                    )
                                )
                            )
                            .mappings()
                            .one()
                        )
                        assert version["source_description"] == "项目合成测试资料"
                        assert version["business_scope"] == "电商销售"
                        assert version["dataset_id"] == UUID(datasets[0])
                        assert version["trust_level"] == "unreviewed"
                        assert (
                            version["valid_from"].isoformat()
                            == "2026-11-30T16:00:00+00:00"
                        )
                        key = await connection.scalar(
                            select(Artifact.storage_key).where(
                                Artifact.id == version["artifact_id"]
                            )
                        )
                        assert (tmp_path / key).read_bytes() == content
                        base = f"/api/v1/knowledge/versions/{version_id}"
                        read = await a.get(f"{base}/chunks", params={"page_size": 1})
                        assert read.status_code == 200
                        assert read.json()["total"] == 2
                        assert len(read.json()["items"]) == 1
                        assert (await b.get(f"{base}/chunks")).status_code == 404
                        assert (
                            await b.get(f"{base}/search", params={"q": "退款"})
                        ).status_code == 404
                        found = await a.get(f"{base}/search", params={"q": "退款"})
                        assert len(found.json()) == 1
                        assert (
                            await a.get(f"{base}/search", params={"q": "火星天气"})
                        ).json() == []

                        # 审核、真实 pgvector 入库及撤回；仅替换云端调用。
                        query = {
                            "question": "退款如何统计？",
                            "business_scope": "电商销售",
                            "as_of": "2026-12-15T00:00:00+08:00",
                            "dataset_id": datasets[0],
                            "limit": 2,
                        }
                        review_data = {
                            "action": "confirm_reference",
                            "confirmed": True,
                            "note": "已阅读合成测试资料并核对来源与适用范围",
                        }

                        async def synthetic_vectors(settings, texts):
                            return [
                                [float(i == position % 2) for i in range(1024)]
                                for position, _ in enumerate(texts)
                            ]

                        with (
                            patch("app.modules.rag.embeddings.create_embeddings"),
                            patch(
                                "app.modules.rag.embeddings.embed_texts",
                                new=AsyncMock(side_effect=synthetic_vectors),
                            ) as embed,
                        ):
                            blocked = await a.post(f"{base}/retrieve", json=query)
                            assert blocked.status_code == 200, blocked.text
                            assert blocked.json() == []
                            embed.assert_not_awaited()
                            assert (
                                await b.post(f"{base}/review", json=review_data)
                            ).status_code == 404
                            assert (
                                await a.post(
                                    f"{base}/review",
                                    json={**review_data, "confirmed": False},
                                )
                            ).status_code == 422
                            assert (
                                await a.post(
                                    f"{base}/review",
                                    json={
                                        **review_data,
                                        "trust_level": "authoritative",
                                    },
                                )
                            ).status_code == 422
                            assert (
                                await a.post(
                                    f"{base}/review",
                                    json=review_data,
                                    headers={"Origin": "https://untrusted.invalid"},
                                )
                            ).status_code == 403

                            reviewed = await a.post(f"{base}/review", json=review_data)
                            assert reviewed.status_code == 200, reviewed.text
                            assert reviewed.json()["trust_level"] == "reference"
                            assert reviewed.json()["changed"] is True
                            assert (
                                await a.post(f"{base}/review", json=review_data)
                            ).json()["changed"] is False

                            # 模拟上次构建被强杀：留下一个超时的 building 代次
                            stale_id = uuid4()
                            await connection.execute(
                                insert(KnowledgeIndexGeneration.__table__).values(
                                    id=stale_id,
                                    version_id=version_id,
                                    provider="bailian",
                                    embedding_model="text-embedding-v4",
                                    dimensions=1024,
                                    config_snapshot={
                                        "model": "text-embedding-v4",
                                        "dimensions": 1024,
                                        "input_format": "chunk-content-v1",
                                    },
                                    input_hash="0" * 64,
                                    expected_chunk_count=2,
                                    status="building",
                                    is_active=False,
                                    created_at=datetime.now(timezone.utc)
                                    - timedelta(hours=1),
                                )
                            )

                            built = await a.post(f"{base}/index")
                            assert built.status_code == 200, built.text
                            generation_id = built.json()["generation_id"]
                            status = await a.get(f"{base}/indexes/{generation_id}")
                            assert status.status_code == 200, status.text
                            assert status.json()["status"] == "ready"
                            assert status.json()["is_active"] is True
                            assert status.json()["saved_vector_count"] == 2
                            assert (
                                await b.get(f"{base}/indexes/{generation_id}")
                            ).status_code == 404

                            # 超时代次被标记为失败，且没有占用活跃索引
                            stale = (
                                (
                                    await connection.execute(
                                        select(
                                            KnowledgeIndexGeneration.__table__
                                        ).where(KnowledgeIndexGeneration.id == stale_id)
                                    )
                                )
                                .mappings()
                                .one()
                            )
                            assert stale["status"] == "failed"
                            assert stale["error_code"] == "index_build_stale"
                            assert stale["is_active"] is False

                            evidence = await a.post(f"{base}/retrieve", json=query)
                            assert evidence.status_code == 200, evidence.text
                            assert len(evidence.json()) == 2
                            assert all(
                                hit["version_id"] == str(version_id)
                                for hit in evidence.json()
                            )
                            assert all(
                                hit["generation_id"] == generation_id
                                for hit in evidence.json()
                            )
                            assert all(
                                hit["trust_level"] == "reference"
                                for hit in evidence.json()
                            )
                            assert evidence.json()[0]["distance"] == pytest.approx(0)
                            assert evidence.json()[1]["distance"] == pytest.approx(1)
                            calls = embed.await_count

                            for overrides in (
                                {"business_scope": "其他业务"},
                                {"as_of": "2026-11-30T23:59:59+08:00"},
                                {"as_of": "2027-01-01T00:00:00+08:00"},
                                {"dataset_id": None},
                            ):
                                excluded = await a.post(
                                    f"{base}/retrieve", json={**query, **overrides}
                                )
                                assert excluded.status_code == 200, excluded.text
                                assert excluded.json() == []
                            assert (
                                await b.post(f"{base}/retrieve", json=query)
                            ).status_code == 404
                            assert (
                                await a.post(
                                    f"{base}/retrieve",
                                    json={**query, "dataset_id": datasets[1]},
                                )
                            ).status_code == 404
                            assert embed.await_count == calls

                            withdrawn = await a.post(
                                f"{base}/review",
                                json={**review_data, "action": "withdraw_reference"},
                            )
                            assert withdrawn.status_code == 200, withdrawn.text
                            assert withdrawn.json()["trust_level"] == "unreviewed"
                            assert (
                                await a.post(f"{base}/retrieve", json=query)
                            ).json() == []
                            assert embed.await_count == calls

                            # 审核记录写入失败时，可信级别同样回滚。
                            with patch(
                                "app.modules.knowledge.services.review.insert_knowledge_review",
                                new=AsyncMock(side_effect=RuntimeError("injected")),
                            ):
                                assert (
                                    await a.post(f"{base}/review", json=review_data)
                                ).status_code == 500
                            assert (
                                await a.post(f"{base}/retrieve", json=query)
                            ).json() == []
                            assert embed.await_count == calls

                        reviews = (
                            (
                                await connection.execute(
                                    select(KnowledgeReview.__table__)
                                    .where(KnowledgeReview.version_id == version_id)
                                    .order_by(
                                        KnowledgeReview.created_at, KnowledgeReview.id
                                    )
                                )
                            )
                            .mappings()
                            .all()
                        )
                        assert len(reviews) == 2
                        assert {
                            (row["previous_level"], row["new_level"]) for row in reviews
                        } == {("unreviewed", "reference"), ("reference", "unreviewed")}
                        assert all(row["reviewer_id"] == user_ids[0] for row in reviews)
                        assert all(
                            row["note"] == review_data["note"] for row in reviews
                        )

                        # 明确的数据库中途失败：业务行全部回滚，未知提交结果保留磁盘文件。
                        before = await stats()
                        with patch(
                            "app.modules.knowledge.services.ingestion.insert_chunks",
                            new=AsyncMock(side_effect=RuntimeError("injected")),
                        ):
                            assert (await upload(a)).status_code == 500
                        assert await stats() == before
                        assert len(list(tmp_path.iterdir())) == 2

                        # 提交成功后丢失结果：不能误删已登记的原文件。
                        async def lose_result(*args, **kwargs):
                            await create_imported_document(*args, **kwargs)
                            raise RuntimeError("result lost after commit")

                        with patch(
                            "app.modules.knowledge.api.documents.create_imported_document",
                            new=lose_result,
                        ):
                            assert (await upload(a)).status_code == 500
                        after = await stats()
                        assert after == tuple(
                            x + delta for x, delta in zip(before, (1, 1, 1, 2))
                        )
                        keys = (
                            await connection.scalars(
                                select(Artifact.storage_key).where(
                                    Artifact.owner_id == user_ids[0]
                                )
                            )
                        ).all()
                        assert all((tmp_path / key).exists() for key in keys)
                finally:
                    await transaction.rollback()
        finally:
            await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1",
    reason="需要显式启用本地数据库回滚测试",
)
def test_postgres_business_evidence(tmp_path):
    async def scenario():
        engine = create_db_engine(Settings().database_url.get_secret_value())
        marker = uuid4().hex
        content = (
            Path(__file__).parent / "fixtures/knowledge/sales-rules.md"
        ).read_bytes()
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
                        client=(f"business-{marker}", 12345),
                        raise_app_exceptions=False,
                    )
                    options = dict(
                        transport=transport,
                        base_url="http://127.0.0.1:8000",
                        headers={"Origin": "http://127.0.0.1:5173"},
                        trust_env=False,
                    )
                    async with (
                        httpx.AsyncClient(**options) as a,
                        httpx.AsyncClient(**options) as b,
                    ):
                        for client, suffix in ((a, "a"), (b, "b")):
                            account = {
                                "email": f"business-{marker}-{suffix}@example.com",
                                "password": "BusinessTest-2026!",
                            }
                            assert (
                                await client.post("/api/v1/auth/register", json=account)
                            ).status_code == 201
                            assert (
                                await client.post("/api/v1/auth/login", json=account)
                            ).status_code == 200

                        dataset = await a.post(
                            "/api/v1/datasets", json={"name": "证据数据集"}
                        )
                        assert dataset.status_code == 201
                        dataset_id = dataset.json()["id"]

                        review_data = {
                            "action": "confirm_reference",
                            "confirmed": True,
                            "note": "核对来源与适用范围",
                        }

                        async def upload(client):
                            return await client.post(
                                "/api/v1/knowledge/documents",
                                data={**metadata(), "dataset_id": dataset_id},
                                files={"file": ("rules.md", content, "text/plain")},
                            )

                        async def synthetic_vectors(settings, texts):
                            return [
                                [float(i == position % 2) for i in range(1024)]
                                for position, _ in enumerate(texts)
                            ]

                        query = {
                            "question": "退款如何统计？",
                            "business_scope": "电商销售",
                            "as_of": "2026-12-15T00:00:00+08:00",
                            "dataset_id": dataset_id,
                        }

                        with (
                            patch("app.modules.rag.embeddings.create_embeddings"),
                            patch(
                                "app.modules.rag.embeddings.embed_texts",
                                new=AsyncMock(side_effect=synthetic_vectors),
                            ) as embed,
                        ):
                            # 未审核：不进入证据候选，也不必向量化
                            first = await upload(a)
                            assert first.status_code == 201, first.text
                            first_version = first.json()["version_id"]
                            first_document = first.json()["document_id"]
                            base1 = f"/api/v1/knowledge/versions/{first_version}"

                            # 列表接口只返回本人资料，并带出版本与片段数
                            listed = await a.get("/api/v1/knowledge/documents")
                            assert listed.status_code == 200, listed.text
                            body = listed.json()
                            assert body["total"] == 1
                            assert body["items"][0]["id"] == first_document
                            assert (
                                body["items"][0]["versions"][0]["id"] == first_version
                            )
                            assert body["items"][0]["versions"][0]["chunk_count"] == 2

                            assert (await b.get("/api/v1/knowledge/documents")).json()[
                                "total"
                            ] == 0

                            empty = await a.post(
                                "/api/v1/knowledge/evidence", json=query
                            )
                            assert empty.status_code == 200, empty.text
                            assert empty.json()["status"] == "insufficient"
                            assert empty.json()["candidates"] == []
                            assert embed.await_count == 0

                            # 审核但未建索引：仍没有可用候选
                            assert (
                                await a.post(f"{base1}/review", json=review_data)
                            ).status_code == 200
                            no_index = await a.post(
                                "/api/v1/knowledge/evidence", json=query
                            )
                            assert no_index.json()["status"] == "insufficient"
                            assert no_index.json()["candidates"] == []

                            # 建好索引：单来源，sufficient
                            assert (await a.post(f"{base1}/index")).status_code == 200
                            single = await a.post(
                                "/api/v1/knowledge/evidence", json=query
                            )
                            assert single.status_code == 200, single.text
                            body = single.json()
                            assert body["status"] == "sufficient"
                            assert len(body["candidates"]) == 1
                            assert body["candidates"][0]["version_id"] == first_version
                            assert body["candidates"][0]["hits"]

                            # 回答生成：有证据才调聊天模型，并回传引用
                            with patch(
                                "app.modules.knowledge.services.retrieval.generate_answer_text",
                                new=AsyncMock(return_value="退款按订单金额统计 [1]"),
                            ) as chat:
                                answered = await a.post(f"{base1}/answer", json=query)
                                assert answered.status_code == 200, answered.text
                                payload = answered.json()
                                assert payload["insufficient"] is False
                                assert payload["answer"] == "退款按订单金额统计 [1]"
                                assert len(payload["citations"]) == 2
                                assert chat.await_args.args[1] == query["question"]

                                # 证据不足：不调用聊天模型，明确说明无法回答
                                empty = await a.post(
                                    f"{base1}/answer",
                                    json={**query, "business_scope": "其他业务"},
                                )
                                assert empty.status_code == 200, empty.text
                                assert empty.json()["insufficient"] is True
                                assert empty.json()["citations"] == []
                                assert chat.await_count == 1

                            # 第二份同范围资料：多来源，不自动裁决
                            second = await upload(a)
                            assert second.status_code == 201, second.text
                            second_version = second.json()["version_id"]
                            base2 = f"/api/v1/knowledge/versions/{second_version}"
                            assert (
                                await a.post(f"{base2}/review", json=review_data)
                            ).status_code == 200
                            assert (await a.post(f"{base2}/index")).status_code == 200

                            multiple = await a.post(
                                "/api/v1/knowledge/evidence", json=query
                            )
                            assert multiple.status_code == 200, multiple.text
                            body = multiple.json()
                            assert body["status"] == "multiple_sources"
                            assert body["note"]
                            assert {
                                item["version_id"] for item in body["candidates"]
                            } == {first_version, second_version}

                            # 超出有效期：不够成证据
                            expired = await a.post(
                                "/api/v1/knowledge/evidence",
                                json={**query, "as_of": "2027-01-02T00:00:00+08:00"},
                            )
                            assert expired.json()["status"] == "insufficient"

                            # 业务范围不匹配
                            other_scope = await a.post(
                                "/api/v1/knowledge/evidence",
                                json={**query, "business_scope": "其他业务"},
                            )
                            assert other_scope.json()["status"] == "insufficient"

                            # 归属隔离：另一用户看不到这些资料
                            other_user = await b.post(
                                "/api/v1/knowledge/evidence",
                                json={**query, "dataset_id": None},
                            )
                            assert other_user.status_code == 200
                            assert other_user.json()["status"] == "insufficient"
                            assert other_user.json()["candidates"] == []
                finally:
                    await transaction.rollback()
        finally:
            await engine.dispose()

    asyncio.run(scenario())
