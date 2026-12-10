import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from app.core.config import Settings
from app.core.database import get_session
from app.main import create_app
from app.modules.identity.dependencies import get_current_user
from app.modules.knowledge.api import retrieval as api
from app.modules.knowledge.services import retrieval as service


@pytest.mark.parametrize("case", ["success", "foreign", "mismatch", "budget", "nul", "timeout", "archived_after_embedding"])
def test_retrieval_comparison_api_contract_and_paid_preconditions(monkeypatch, case):
    async def scenario():
        settings = Settings(worker_enabled=False)
        app = create_app(settings)
        owner_id, version_id, generation_id, chunk_id = uuid4(), uuid4(), uuid4(), uuid4()
        calls = {"embeddings": 0}
        generation = SimpleNamespace(
            id=generation_id, provider="bailian", status="ready", is_active=True,
            embedding_model=settings.bailian_embedding_model, dimensions=1024,
            config_snapshot={"model": settings.bailian_embedding_model,
                             "dimensions": 1024, "input_format": "chunk-content-v1"},
        )
        if case == "mismatch":
            generation.embedding_model = "different-model"

        class Session:
            @asynccontextmanager
            async def begin(self):
                yield self

        async def sessions():
            yield Session()

        async def identity():
            return SimpleNamespace(id=owner_id)

        async def owned(session, owner, version, **kwargs):
            assert owner == owner_id and version == version_id
            if case == "foreign" or (case == "archived_after_embedding" and calls["embeddings"]):
                return None
            return object()

        async def active(*args):
            return generation

        async def find_generation(*args):
            return generation

        async def chunks(session, owner, version, generation_key, vector):
            assert (owner, version, generation_key) == (owner_id, version_id, generation_id)
            assert vector == [1.0] + [0.0] * 1023
            return [(SimpleNamespace(id=chunk_id, content="退款口径"), .1)]

        async def embedding(config, texts):
            calls["embeddings"] += 1
            if case == "timeout":
                raise TimeoutError
            assert texts == ["退款口径"]
            return [[1.0] + [0.0] * 1023]

        app.dependency_overrides[get_session] = sessions
        app.dependency_overrides[get_current_user] = identity
        monkeypatch.setattr(api, "find_owned_version", owned)
        monkeypatch.setattr(api, "find_active_generation", active)
        monkeypatch.setattr(api, "embed_texts", embedding)
        monkeypatch.setattr(service, "find_owned_version", owned)
        monkeypatch.setattr(service, "find_active_generation", active)
        monkeypatch.setattr(service, "find_index_generation", find_generation)
        monkeypatch.setattr(service, "list_generation_chunks", chunks)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8000") as client:
            response = await client.post(
                f"/api/v1/knowledge/versions/{version_id}/retrieval-comparison",
                params={"candidate_limit": 1 if case == "budget" else 20},
                json={"question": "退款\x00口径" if case == "nul" else "退款口径", "limit": 5},
                headers={"Origin": "http://127.0.0.1:5173"},
            )
        expected = {"success": 200, "foreign": 404, "mismatch": 409, "budget": 422,
                    "nul": 422, "timeout": 504, "archived_after_embedding": 404}
        assert response.status_code == expected[case], response.text
        if case == "success":
            body = response.json()
            assert body["generation_ids"] == {str(version_id): str(generation_id)}
            assert body["corpus_count"] == 1
            assert set(body["rankings"]) == {"vector", "hybrid", "rrf"}
            assert all(hits[0]["id"] == str(chunk_id) for hits in body["rankings"].values())
            assert response.headers["Cache-Control"] == "no-store"
        assert calls["embeddings"] == (1 if case in {"success", "timeout", "archived_after_embedding"} else 0)

    asyncio.run(scenario())
