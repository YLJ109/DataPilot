"""在 multipart 解析和临时落盘之前限制上传请求体。"""

from app.core.exception_handlers import error_response


class UploadBodyLimit:
    def __init__(self, app, max_bytes: int):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if (
            scope["type"] != "http"
            or scope.get("method") != "POST"
            or not path.startswith("/api/v1/datasets/")
            or not path.endswith("/versions")
        ):
            return await self.app(scope, receive, send)
        headers = dict(scope.get("headers", []))
        length = headers.get(b"content-length")
        response = error_response(413, "file_too_large", "上传请求超过大小限制")
        if length and (
            not length.isdigit() or len(length) > 12 or int(length) > self.max_bytes
        ):
            return await response(scope, receive, send)
        size = 0
        exceeded = False
        replaced = False

        async def limited_receive():
            nonlocal size, exceeded
            message = await receive()
            if message["type"] == "http.request":
                size += len(message.get("body", b""))
                if size > self.max_bytes:
                    exceeded = True
                    raise ValueError("upload body limit")
            return message

        async def limited_send(message):
            nonlocal replaced
            if exceeded:
                if not replaced:
                    replaced = True
                    await response(scope, receive, send)
                return
            await send(message)

        try:
            await self.app(scope, limited_receive, limited_send)
        except Exception:
            if not exceeded:
                raise
            if not replaced:
                await response(scope, receive, send)
