"""显式真实向量检索对照：独立数据库、固定合成资料、一次向量复用三种排序。"""

import argparse
import asyncio
import hashlib
import json
import math
import selectors
import sys
import time
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlparse
from uuid import UUID

import httpx
import httpx2
from pydantic import SecretStr
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import Settings
from app.core.database import create_db_engine
from app.main import create_app
from app.modules.knowledge.repository import list_chunks
from app.modules.knowledge.services.indexing import build_index
from app.modules.knowledge.services.retrieval import compare_versions_retrievals
from app.modules.rag.embeddings import embed_texts
from scripts.acceptance import ProviderGuard, write_json


def relevance_metrics(ranked, relevant):
    """二元文档相关性；不将重复片段计成多个相关文档。"""
    if not relevant:
        raise ValueError("相关性排名题必须具有非空标注")
    ranked = list(dict.fromkeys(ranked))[:5]
    positions = [index for index, key in enumerate(ranked, 1) if key in relevant]
    dcg = sum(1 / math.log2(index + 1) for index in positions)
    ideal = sum(1 / math.log2(index + 1) for index in range(1, min(len(relevant), 5) + 1))
    return {
        "hit_at_1": float(bool(ranked) and ranked[0] in relevant),
        "recall_at_5": len(set(ranked) & relevant) / len(relevant),
        "mrr_at_5": 1 / positions[0] if positions else 0.0,
        "ndcg_at_5": dcg / ideal if ideal else 0.0,
    }


