import asyncio
import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.core.database import Base, create_db_engine
from app.main import create_app
from app.modules.artifacts.models import Artifact
from app.modules.identity.models import User
from app.modules.knowledge.models import (
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeEmbedding,
    KnowledgeIndexGeneration,
    KnowledgeVersion,
)
from app.modules.knowledge.repository import find_index_generation, find_owned_version
from app.modules.knowledge.schemas import EvidenceQuery, KnowledgeEvidence
from app.modules.knowledge.services import retrieval
from app.modules.rag.errors import KnowledgeIndexRejected


@pytest.mark.skipif(os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="需要显式启用真实数据库隔离测试")
@pytest.mark.parametrize("change", ["archived", "index_switched", "inapplicable", "comparison"])
def test_answer_observes_other_transaction_changes_with_cached_objects(monkeypatch, change):
    async def scenario():
        settings = Settings(worker_enabled=False)
        create_app(settings)
        schema = "knowledge_race_" + uuid4().hex
        admin = create_db_engine(settings.database_url.get_secret_value())
        engine = create_async_engine(
            settings.database_url.get_secret_value(), hide_parameters=True,
            connect_args={"server_settings": {"search_path": f'"{schema}",public'}},
        )
        factory = async_sessionmaker(engine, expire_on_commit=False)
        now = datetime.now(timezone.utc)
        try:
            async with admin.begin() as connection:
                await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
            async with engine.begin() as connection:
                await connection.run_sync(lambda sync: Base.metadata.create_all(sync, checkfirst=False))
            async with factory() as seed, seed.begin():
                user = User(email="isolated@example.com", password_hash="not-an-auth-fixture")
                seed.add(user)
                await seed.flush()
                artifact = Artifact(owner_id=user.id, original_name="rule.md", storage_key="rule", size_bytes=1, sha256="a" * 64)
                document = KnowledgeDocument(owner_id=user.id, title="合成规则")
                seed.add_all([artifact, document])
                await seed.flush()
                version = KnowledgeVersion(
                    document_id=document.id, artifact_id=artifact.id, version_no=1,
                    source_description="合成规则", business_scope="sales", trust_level="reference",
                    valid_from=now - timedelta(days=1),
                )
                seed.add(version)
                await seed.flush()
                generation = KnowledgeIndexGeneration(
                    version_id=version.id, provider="bailian", embedding_model=settings.bailian_embedding_model,
                    dimensions=1024, config_snapshot={"model": settings.bailian_embedding_model,
                        "dimensions": 1024, "input_format": "chunk-content-v1"}, input_hash="b" * 64,
                    expected_chunk_count=1, status="ready", is_active=True,
                )
                seed.add(generation)
                await seed.flush()
                owner_id, document_id, version_id, generation_id = user.id, document.id, version.id, generation.id
            if change == "comparison":
                vector = [1.0] + [0.0] * 1023
                async with factory() as seed, seed.begin():
                    second = KnowledgeVersion(document_id=document_id, artifact_id=artifact.id, version_no=2,
                        source_description="对照规则", business_scope="sales", trust_level="reference", valid_from=now)
                    seed.add(second)
                    await seed.flush()
                    second_generation = KnowledgeIndexGeneration(version_id=second.id, provider="bailian",
                        embedding_model=settings.bailian_embedding_model, dimensions=1024,
                        config_snapshot=generation.config_snapshot, input_hash="c" * 64,
                        expected_chunk_count=1, status="ready", is_active=True)
                    seed.add(second_generation)
                    await seed.flush()
                    first_chunk = KnowledgeChunk(version_id=version_id, chunk_index=0, content="现金销售", headings={}, content_hash="d" * 64)
                    second_chunk = KnowledgeChunk(version_id=second.id, chunk_index=0, content="退款规则", headings={}, content_hash="e" * 64)
                    seed.add_all([first_chunk, second_chunk])
                    await seed.flush()
                    seed.add_all([
                        KnowledgeEmbedding(generation_id=generation_id, chunk_id=first_chunk.id, embedding=vector),
                        KnowledgeEmbedding(generation_id=second_generation.id, chunk_id=second_chunk.id,
                            embedding=[.8, .6] + [0.0] * 1022),
                    ])
                    second_id = second.id
                async with factory() as reader:
                    result = await retrieval.compare_versions_retrievals(reader, owner_id,
                        [version_id, second_id], "退款规则", vector, settings, limit=2, candidate_limit=4)
                    assert result["corpus_count"] == 2
                    assert len(result["generation_ids"]) == 2
                    assert result["rankings"]["vector"][0]["id"] == str(first_chunk.id)
                    assert result["rankings"]["hybrid"][0]["id"] == str(second_chunk.id)
                    assert await retrieval.compare_versions_retrievals(reader, uuid4(),
                        [version_id, second_id], "退款", vector, settings) is None
                async with factory() as writer, writer.begin():
                    current = await writer.get(KnowledgeIndexGeneration, generation_id)
                    current.is_active = False
                async with factory() as reader:
                    with pytest.raises(KnowledgeIndexRejected, match="激活索引"):
                        await retrieval.compare_versions_retrievals(reader, owner_id,
                            [version_id, second_id], "退款", vector, settings)
                return
            query = EvidenceQuery(question="净额口径", business_scope="sales", as_of=now)
            retained = []

            async def evidence(session, *args):
                # 保留ORM强引用，明确重现expire_on_commit=False下的identity map。
                async with session.begin():
                    cached_version = await find_owned_version(session, owner_id, version_id)
                    cached_generation = await find_index_generation(session, version_id, generation_id)
                    cached_document = await session.get(KnowledgeDocument, document_id)
                    retained.extend([cached_version, cached_generation, cached_document])
                return [KnowledgeEvidence(
                    id=uuid4(), chunk_index=0, content="净额为销售额减退款", headings={},
                    generation_id=generation_id, distance=0.1, document_id=document_id,
                    version_id=version_id, source_description="合成规则", business_scope="sales",
                    dataset_id=None, trust_level="reference", valid_from=cached_version.valid_from,
                    valid_until=None,
                )]

            async def generate(*args):
                async with factory() as concurrent, concurrent.begin():
                    if change == "archived":
                        current = await concurrent.get(KnowledgeDocument, document_id)
                        current.archived_at = now
                    elif change == "index_switched":
                        current = await concurrent.get(KnowledgeIndexGeneration, generation_id)
                        current.is_active = False
                    else:
                        current = await concurrent.get(KnowledgeVersion, version_id)
                        current.valid_until = now
                # 另一事务提交未刷新读取事务的缓存对象。
                assert retained[0].valid_until is None
                assert retained[1].is_active
                assert retained[2].archived_at is None
                return "净额为销售额减退款[1]"

            monkeypatch.setattr(retrieval, "retrieve_version_evidence", evidence)
            monkeypatch.setattr(retrieval, "generate_answer_text", generate)
            async with factory() as reader:
                if change == "index_switched":
                    with pytest.raises(KnowledgeIndexRejected, match="索引已经切换"):
                        await retrieval.answer_question(reader, owner_id, version_id, query, settings)
                else:
                    result = await retrieval.answer_question(reader, owner_id, version_id, query, settings)
                    if change == "archived":
                        assert result is None
                    else:
                        assert result.insufficient and not result.citations
        finally:
            await engine.dispose()
            async with admin.begin() as connection:
                await connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
            await admin.dispose()

    asyncio.run(scenario())
