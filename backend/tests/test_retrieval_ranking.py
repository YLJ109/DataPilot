import math

import pytest

from app.modules.rag.ranking import bm25_scores, compare_rankings, tokenize


def test_chinese_terms_work_without_spaces_and_preserve_identifiers():
    terms = tokenize("退款规则 SKU_A18 sku_a18")
    assert "退" in terms and "退款" in terms and "款规" in terms
    assert terms.count("sku_a18") == 2
    scores = bm25_scores("退款", ["现金销售", "退款规则", ""])
    assert scores[1] > scores[0] == scores[2] == 0


def test_rrf_uses_actual_retrieval_ranks_and_shared_bounded_pool():
    rows = [
        {"id": "a", "content": "现金销售", "distance": .1},
        {"id": "b", "content": "退款", "distance": .9},
        {"id": "c", "content": "退款" + "其他说明" * 20, "distance": .2},
        {"id": "d", "content": "无相关内容", "distance": .3},
        {"id": "e", "content": "空白", "distance": .4},
    ]
    result = compare_rankings("退款", rows, limit=3, candidate_limit=4)
    assert [item["id"] for item in result["rankings"]["vector"]] == ["a", "c", "d"]
    assert result["rankings"]["rrf"][0]["id"] == "c"
    scores = {item["id"]: item["score"] for item in result["rankings"]["rrf"]}
    assert scores["c"] == pytest.approx(2 / 62)
    assert scores["a"] == scores["b"] == pytest.approx(1 / 61)
    assert result["candidate_counts"] == {"vector": 4, "hybrid": 3, "rrf": 3}
    assert {item["id"] for item in result["rankings"]["hybrid"]} == {"a", "b", "c"}


def test_rankings_deduplicate_and_ties_do_not_depend_on_input_order():
    rows = [{"id": "b", "content": "退款", "distance": .2},
            {"id": "a", "content": "退款", "distance": .2},
            {"id": "a", "content": "退款", "distance": .8}]
    first = compare_rankings("退款", rows, limit=2, candidate_limit=4)
    second = compare_rankings("退款", list(reversed(rows)), limit=2, candidate_limit=4)
    assert first == second
    for hits in first["rankings"].values():
        assert [item["id"] for item in hits] == ["a", "b"]


@pytest.mark.parametrize("query", ["", "。！？", "没有命中"])
def test_empty_and_unmatched_text_never_invents_keyword_scores(query):
    assert bm25_scores(query, ["", " \n", "ASCII only"]) == [0, 0, 0]
    result = compare_rankings(query, [{"id": "a", "content": "", "distance": .1}], limit=1, candidate_limit=2)
    assert result["candidate_counts"] == {"vector": 1, "hybrid": 1, "rrf": 1}
    assert math.isfinite(result["rankings"]["rrf"][0]["score"])
    assert compare_rankings(query, [], limit=1, candidate_limit=2)["rankings"] == {"vector": [], "hybrid": [], "rrf": []}


def test_invalid_budget_and_nonfinite_distances_are_rejected():
    with pytest.raises(ValueError):
        compare_rankings("退款", [], limit=5, candidate_limit=4)
    with pytest.raises(ValueError):
        compare_rankings("退款", [{"id": "a", "content": "", "distance": float("nan")}])