async def main(args):
    if "acceptance" not in args.database or not args.database.replace("_", "").isalnum():
        raise ValueError("仅允许独立acceptance数据库")
    fixture_bytes = args.fixture.read_bytes()
    fixture = json.loads(fixture_bytes)
    fingerprint = hashlib.sha256(fixture_bytes).hexdigest()
    args.state.mkdir(parents=True, exist_ok=True)
    state_path = args.state / "results.json"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    base = Settings(worker_enabled=False)
    settings = base.model_copy(update={"storage_dir": args.state / "storage"})
    settings.database_url = SecretStr(make_url(base.database_url.get_secret_value()).set(
        database=args.database).render_as_string(hide_password=False))
    frozen = {"fixture_sha256": fingerprint, "embedding_model": settings.bailian_embedding_model,
              "dimensions": settings.bailian_embedding_dimensions,
              "source_hashes": {
                  path: hashlib.sha256(Path(path).read_bytes()).hexdigest()
                  for path in ["app/modules/rag/ranking.py", "app/modules/knowledge/services/retrieval.py"]
              }}
    if state and any(state.get(key) != value for key, value in frozen.items()):
        raise ValueError("语料或模型已改变，需使用新的实验目录，不能覆盖原实验")
    state.update(frozen)
    state.setdefault("documents", {})
    state.setdefault("queries", {})
    state["annotation"] = fixture["annotation_notes"]
    state["protocol"] = {
        "candidate_limit": 20, "final_chunk_k": 5, "rrf_constant": 60,
        "hybrid_weights": {"cosine": 0.5, "bm25": 0.5},
        "embedding_reuse": "同一query向量供三种排序复用，不向embedding发送相关性标注",
        "scope": "隔离合成语料上的检索排序比较；不生成答案，不替代适用性或答案质量评测",
        "timing": "retrieval_ms包含三种排序共用数据库查询，不用于宣称某策略速度更快",
    }
    write_json(state_path, state)
    engine = create_db_engine(settings.database_url.get_secret_value())
    factory = async_sessionmaker(engine, expire_on_commit=False)
    app = create_app(settings)
    app.state.session_factory = factory
    try:
        guard = ProviderGuard(args.guard, urlparse(settings.bailian_base_url).hostname)
    except BaseException:
        await engine.dispose()
        raise

    async def request(client, method, path, **kwargs):
        response = await client.request(method, "/api/v1" + path, **kwargs)
        if response.status_code >= 400:
            raise RuntimeError(f"合成验收接口失败：{method} {path} {response.status_code}")
        return response.json()

    try:
        with patch.object(httpx2.AsyncClient, "send", guard.wrap(httpx2.AsyncClient.send)):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                    base_url="http://127.0.0.1:8000", headers={"Origin": "http://127.0.0.1:5173"}) as client:
                identity = {"email": "retrieval-acceptance@example.com", "password": "Synthetic-2026!"}
                if "owner_id" not in state:
                    user = await request(client, "POST", "/auth/register", json=identity)
                    state["owner_id"] = user["id"]
                    write_json(state_path, state)
                await request(client, "POST", "/auth/login", json=identity)
                for document in fixture["documents"]:
                    key = document["key"]
                    if key not in state["documents"]:
                        created = await request(client, "POST", "/knowledge/documents", data={
                            "title": document["title"], "source_description": "合成检索对照规则，非客户资料",
                            "business_scope": "检索策略合成实验", "valid_from": document["valid_from"] + "T00:00:00Z",
                        }, files={"file": (key + ".md", document["text"].encode(), "text/markdown")})
                        state["documents"][key] = {"version_id": created["version_id"]}
                        write_json(state_path, state)
                    saved = state["documents"][key]
                    if not saved.get("indexed"):
                        await request(client, "POST", f"/knowledge/versions/{saved['version_id']}/review",
                            json={"action": "confirm_reference", "confirmed": True, "note": "合成检索实验，非真实性认证"})
                        async with factory() as session:
                            await build_index(session, UUID(state["owner_id"]), UUID(saved["version_id"]), settings)
                        saved["indexed"] = True
                        write_json(state_path, state)
                    async with factory() as session:
                        chunks, total = await list_chunks(session, UUID(saved["version_id"]), 1, 1000)
                    if total > 1000:
                        raise ValueError("评测语料超出已冻结的片段预算")
                    saved["chunk_ids"] = [str(chunk.id) for chunk in chunks]
                write_json(state_path, state)
                vectors_path = args.state / "query-vectors.json"
                if vectors_path.exists():
                    vectors = json.loads(vectors_path.read_text(encoding="utf-8"))
                else:
                    vectors = {}
                missing = [item for item in fixture["queries"] if item["key"] not in vectors]
                for offset in range(0, len(missing), 10):
                    batch = missing[offset:offset + 10]
                    started = time.monotonic()
                    values = await embed_texts(settings, [item["query"] for item in batch])
                    vectors.update(zip([item["key"] for item in batch], values, strict=True))
                    write_json(vectors_path, vectors)
                    state["shared_query_embedding_seconds"] = state.get("shared_query_embedding_seconds", 0) + time.monotonic() - started
                    write_json(state_path, state)
                mapping = {identifier: key for key, doc in state["documents"].items() for identifier in doc["chunk_ids"]}
                version_ids = [UUID(doc["version_id"]) for doc in state["documents"].values()]
                for query in fixture["queries"]:
                    if query["key"] in state["queries"]:
                        continue
                    started = time.monotonic()
                    async with factory() as session:
                        result = await compare_versions_retrievals(session, UUID(state["owner_id"]), version_ids,
                            query["query"], vectors[query["key"]], settings, limit=5, candidate_limit=20)
                    if result is None:
                        raise RuntimeError("合成资料归属校验失败")
                    scored = {}
                    for strategy, ranking in result["rankings"].items():
                        ranked_docs = list(dict.fromkeys(mapping[item["id"]] for item in ranking))
                        scored[strategy] = {"ranked_document_keys": ranked_docs,
                            "metrics": relevance_metrics(ranked_docs, set(query["relevant_doc_keys"])),
                            "chunk_ranking": ranking}
                    state["queries"][query["key"]] = {"query": query["query"],
                        "relevant_doc_keys": query["relevant_doc_keys"], "gold_reason": query["gold_reason"],
                        "strategies": scored, "candidate_counts": result["candidate_counts"],
                        "retrieval_ms": (time.monotonic() - started) * 1000}
                    write_json(state_path, state)
                    print(json.dumps({"query": query["key"], "scored": len(state["queries"]),
                                      "calls": guard.state["calls"]}), flush=True)
                state["summary"] = {
                    strategy: {metric: sum(item["strategies"][strategy]["metrics"][metric]
                        for item in state["queries"].values()) / len(state["queries"])
                        for metric in ["hit_at_1", "recall_at_5", "mrr_at_5", "ndcg_at_5"]}
                    for strategy in ["vector", "hybrid", "rrf"]
                }
                state["completed"] = len(state["queries"]) == len(fixture["queries"])
    finally:
        try:
            state["calls"] = guard.state["calls"]
            write_json(state_path, state)
            await engine.dispose()
            print(json.dumps({"completed": state.get("completed", False), "calls": state["calls"],
                              "summary": state.get("summary")}), flush=True)
        finally:
            guard.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", default="datapilot_acceptance_20261210")
    parser.add_argument("--fixture", type=Path, default=Path("tests/fixtures/retrieval/relevance.json"))
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--guard", type=Path, required=True)
    args = parser.parse_args()
    if sys.platform == "win32":
        with asyncio.Runner(loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector())) as runner:
            runner.run(main(args))
    else:
        asyncio.run(main(args))
