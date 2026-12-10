from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity.errors import EmailAlreadyExists
from app.modules.identity.models import LoginAudit, LoginSession, User


async def insert_user(session: AsyncSession, user: User) -> None:
    session.add(user)

    try:
        await session.flush()  # 执行 INSERT，不提交事务
    except IntegrityError as error:
        # 适配当前 PostgreSQL + asyncpg 的异常
        original = error.orig
        driver_error = original.__cause__

        sqlstate = getattr(original, "sqlstate", None)
        constraint = getattr(driver_error, "constraint_name", None)

        if sqlstate == "23505" and constraint == "users_email_key":
            raise EmailAlreadyExists from error

        raise


async def find_user_by_email(
    session: AsyncSession,
    email: str,
) -> User | None:
    return await session.scalar(select(User).where(User.email == email))


async def insert_login_session(
    session: AsyncSession,
    login_session: LoginSession,
) -> None:
    session.add(login_session)
    await session.flush()


async def find_user_by_session(
    session: AsyncSession,
    token_hash: str,
) -> User | None:
    statement = (
        select(User)
        .join(LoginSession, LoginSession.user_id == User.id)
        .where(
            LoginSession.token_hash == token_hash,
            LoginSession.revoked_at.is_(None),
            LoginSession.expires_at > func.now(),
        )
    )
    return await session.scalar(statement)


async def revoke_login_session(
    session: AsyncSession,
    token_hash: str,
) -> None:
    await session.execute(
        update(LoginSession)
        .where(
            LoginSession.token_hash == token_hash,
            LoginSession.revoked_at.is_(None),
        )
        .values(revoked_at=func.now())
    )


async def consume_login_bucket(
    session: AsyncSession,
    key: str,
    limit: int,
) -> int:
    statement = text("""
        INSERT INTO login_rate_buckets AS bucket
            (key, attempts, resets_at)
        VALUES (:key, 1, now() + interval '60 seconds')

        ON CONFLICT (key) DO UPDATE SET
            attempts = CASE
                WHEN bucket.resets_at <= now() THEN 1
                ELSE least(bucket.attempts + 1, :limit + 1)
            END,
            resets_at = CASE
                WHEN bucket.resets_at <= now()
                    THEN now() + interval '60 seconds'
                ELSE bucket.resets_at
            END

        RETURNING CASE
            WHEN attempts > :limit THEN
                greatest(
                    1,
                    ceil(extract(epoch FROM (resets_at - now())))
                )::integer
            ELSE 0
        END
    """)

    # 返回 0：允许；返回正整数：还需等待的秒数
    result = await session.scalar(
        statement,
        {"key": key, "limit": limit},
    )
    return int(result)


async def insert_login_audit(
    session: AsyncSession,
    audit: LoginAudit,
) -> None:
    session.add(audit)
    await session.flush()  # 写入数据库，提交由 service 控制
