from datetime import UTC, datetime, timedelta
from hashlib import sha256

from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.modules.identity.errors import InvalidCredentials, SessionNotAuthenticated
from app.modules.identity.models import LoginAudit, LoginSession, User
from app.modules.identity.repository import (
    consume_login_bucket,
    find_user_by_email,
    find_user_by_session,
    insert_login_audit,
    insert_login_session,
    insert_user,
    revoke_login_session,
)
from app.modules.identity.schemas import LoginInput, RegisterInput, UserOutput
from app.modules.identity.security import (
    DUMMY_PASSWORD_HASH,
    hash_session_token,
    is_session_token,
    new_session_token,
    password_hasher,
)


async def register_user(
    session: AsyncSession,
    data: RegisterInput,
) -> UserOutput:
    # 在线程中计算密码哈希
    password_hash = await run_in_threadpool(
        password_hasher.hash,
        data.password.get_secret_value(),
    )

    user = User(
        email=str(data.email).lower(),
        password_hash=password_hash,
    )

    # 成功提交；任一步异常则回滚
    async with session.begin():
        await insert_user(session, user)
        result = UserOutput.model_validate(user)

    return result


async def login_user(
    session: AsyncSession,
    data: LoginInput,
    ttl_seconds: int,
) -> tuple[UserOutput, SecretStr]:
    email = str(data.email).lower()
    account_key = sha256(email.encode()).hexdigest()

    # 只有成功登录才会给 outcome 赋值
    outcome: tuple[UserOutput, SecretStr] | None = None

    async with session.begin():
        user = await find_user_by_email(session, email)
        stored_hash = user.password_hash if user else DUMMY_PASSWORD_HASH

        valid = await run_in_threadpool(
            password_hasher.verify,
            data.password.get_secret_value(),
            stored_hash,
        )

        if user is None or not valid:
            # 此处先记录失败，不立即抛异常
            await insert_login_audit(
                session,
                LoginAudit(
                    event="login_failed",
                    account_key=account_key,
                ),
            )
        else:
            token = new_session_token()

            await insert_login_session(
                session,
                LoginSession(
                    user_id=user.id,
                    token_hash=hash_session_token(token),
                    expires_at=(datetime.now(UTC) + timedelta(seconds=ttl_seconds)),
                ),
            )

            # 成功事件与登录会话一起提交
            await insert_login_audit(
                session,
                LoginAudit(
                    event="login_succeeded",
                    account_key=account_key,
                    user_id=user.id,
                ),
            )

            outcome = (
                UserOutput.model_validate(user),
                SecretStr(token),
            )

    # 离开事务后，失败事件已经提交，再让路由返回 401
    if outcome is None:
        raise InvalidCredentials

    return outcome


async def read_current_user(
    session: AsyncSession,
    token: str | None,
) -> UserOutput:
    if token is None or not is_session_token(token):
        raise SessionNotAuthenticated

    async with session.begin():
        user = await find_user_by_session(
            session,
            hash_session_token(token),
        )

        if user is None:
            raise SessionNotAuthenticated

        result = UserOutput.model_validate(user)

    return result


async def logout_user(
    session: AsyncSession,
    token: str | None,
) -> None:
    if token is None or not is_session_token(token):
        return

    async with session.begin():
        await revoke_login_session(
            session,
            hash_session_token(token),
        )


async def check_login_rate(
    session: AsyncSession,
    source_ip: str,
    email: str,
) -> int:
    return await _check_auth_rate(
        session,
        (("ip", source_ip, 10), ("email", email.lower(), 5)),
    )


async def check_registration_rate(
    session: AsyncSession,
    source_ip: str,
    email: str,
) -> int:
    # 注册也要在昂贵的密码哈希之前限流；与登录配额独立。
    return await _check_auth_rate(
        session,
        (("register_ip", source_ip, 5), ("register_email", email.lower(), 3)),
    )


async def _check_auth_rate(session: AsyncSession, buckets) -> int:
    retry_after = 0

    async with session.begin():
        for scope, value, limit in buckets:
            digest = sha256(value.encode()).hexdigest()

            retry_after = await consume_login_bucket(
                session,
                key=f"{scope}:{digest}",
                limit=limit,
            )

            # 任一配额耗尽，就不继续检查下一项
            if retry_after:
                break

    # 离开 begin 后已提交，后面的登录失败不会撤销计数
    return retry_after
