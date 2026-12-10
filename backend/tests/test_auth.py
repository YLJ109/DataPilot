"""会话契约；可选 PostgreSQL 检查始终回滚测试事务。"""

import asyncio
import os
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import create_db_engine, get_session
from app.main import create_app
from app.modules.identity import dependencies, router, service
from app.modules.identity.errors import InvalidCredentials, SessionNotAuthenticated
from app.modules.identity.models import LoginAudit, LoginRateBucket, LoginSession, User
from app.modules.identity.schemas import UserOutput
from app.modules.identity.security import hash_session_token, password_hasher

ORIGIN = {"Origin": "http://127.0.0.1:5173"}


@pytest.mark.parametrize("token", [None, "invalid-token"])
def test_current_user_rejects_missing_or_malformed_cookie(client, token):
    if token is not None:
        client.cookies.set("datapilot_session", token)
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "not_authenticated"


def test_current_user_dependency_passes_cookie_and_returns_user(client, monkeypatch):
    user = UserOutput(
        id=uuid4(), email="test@example.com", created_at=datetime.now(UTC)
    )
    reader = AsyncMock(return_value=user)
    monkeypatch.setattr(dependencies, "read_current_user", reader)
    token = "b" * 43
    client.cookies.set("datapilot_session", token)
    response = client.get("/api/v1/auth/me")
    reader.assert_awaited_once_with(None, token)
    assert response.status_code == 200
    assert response.json() == user.model_dump(mode="json")
    assert response.headers["Cache-Control"] == "no-store"
    assert token not in response.text


def test_invalid_session_is_401(client, monkeypatch):
    monkeypatch.setattr(
        dependencies,
        "read_current_user",
        AsyncMock(side_effect=SessionNotAuthenticated),
    )
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 401


def test_current_user_database_failure_is_not_disguised_as_401(client, monkeypatch):
    monkeypatch.setattr(
        dependencies,
        "read_current_user",
        AsyncMock(side_effect=RuntimeError("private database failure")),
    )
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert "private database failure" not in response.text


@pytest.fixture
def client(monkeypatch):
    # HTTP 契约测试不连接数据库；真实计数由集成测试验证。
    monkeypatch.setattr(router, "check_login_rate", AsyncMock(return_value=0))
    app = create_app(
        Settings(_env_file=None, environment="test", database_url="unused")
    )

    async def no_database():
        yield None

    app.dependency_overrides[get_session] = no_database
    client = TestClient(app, raise_server_exceptions=False)
    yield client
    client.close()


@pytest.mark.parametrize("origin", [None, "null", "https://untrusted.example"])
@pytest.mark.parametrize("path", ["login", "logout"])
def test_reject_untrusted_origin(client, origin, path):
    response = client.post(
        f"/api/v1/auth/{path}",
        headers={} if origin is None else {"Origin": origin},
        json={"email": "test@example.com", "password": "TestOnly-123!"},
    )
    assert response.status_code == 403


