"""只记录关联号、路由模板和耗时，不记录请求体、查询参数与凭据。"""

import logging
import time
from uuid import uuid4

logger = logging.getLogger("datapilot.requests")


class RequestLog:
    def __init__(self, app):
        self.app = app
        if not logger.handlers:
            logger.addHandler(logging.StreamHandler())
        logger.setLevel(logging.INFO)
        logger.propagate = False

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        identifier = uuid4().hex
        scope.setdefault("state", {})["request_id"] = identifier
        started, status = time.monotonic(), 500

        async def respond(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message.setdefault("headers", []).append(
                    (b"x-request-id", identifier.encode())
                )
            await send(message)

        try:
            await self.app(scope, receive, respond)
        finally:
            route = getattr(scope.get("route"), "path", "unmatched")
            logger.info(
                "request_id=%s method=%s route=%s status=%d duration_ms=%.1f",
                identifier,
                scope.get("method"),
                route,
                status,
                (time.monotonic() - started) * 1000,
            )
