import asyncio
import math
from contextlib import contextmanager
from contextvars import ContextVar
from types import SimpleNamespace

from langchain_openai import OpenAIEmbeddings

from app.core.config import Settings
from app.core.provider_http import manage_provider_clients, provider_client_options
from app.modules.rag.errors import KnowledgeIndexRejected

usage_callbacks = ContextVar("embedding_usage_callbacks", default=None)


@contextmanager
def track_embedding_usage(reserve, settle):
    token = usage_callbacks.set((reserve, settle))
    try:
        yield
    finally:
        usage_callbacks.reset(token)


def create_embeddings(settings: Settings) -> OpenAIEmbeddings:
    key = settings.dashscope_api_key

    if key is None or not key.get_secret_value().strip():
        raise ValueError("请先配置 DASHSCOPE_API_KEY")

    return OpenAIEmbeddings(
        api_key=key,
        base_url=settings.bailian_base_url,
        model=settings.bailian_embedding_model,
        dimensions=settings.bailian_embedding_dimensions,
        chunk_size=10,
        check_embedding_ctx_length=False,
        model_kwargs={"encoding_format": "float"},
        timeout=30.0,
        max_retries=0,
        **provider_client_options(settings),
    )


@manage_provider_clients
async def embed_texts(settings: Settings, texts: list[str]) -> list[list[float]]:
    if not texts or any(not text.strip() for text in texts):
        raise KnowledgeIndexRejected("向量化内容不能为空")

    if settings.bailian_embedding_dimensions != 1024:
        raise KnowledgeIndexRejected("当前向量表只支持1024维")

    client = create_embeddings(settings)
    callbacks = usage_callbacks.get()
    if callbacks:
        raw_client = client.async_client

        async def tracked_create(**kwargs):
            inputs = kwargs.get("input", [])
            upper_bound = sum(len(item.encode("utf-8")) + 32 for item in inputs)
            reservation = await callbacks[0](upper_bound)
            response = await raw_client.create(**kwargs)
            data = response if isinstance(response, dict) else response.model_dump()
            usage = data.get("usage") or {}
            await callbacks[1](
                reservation,
                {
                    "input_tokens": usage.get("prompt_tokens"),
                    "output_tokens": 0,
                },
            )
            return response

        client.async_client = SimpleNamespace(create=tracked_create)

    async with asyncio.timeout(120):
        vectors = await client.aembed_documents(texts)

    if len(vectors) != len(texts):
        raise KnowledgeIndexRejected("返回的向量数量不正确")

    for vector in vectors:
        if len(vector) != 1024:
            raise KnowledgeIndexRejected("返回的向量维度不正确")

        if any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            for value in vector
        ):
            raise KnowledgeIndexRejected("向量包含无效数值")

        if not any(value != 0 for value in vector):
            raise KnowledgeIndexRejected("返回了零向量")

    return vectors
