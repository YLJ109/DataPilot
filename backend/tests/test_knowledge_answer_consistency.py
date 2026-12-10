import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.core.config import Settings
from app.modules.knowledge.schemas import EvidenceQuery, KnowledgeEvidence
from app.modules.knowledge.services import retrieval
from app.modules.rag.errors import KnowledgeIndexRejected


@pytest.mark.parametrize(("change", "answer"), [
    ("archived", "净额为销售额减退款[1]"),
    ("inapplicable", "净额为销售额减退款[1]"),
    ("index_switched", "净额为销售额减退款[1]"),
    ("none", "净额为销售额减退款[1]"),
    ("none", "没有任何引用的结论"),
    ("none", "错误引用[0]"),
    ("none", "正确与越界引用混用[1][2]"),
    ("none", "负数引用[-1]"),
])
def test_answer_rechecks_sources_after_generation(monkeypatch, change, answer):
    now = datetime.now(timezone.utc)
    owner_id, version_id, generation_id = uuid4(), uuid4(), uuid4()
    query = EvidenceQuery(question="净额如何计算", business_scope="sales", as_of=now)
    version = SimpleNamespace(
        trust_level="authoritative", source_description="正式制度", business_scope="sales",
        dataset_id=None, valid_from=now - timedelta(days=1), valid_until=None,
    )
    generation = SimpleNamespace(status="ready", is_active=True)
    state = {"generated": False, "retrievals": 0}
    hit = KnowledgeEvidence(
        id=uuid4(), chunk_index=0, content="净额为销售额减退款", headings={},
        generation_id=generation_id, distance=0.1, document_id=uuid4(), version_id=version_id,
        source_description="正式制度", business_scope="sales", dataset_id=None,
        trust_level="authoritative", valid_from=version.valid_from, valid_until=None,
    )

    class Session:
        @asynccontextmanager
        async def begin(self):
            yield self

        async def refresh(self, item):
            return None

    async def evidence(*args):
        state["retrievals"] += 1
        return [hit]

    async def generate(*args):
        state["generated"] = True
        if change == "inapplicable":
            version.valid_until = now
        if change == "index_switched":
            generation.is_active = False
        return answer

    async def find(*args, **kwargs):
        assert state["generated"]
        return None if change == "archived" else version

    async def index(*args):
        return generation

    monkeypatch.setattr(retrieval, "retrieve_version_evidence", evidence)
    monkeypatch.setattr(retrieval, "generate_answer_text", generate)
    monkeypatch.setattr(retrieval, "find_owned_version", find)
    monkeypatch.setattr(retrieval, "find_index_generation", index)

    async def scenario():
        if change == "index_switched":
            with pytest.raises(KnowledgeIndexRejected, match="索引已经切换"):
                await retrieval.answer_question(Session(), owner_id, version_id, query, Settings())
            return
        result = await retrieval.answer_question(Session(), owner_id, version_id, query, Settings())
        if change == "archived":
            assert result is None
        elif change == "inapplicable":
            assert result.insufficient
            assert result.citations == []
            assert "净额为销售额减退款" not in result.answer
        elif answer == "净额为销售额减退款[1]":
            assert not result.insufficient
            assert result.citations == [hit]
        else:
            assert result.insufficient
            assert result.citations == []
            assert result.answer != answer
        assert state["retrievals"] == 1

    asyncio.run(scenario())
