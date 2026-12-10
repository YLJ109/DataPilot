"""小规模语料的中文BM25与两种融合；只处理已授权的文本和向量距离。

中文连续文本按单字和相邻双字计词项，英文/数字按完整词（含下划线）计词项。
BM25: sum(log(1+(N-df+.5)/(df+.5))*tf*(k1+1)/(tf+k1*(1-b+b*dl/avgdl)))。
使用k1=1.2、b=.75；查询词项去重，不给未出现的词虚构分数。
混合分=等权的max(0,min(1,1-distance))和BM25各自最大值归一化分；
RRF=sum(1/(60+rank))，只累加实际进入该召回路候选的排名。
总候选预算N：纯向量取前N；融合取向量前ceil(N/2)和BM25前floor(N/2)，
两路去重后不填充候选。两种融合共享同一候选池及最终k，返回实际候选数。
"""

import math
import re
from collections import Counter


def tokenize(text: str) -> list[str]:
    tokens = []
    for segment in re.findall(r"[\u3400-\u9fff]+|[A-Za-z0-9_]+", text.casefold()):
        if "\u3400" <= segment[0] <= "\u9fff":
            tokens.extend(segment)
            tokens.extend(
                segment[index : index + 2] for index in range(len(segment) - 1)
            )
        else:
            tokens.append(segment)
    return tokens


def bm25_scores(question: str, documents: list[str]) -> list[float]:
    counts = [Counter(tokenize(document)) for document in documents]
    terms = sorted(set(tokenize(question)))
    average = (
        sum(map(lambda item: sum(item.values()), counts)) / len(counts) if counts else 0
    )
    if not average or not terms:
        return [0.0] * len(documents)
    frequencies = {term: sum(term in item for item in counts) for term in terms}
    scores = []
    for item in counts:
        length = sum(item.values())
        score = 0.0
        for term in terms:
            frequency = item[term]
            if not frequency:
                continue
            inverse = math.log(
                1 + (len(counts) - frequencies[term] + 0.5) / (frequencies[term] + 0.5)
            )
            score += (
                inverse
                * frequency
                * 2.2
                / (frequency + 1.2 * (0.25 + 0.75 * length / average))
            )
        scores.append(score)
    return scores


def compare_rankings(
    question: str, documents: list[dict], *, limit: int = 5, candidate_limit: int = 20
) -> dict:
    """同一语料、同一查询向量距离比较三种排序；返回id/score/distance。"""
    if not 1 <= limit <= candidate_limit <= 1000:
        raise ValueError("必须满足1 <= k <=候选预算<=1000")
    unique = {}
    for document in documents:
        identifier = str(document["id"])
        distance = float(document["distance"])
        if not math.isfinite(distance):
            raise ValueError("向量距离必须是有限数值")
        candidate = {**document, "id": identifier, "distance": distance}
        if identifier not in unique or distance < unique[identifier]["distance"]:
            unique[identifier] = candidate
    rows = sorted(unique.values(), key=lambda item: item["id"])
    lexical = bm25_scores(question, [item["content"] for item in rows])
    lexical_scores = {
        item["id"]: value for item, value in zip(rows, lexical, strict=True)
    }
    vector_scores = {
        item["id"]: min(1.0, max(0.0, 1 - item["distance"])) for item in rows
    }
    vector_order = sorted(rows, key=lambda item: (item["distance"], item["id"]))
    keyword_order = sorted(
        (item for item in rows if lexical_scores[item["id"]] > 0),
        key=lambda item: (-lexical_scores[item["id"]], item["id"]),
    )
    vector_candidates = vector_order[: (candidate_limit + 1) // 2]
    keyword_candidates = keyword_order[: candidate_limit // 2]
    vector_ranks = {
        item["id"]: index for index, item in enumerate(vector_candidates, 1)
    }
    keyword_ranks = {
        item["id"]: index for index, item in enumerate(keyword_candidates, 1)
    }
    candidates = {}
    for item in [*vector_candidates, *keyword_candidates]:
        candidates.setdefault(item["id"], item)
    vector_max = max(vector_scores.values(), default=0) or 1
    keyword_max = max(lexical_scores.values(), default=0) or 1

    def hybrid(identifier):
        return (
            0.5 * vector_scores[identifier] / vector_max
            + 0.5 * lexical_scores[identifier] / keyword_max
        )

    def rrf(identifier):
        return (
            1 / (60 + vector_ranks[identifier]) if identifier in vector_ranks else 0
        ) + (1 / (60 + keyword_ranks[identifier]) if identifier in keyword_ranks else 0)

    def output(selected, scoring):
        return [
            {
                "id": item["id"],
                "distance": item["distance"],
                "score": scoring(item["id"]),
            }
            for item in selected[:limit]
        ]

    rankings = {
        "vector": output(
            vector_order[:candidate_limit], lambda identifier: vector_scores[identifier]
        ),
        "hybrid": output(
            sorted(
                candidates.values(), key=lambda item: (-hybrid(item["id"]), item["id"])
            ),
            hybrid,
        ),
        "rrf": output(
            sorted(
                candidates.values(), key=lambda item: (-rrf(item["id"]), item["id"])
            ),
            rrf,
        ),
    }
    return {
        "rankings": rankings,
        "candidate_counts": {
            "vector": min(candidate_limit, len(vector_order)),
            "hybrid": len(candidates),
            "rrf": len(candidates),
        },
    }
