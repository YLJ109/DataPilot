import asyncio
import re

import httpx

from app.main import create_app


def test_request_id_is_generated_and_not_reflected_from_caller():
    async def scenario():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app()), base_url="http://local"
        ) as client:
            response = await client.get(
                "/health", headers={"X-Request-ID": "untrusted"}
            )
            assert response.status_code == 200
            assert re.fullmatch(r"[0-9a-f]{32}", response.headers["x-request-id"])

    asyncio.run(scenario())
