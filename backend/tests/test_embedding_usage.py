import asyncio
from types import SimpleNamespace

from app.core.config import Settings
from app.modules.rag.embeddings import embed_texts, track_embedding_usage


def test_embedding_reservation_precedes_request_and_settles_raw_usage(monkeypatch):
    calls = []

    async def create(**kwargs):
        assert calls == [("reserve", len("问题".encode()) + 32)]
        calls.append(("provider",))
        return {"data": [{"embedding": [1.0] * 1024}], "usage": {"prompt_tokens": 2}}

    class Client:
        async_client = SimpleNamespace(create=create)

        async def aembed_documents(self, texts):
            result = await self.async_client.create(input=texts)
            return [item["embedding"] for item in result["data"]]

    async def reserve(tokens):
        calls.append(("reserve", tokens))
        return "reservation"

    async def settle(identifier, usage):
        calls.append(("settle", identifier, usage))

    monkeypatch.setattr(
        "app.modules.rag.embeddings.create_embeddings", lambda _: Client()
    )

    async def scenario():
        with track_embedding_usage(reserve, settle):
            assert len(await embed_texts(Settings(), ["问题"])) == 1

    asyncio.run(scenario())
    assert calls[-1] == (
        "settle",
        "reservation",
        {"input_tokens": 2, "output_tokens": 0},
    )
