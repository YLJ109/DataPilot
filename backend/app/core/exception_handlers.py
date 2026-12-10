"""公共 HTTP 错误契约，不承载账户等业务规则。"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse, Response

logger = logging.getLogger(__name__)


class ValidationIssue(BaseModel):
    field: str
    code: str


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: list[ValidationIssue] = Field(default_factory=list)


class ErrorResponse(BaseModel):
    error: ErrorDetail


class ApiError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        headers: dict[str, str] | None = None,
    ):
        super().__init__(code)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.headers = headers or {}


def error_response(status: int, code: str, message: str, **kwargs) -> JSONResponse:
    body = ErrorResponse(error=ErrorDetail(code=code, message=message, **kwargs))
    return JSONResponse(status_code=status, content=body.model_dump())


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def api_error_handler(
        request: Request,
        exc: ApiError,
    ) -> JSONResponse:
        response = error_response(
            exc.status_code,
            exc.code,
            exc.message,
        )

        # 把 Retry-After 等响应头发给客户端
        response.headers.update(exc.headers)
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # 不返回 input、ctx 或原始错误文字，防止密码等输入被回显。
        issues = [
            ValidationIssue(
                field=".".join(str(part) for part in issue["loc"]),
                code=issue["type"],
            )
            for issue in exc.errors()
        ]
        return error_response(422, "validation_error", "请求参数不正确", details=issues)

    @app.exception_handler(HTTPException)
    async def http_error_handler(request: Request, exc: HTTPException) -> Response:
        if exc.status_code < 200 or exc.status_code in (204, 304):
            return Response(status_code=exc.status_code, headers=exc.headers)
        response = error_response(exc.status_code, "http_error", "请求无法处理")
        if exc.headers:
            response.headers.update(exc.headers)
        return response

    @app.exception_handler(Exception)
    async def unexpected_error_handler(
        request: Request, exc: Exception
    ) -> JSONResponse:
        # 不记录请求体、数据库参数或可能含敏感值的异常文本。
        logger.error("Unhandled request error: %s", type(exc).__name__)
        return error_response(500, "internal_error", "服务暂时不可用")
