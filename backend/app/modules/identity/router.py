from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.exception_handlers import ApiError, ErrorResponse
from app.modules.identity.dependencies import CurrentUserDep, require_trusted_origin
from app.modules.identity.errors import EmailAlreadyExists, InvalidCredentials
from app.modules.identity.schemas import LoginInput, RegisterInput, UserOutput
from app.modules.identity.service import (
    check_login_rate,
    check_registration_rate,
    login_user,
    logout_user,
    register_user,
)

router = APIRouter(
    prefix="/api/v1/auth",
    tags=["账户"],
)

SessionDep = Annotated[AsyncSession, Depends(get_session)]


@router.post(
    "/register",
    response_model=UserOutput,
    status_code=201,
    responses={
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
    },
)
async def register(
    data: RegisterInput, request: Request, session: SessionDep
) -> UserOutput:
    retry_after = await check_registration_rate(
        session,
        request.client.host if request.client else "unknown",
        str(data.email),
    )
    if retry_after:
        raise ApiError(
            429,
            "registration_rate_limited",
            f"注册尝试过于频繁，请在 {retry_after} 秒后重试",
            headers={"Retry-After": str(retry_after), "Cache-Control": "no-store"},
        )
    try:
        return await register_user(session, data)
    except EmailAlreadyExists:
        raise ApiError(409, "email_already_exists", "邮箱已注册") from None


@router.post(
    "/login",
    response_model=UserOutput,
    dependencies=[Depends(require_trusted_origin)],
    responses={
        401: {"model": ErrorResponse},
        403: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
    },
)
async def login(
    data: LoginInput,
    request: Request,
    response: Response,
    session: SessionDep,
) -> UserOutput:
    settings = request.app.state.settings
    source_ip = request.client.host if request.client else "unknown"

    retry_after = await check_login_rate(
        session,
        source_ip,
        str(data.email),
    )

    if retry_after:
        raise ApiError(
            429,
            "login_rate_limited",
            f"登录尝试过于频繁，请在 {retry_after} 秒后重试",
            headers={
                "Retry-After": str(retry_after),
                "Cache-Control": "no-store",
            },
        )

    try:
        user, token = await login_user(
            session,
            data,
            settings.session_ttl_seconds,
        )
    except InvalidCredentials:
        raise ApiError(
            401,
            "invalid_credentials",
            "邮箱或密码错误",
        ) from None

    response.set_cookie(
        key="datapilot_session",
        value=token.get_secret_value(),
        max_age=settings.session_ttl_seconds,
        httponly=True,
        secure=settings.environment == "production",
        samesite="lax",
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"

    return user


@router.get(
    "/me",
    response_model=UserOutput,
    responses={401: {"model": ErrorResponse}},
)
async def me(
    response: Response,
    user: CurrentUserDep,
) -> UserOutput:
    response.headers["Cache-Control"] = "no-store"
    return user


@router.post(
    "/logout",
    status_code=204,
    response_class=Response,
    dependencies=[Depends(require_trusted_origin)],
    responses={403: {"model": ErrorResponse}, 500: {"model": ErrorResponse}},
)
async def logout(
    request: Request,
    session: SessionDep,
) -> Response:

    await logout_user(
        session,
        request.cookies.get("datapilot_session"),
    )

    # 数据库撤销成功后，再清除浏览器 Cookie
    response = Response(status_code=204)
    response.delete_cookie(
        key="datapilot_session",
        path="/",
        httponly=True,
        secure=request.app.state.settings.environment == "production",
        samesite="lax",
    )
    response.headers["Cache-Control"] = "no-store"

    return response
