import math

import pytest

from scripts.retrieval_acceptance import relevance_metrics


def test_relevance_scores_keep_rank_and_do_not_count_duplicate_chunks():
    score = relevance_metrics(["wrong", "right", "right"], {"right"})
    assert score["hit_at_1"] == 0
    assert score["recall_at_5"] == 1
    assert score["mrr_at_5"] == 0.5
    assert score["ndcg_at_5"] == pytest.approx(1 / math.log2(3))


def test_short_results_do_not_reduce_ideal_relevance_denominator():
    score = relevance_metrics(["a"], {"a", "b"})
    assert score["recall_at_5"] == 0.5
    assert score["ndcg_at_5"] == pytest.approx(1 / (1 + 1 / math.log2(3)))
    with pytest.raises(ValueError, match="非空"):
        relevance_metrics([], set())
