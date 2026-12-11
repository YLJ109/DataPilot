import asyncio

from app.core import provider_http
from app.core.config import Settings


def test_provider_clients_are_isolated_and_closed_on_cancellation(monkeypatch):
    created = []

    class Client:
        def __init__(self, **kwargs):
            self.closed = False
            created.append(self)

        async def aclose(self):
            self.closed = True

    monkeypatch.setattr(provider_http, "DefaultAsyncHttpxClient", Client)

    async def scenario():
        ready, finish = asyncio.Event(), asyncio.Event()

        @provider_http.manage_provider_clients
        async def cancelled():
            provider_http.provider_client_options(Settings(model_tls_group="x25519"))
            ready.set()
            await asyncio.Event().wait()

        @provider_http.manage_provider_clients
        async def successful():
            await ready.wait()
            provider_http.provider_client_options(Settings(model_tls_group="x25519"))
            await finish.wait()

        first, second = asyncio.create_task(cancelled()), asyncio.create_task(successful())
        await ready.wait()
        await asyncio.sleep(0)
        first.cancel()
        outcome = await asyncio.gather(first, return_exceptions=True)
        assert isinstance(outcome[0], asyncio.CancelledError)
        assert created[0].closed and not created[1].closed
        assert provider_http.clients.get() is None
        finish.set()
        await second
        assert all(client.closed for client in created)

    asyncio.run(scenario())