def test_invalid_credentials_do_not_set_cookie(client, monkeypatch):
    async def reject(*args):
        raise InvalidCredentials

    monkeypatch.setattr(router, "login_user", reject)
    response = client.post(
        "/api/v1/auth/login",
        headers=ORIGIN,
        json={
            "email": "test@example.com",
            "password": "TestOnly-123!",
        },
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"
    assert "set-cookie" not in response.headers
    assert "TestOnly-123!" not in response.text


def test_cookie_is_private_and_production_secure(client, monkeypatch):
    async def accept(*args):
        return UserOutput(
            id=uuid4(), email="test@example.com", created_at=datetime.now(UTC)
        ), SecretStr("a" * 43)

    monkeypatch.setattr(router, "login_user", accept)
    client.app.state.settings.environment = "production"
    response = client.post(
        "/api/v1/auth/login",
        headers=ORIGIN,
        json={
            "email": "test@example.com",
            "password": "TestOnly-123!",
        },
    )
    assert response.status_code == 200
    cookie = response.headers["set-cookie"]
    for flag in ["HttpOnly", "Secure", "SameSite=lax", "Path=/"]:
        assert flag in cookie
    assert "a" * 43 not in response.text
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1",
    reason="需要显式启用本地数据库回滚测试",
)
def test_postgres_registration_login_expiry_and_revocation(monkeypatch):
    async def scenario():
        settings = Settings()
        engine = create_db_engine(settings.database_url.get_secret_value())
        try:
            async with engine.connect() as connection:
                transaction = await connection.begin()
                try:
                    app = create_app(settings)

                    async def isolated_session():
                        async with AsyncSession(
                            bind=connection,
                            expire_on_commit=False,
                            join_transaction_mode="create_savepoint",
                        ) as session:
                            yield session

                    app.dependency_overrides[get_session] = isolated_session
                    # 使用真实路由、服务和 PostgreSQL；外层事务不会提交。
                    async with httpx.AsyncClient(
                        transport=httpx.ASGITransport(
                            app=app,
                            client=(f"auth-test-{uuid4().hex}", 12345),
                            raise_app_exceptions=False,
                        ),
                        base_url="http://127.0.0.1:8000",
                        headers=ORIGIN,
                        trust_env=False,
                    ) as client:
                        data = {
                            "email": f"auth-test-{uuid4().hex}@example.com",
                            "password": "TestOnly-2026!",
                        }
                        response = await client.post("/api/v1/auth/register", json=data)
                        assert response.status_code == 201
                        user_id = response.json()["id"]
                        assert (
                            await client.post("/api/v1/auth/register", json=data)
                        ).status_code == 409
                        wrong = {**data, "password": "Incorrect-123!"}
                        assert (
                            await client.post("/api/v1/auth/login", json=wrong)
                        ).status_code == 401
                        account_key = sha256(data["email"].encode()).hexdigest()
                        failed_events = (
                            await connection.execute(
                                select(LoginAudit.event, LoginAudit.user_id).where(
                                    LoginAudit.account_key == account_key
                                )
                            )
                        ).all()
                        # 返回 401 后，失败事件已经保存，但没有冒认用户身份。
                        assert failed_events == [("login_failed", None)]
                        assert (
                            await connection.scalar(
                                select(func.count())
                                .select_from(LoginSession)
                                .where(LoginSession.user_id == user_id)
                            )
                            == 0
                        )
                        assert (
                            await client.post("/api/v1/auth/login", json=data)
                        ).status_code == 200
                        token = client.cookies["datapilot_session"]
                        assert (
                            await connection.scalar(
                                select(func.count())
                                .select_from(LoginAudit)
                                .where(
                                    LoginAudit.account_key == account_key,
                                    LoginAudit.event == "login_succeeded",
                                    LoginAudit.user_id == user_id,
                                )
                            )
                            == 1
                        )
                        assert (await client.get("/api/v1/auth/me")).json()[
                            "id"
                        ] == user_id
                        stored = await connection.scalar(
                            select(User.password_hash).where(
                                User.email == data["email"]
                            )
                        )
                        assert password_hasher.verify(data["password"], stored)
                        assert await connection.scalar(
                            select(LoginSession.token_hash).where(
                                LoginSession.token_hash == hash_session_token(token)
                            )
                        )
                        assert (
                            await client.post("/api/v1/auth/logout")
                        ).status_code == 204
                        assert (await client.get("/api/v1/auth/me")).status_code == 401
                        # 审计写入失败：已 flush 的会话也必须回滚，不能发 Cookie。
                        before_count = await connection.scalar(
                            select(func.count())
                            .select_from(LoginSession)
                            .where(LoginSession.user_id == user_id)
                        )
                        client.cookies.clear()
                        with monkeypatch.context() as patch:
                            patch.setattr(
                                service,
                                "insert_login_audit",
                                AsyncMock(
                                    side_effect=RuntimeError("audit unavailable")
                                ),
                            )
                            failure = await client.post("/api/v1/auth/login", json=data)
                        assert failure.status_code == 500
                        assert "set-cookie" not in failure.headers
                        assert "audit unavailable" not in failure.text
                        assert (
                            await connection.scalar(
                                select(func.count())
                                .select_from(LoginSession)
                                .where(LoginSession.user_id == user_id)
                            )
                            == before_count
                        )
                        # 重放已经撤销的旧凭证必须失败。
                        client.cookies.set("datapilot_session", token)
                        assert (await client.get("/api/v1/auth/me")).status_code == 401
                        client.cookies.clear()
                        assert (
                            await client.post("/api/v1/auth/logout")
                        ).status_code == 204
                        assert (
                            await client.post("/api/v1/auth/login", json=data)
                        ).status_code == 200
                        token = client.cookies["datapilot_session"]
                        await connection.execute(
                            update(LoginSession)
                            .where(LoginSession.token_hash == hash_session_token(token))
                            # 外层回滚事务的 now() 固定在事务开始时，和业务查询使用同一时钟。
                            .values(expires_at=func.now() - timedelta(seconds=1))
                        )
                        assert (await client.get("/api/v1/auth/me")).status_code == 401
                finally:
                    await transaction.rollback()
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_rate_limit_blocks_password_verification(client, monkeypatch):
    monkeypatch.setattr(router, "check_login_rate", AsyncMock(return_value=30))
    login_mock = AsyncMock()
    monkeypatch.setattr(router, "login_user", login_mock)

    response = client.post(
        "/api/v1/auth/login",
        headers=ORIGIN,
        json={"email": "test@example.com", "password": "WrongOnly-123!"},
    )

    assert response.status_code == 429
    assert response.headers["Retry-After"] == "30"
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json()["error"]["code"] == "login_rate_limited"
    login_mock.assert_not_awaited()
    assert "set-cookie" not in response.headers


@pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1",
    reason="需要显式启用本地数据库回滚测试",
)
def test_postgres_rate_limits_and_expiry():
    async def scenario():
        engine = create_db_engine(Settings().database_url.get_secret_value())
        marker = uuid4().hex
        source = f"rate-test-{marker}"
        email = f"rate-test-{marker}@example.com"
        email_key = "email:" + sha256(email.encode()).hexdigest()
        try:
            async with engine.connect() as connection:
                transaction = await connection.begin()
                try:
                    async with AsyncSession(
                        bind=connection,
                        expire_on_commit=False,
                        join_transaction_mode="create_savepoint",
                    ) as session:
                        # 相同邮箱前五次放行，第六次拒绝。
                        for _ in range(5):
                            assert (
                                await service.check_login_rate(session, source, email)
                                == 0
                            )
                        assert (
                            1
                            <= await service.check_login_rate(session, source, email)
                            <= 60
                        )

                        # 换来源、改邮箱大小写，都不能绕过邮箱配额。
                        assert (
                            await service.check_login_rate(
                                session, source + "-other", email.upper()
                            )
                            > 0
                        )

                        # 仅将本次测试邮箱窗口设为过期，不等待或修改生产时钟。
                        await connection.execute(
                            update(LoginRateBucket)
                            .where(LoginRateBucket.key == email_key)
                            .values(resets_at=func.now() - timedelta(seconds=1))
                        )
                        assert (
                            await service.check_login_rate(session, source, email) == 0
                        )
                        assert (
                            await connection.scalar(
                                select(LoginRateBucket.attempts).where(
                                    LoginRateBucket.key == email_key
                                )
                            )
                            == 1
                        )

                        # 不同邮箱仍共享同一来源的十次配额。
                        other_source = source + "-ip-limit"
                        for index in range(10):
                            assert (
                                await service.check_login_rate(
                                    session,
                                    other_source,
                                    f"{marker}-{index}@example.com",
                                )
                                == 0
                            )
                        assert (
                            await service.check_login_rate(
                                session, other_source, f"{marker}-overflow@example.com"
                            )
                            > 0
                        )
                finally:
                    await transaction.rollback()
        finally:
            await engine.dispose()

    asyncio.run(scenario())
