"""Optional provider-only TLS compatibility; certificate and hostname checks stay enabled."""

import asyncio
import logging
import ssl
from contextvars import ContextVar
from functools import wraps

from openai import DefaultAsyncHttpxClient

clients = ContextVar("provider_http_clients", default=None)
logger = logging.getLogger(__name__)


def manage_provider_clients(function):
    @wraps(function)
    async def managed(*args, **kwargs):
        owned = []
        token = clients.set(owned)
        try:
            return await function(*args, **kwargs)
        finally:
            clients.reset(token)
            results = await asyncio.gather(
                *(client.aclose() for client in owned), return_exceptions=True
            )
            if any(isinstance(result, BaseException) for result in results):
                logger.warning("供应商HTTP客户端清理失败")

    return managed


def provider_client_options(settings):
    if settings.model_tls_group == "default":
        return {}
    context = ssl.create_default_context()
    context.set_ecdh_curve("X25519")
    client = DefaultAsyncHttpxClient(verify=context)
    owned = clients.get()
    if owned is not None:
        owned.append(client)
    return {"http_async_client": client}
