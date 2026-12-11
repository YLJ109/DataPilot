import asyncio
import ssl

import pytest
from pydantic import ValidationError

from app.core import provider_http
from app.core.config import Settings


def test_provider_default_uses_sdk_default_and_cannot_disable_verification():
    assert provider_http.provider_client_options(Settings(model_tls_group="default")) == {}
    with pytest.raises(ValidationError):
        Settings(model_tls_group="insecure")


def test_compatibility_preserves_certificate_validation_and_closes_on_failure(
    monkeypatch,
):
    observed = []

    class Client:
        def __init__(self, **kwargs):
            self.context = kwargs["verify"]
            self.closed = False
            observed.append(self)

        async def aclose(self):
            self.closed = True

    monkeypatch.setattr(provider_http, "DefaultAsyncHttpxClient", Client)

    @provider_http.manage_provider_clients
    async def operation():
        options = provider_http.provider_client_options(
            Settings(model_tls_group="x25519")
        )
        context = options["http_async_client"].context
        assert context.verify_mode == ssl.CERT_REQUIRED
        assert context.check_hostname
        assert context.minimum_version >= ssl.TLSVersion.TLSv1_2
        raise RuntimeError("controlled failure")

    with pytest.raises(RuntimeError, match="controlled failure"):
        asyncio.run(operation())
    assert len(observed) == 1 and observed[0].closed
    assert provider_http.clients.get() is None
