"""Frozen synthetic retrieval comparison; real embeddings with cumulative provider guard.

Run from backend: python -m scripts.retrieval_benchmark --output <outside-dir> --guard <authorization.json>
The output caches vectors; repeated scoring does not call the provider again.
"""

import argparse
import asyncio
import hashlib
import json
import math
import selectors
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlparse

import httpx2

from app.core.config import Settings
from app.modules.rag.embeddings import embed_texts
from app.modules.rag.ranking import compare_rankings
from scripts.acceptance import ProviderGuard


def cosine_distance(a, b):
    return 1 - sum(x * y for x, y in zip(a, b, strict=True)) / (
        math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(x * x for x in b))
    )


async def run(args):
    fixture = Path(__file__).parents[1] / "tests/fixtures/evaluations/retrieval.json"
    source = fixture.read_bytes()
    data = json.loads(source)
    settings = Settings()
    identity = {
        "fixture_sha256": hashlib.sha256(source).hexdigest(),
        "model": settings.bailian_embedding_model,
        "dimensions": settings.bailian_embedding_dimensions,
    }
    args.output.mkdir(parents=True, exist_ok=True)
    cache = args.output / "vectors.json"
    if cache.exists():
        saved = json.loads(cache.read_text(encoding="utf-8"))
        if saved["identity"] != identity:
            raise ValueError(
                "Cached input/model mismatch; choose a new output directory"
            )
        vectors = saved["vectors"]
    else:
        guard = ProviderGuard(args.guard, urlparse(settings.bailian_base_url).hostname)
        texts = [d["content"] for d in data["documents"]] + [
            q["question"] for q in data["queries"]
        ]
        try:
            with patch.object(
                httpx2.AsyncClient, "send", guard.wrap(httpx2.AsyncClient.send)
            ):
                vectors = await embed_texts(settings, texts)
            cache.write_text(
                json.dumps({"identity": identity, "vectors": vectors}), encoding="utf-8"
            )
        finally:
            guard.close()
    count = len(data["documents"])
    results = []
    for question, vector in zip(data["queries"], vectors[count:], strict=True):
        documents = [
            {**doc, "distance": cosine_distance(value, vector)}
            for doc, value in zip(data["documents"], vectors[:count], strict=True)
        ]
        result = compare_rankings(
            question["question"], documents, limit=3, candidate_limit=8
        )
        metrics = {}
        for method, hits in result["rankings"].items():
            ranks = [
                i for i, hit in enumerate(hits, 1) if hit["id"] in question["relevant"]
            ]
            ideal = sum(
                1 / math.log2(i + 1)
                for i in range(1, min(3, len(question["relevant"])) + 1)
            )
            metrics[method] = {
                "recall@3": len(ranks) / len(question["relevant"]),
                "mrr@3": 1 / ranks[0] if ranks else 0,
                "ndcg@3": sum(1 / math.log2(i + 1) for i in ranks) / ideal,
            }
        results.append({**question, **result, "metrics": metrics})
    summary = {
        method: {
            metric: sum(r["metrics"][method][metric] for r in results) / len(results)
            for metric in ["recall@3", "mrr@3", "ndcg@3"]
        }
        for method in ["vector", "hybrid", "rrf"]
    }
    output = {
        "identity": identity,
        "ranking_sha256": hashlib.sha256(
            (Path(__file__).parents[1] / "app/modules/rag/ranking.py").read_bytes()
        ).hexdigest(),
        "queries": len(results),
        "documents": count,
        "config": {
            "k": 3,
            "candidate_budget": 8,
            "rrf_c": 60,
            "hybrid": "equal-weight max-normalized cosine/BM25",
            "timing": "not measured",
            "scope": "synthetic relevance-only; no generation or permissions",
        },
        "summary": summary,
        "results": results,
    }
    (args.output / "results.json").write_text(
        json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            {"queries": len(results), "documents": count, "summary": summary},
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--guard", type=Path, required=True)
    options = parser.parse_args()
    with asyncio.Runner(
        loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector())
    ) as runner:
        runner.run(run(options))
