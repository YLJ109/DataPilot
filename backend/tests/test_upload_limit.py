import asyncio

from app.modules.artifacts.upload_limits import UploadBodyLimit


def test_chunked_body_limit_is_enforced_before_endpoint():
    async def scenario():
        reached = False
        messages = iter(
            [
                {"type": "http.request", "body": b"123", "more_body": True},
                {"type": "http.request", "body": b"456", "more_body": False},
            ]
        )
        sent = []

        async def receive():
            return next(messages)

        async def send(message):
            sent.append(message)

        async def parser(scope, receive, send):
            nonlocal reached
            try:
                while (await receive()).get("more_body"):
                    pass
                reached = True
                await send(
                    {"type": "http.response.start", "status": 201, "headers": []}
                )
            except ValueError:
                await send(
                    {"type": "http.response.start", "status": 400, "headers": []}
                )
                await send({"type": "http.response.body", "body": b"bad body"})

        await UploadBodyLimit(parser, 5)(
            {
                "type": "http",
                "method": "POST",
                "path": "/api/v1/datasets/x/versions",
                "headers": [],
            },
            receive,
            send,
        )
        assert not reached
        assert sent[0]["status"] == 413

    asyncio.run(scenario())
