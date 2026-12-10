from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.exception_handlers import ApiError
from app.modules.identity.errors import SessionNotAuthenticated
from app.modules.identity.schemas import UserOutput
from app.modules.identity.service import read_current_user


async def get_current_user(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> UserOutput:
    try:
        # 校验 Cookie 对应的会话是否存在、过期或被撤销
        return await read_current_user(
            session,
            request.cookies.get("datapilot_session"),
        )
    except SessionNotAuthenticated:
        raise ApiError(
            401,
            "not_authenticated",
            "请重新登录",
        ) from None


CurrentUserDep = Annotated[
    UserOutput,
    Depends(get_current_user),
]


def require_trusted_origin(request: Request) -> None:
    settings = request.app.state.settings

    # Cookie 认证的写操作，只接受可信页面来源
    if request.headers.get("origin") not in settings.trusted_origins:
        raise ApiError(
            403,
            "untrusted_origin",
            "请求来源不被允许",
        )
