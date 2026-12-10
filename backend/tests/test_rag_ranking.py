import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.modules.rag.ranking import bm25_scores, compare_rankings


def test_rrf_only_credits_retrieved_windows():
    rows = [
        {"id": "a", "content": "无关内容", "distance": 0.1},
        {"id": "b", "content": "SKU_42", "distance": 0.9},
    ]
    result = compare_rankings("SKU_42", rows, limit=2, candidate_limit=2)
    assert result["rankings"]["rrf"][0]["score"] == pytest.approx(1 / 61)
    assert result["rankings"]["rrf"][1]["score"] == pytest.approx(1 / 61)
    assert (
        result["candidate_counts"]["hybrid"] == result["candidate_counts"]["rrf"] == 2
    )


def test_empty_lexical_signal_and_stable_ties():
    rows = [{"id": i, "content": "abc", "distance": 0.5} for i in ["b", "a"]]
    assert bm25_scores("XYZ", ["abc"]) == [0]
    first = compare_rankings("XYZ", rows, limit=1, candidate_limit=2)
    assert first == compare_rankings("XYZ", rows[::-1], limit=1, candidate_limit=2)
    assert first["rankings"]["rrf"][0]["id"] == "a"


def test_invalid_distance_rejected():
    with pytest.raises(ValueError):
        compare_rankings("x", [{"id": "a", "content": "x", "distance": float("nan")}])


def test_comparison_denies_unknown_owner_before_paid_embedding(monkeypatch):
    from app.core.config import Settings
    from app.core.exception_handlers import ApiError
    from app.modules.knowledge.api import retrieval
    from app.modules.knowledge.schemas import VectorSearchInput

    class Session:
        @asynccontextmanager
        async def begin(self):
            yield self

    embed = AsyncMock()
    monkeypatch.setattr(retrieval, "embed_texts", embed)
    monkeypatch.setattr(retrieval, "find_owned_version", AsyncMock(return_value=None))
    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(settings=Settings()))
    )
    with pytest.raises(ApiError):
        asyncio.run(
            retrieval.retrieval_comparison(
                uuid4(),
                VectorSearchInput(question="收入", limit=3),
                request,
                SimpleNamespace(headers={}),
                SimpleNamespace(id=uuid4()),
                Session(),
                8,
            )
        )
    embed.assert_not_awaited()
