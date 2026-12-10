import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

from app.modules.knowledge.services import analysis


def test_analysis_retrieval_keeps_original_scope_and_latest_followup(monkeypatch):
    captured = []

    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        @asynccontextmanager
        async def begin(self):
            yield self

    async def check(*args, **kwargs):
        return None

    async def version(*args, **kwargs):
        return SimpleNamespace(
            source_description="销售口径", business_scope="sales",
            trust_level="authoritative", valid_from=datetime.now(timezone.utc),
            valid_until=None,
        )

    async def search(session, owner_id, version_id, question, limit, settings):
        captured.append(question)
        return [SimpleNamespace(model_dump=lambda **kwargs: {"id": "rule", "content": "口径"})]

    monkeypatch.setattr(analysis, "check_analysis_sources", check)
    monkeypatch.setattr(analysis, "find_owned_version", version)
    monkeypatch.setattr(analysis, "search_version_vectors", search)
    question = "上海门店人民币净额分析。" + "业务背景。" * 300
    question += "\n用户追问：旧轮问题。" * 3
    question += "\n用户追问：改用退款发生期，采用退款口径。"
    asyncio.run(analysis.analysis_evidence(Session, None, uuid4(), uuid4(), [str(uuid4())], question))
    assert len(captured) == 1
    assert len(captured[0]) <= 1000
    assert "上海门店人民币净额分析" in captured[0]
    assert "改用退款发生期，采用退款口径" in captured[0]
    assert "旧轮问题" not in captured[0]


def test_short_retrieval_question_is_preserved():
    question = "人民币销售额\n用户追问：按区域分组"
    assert analysis.retrieval_question(question) == question
