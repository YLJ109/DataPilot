"""注册哈希前限流，真实隔离PG检验提交、到期与登录配额隔离。"""

import asyncio
import os
from datetime import timedelta
from hashlib import sha256
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import func, update
from task_support import harness

from app.modules.identity import router, service
from app.modules.identity.models import LoginRateBucket

pytestmark = pytest.mark.skipif(
    os.getenv("DATAPILOT_TEST_DATABASE") != "1", reason="需要隔离PostgreSQL"
)


def test_duplicate_registration_is_limited_before_password_hash(tmp_path, monkeypatch):
    async def scenario():
        async with harness(tmp_path) as (owner, _, _, _, _, _):
            email = (await owner.get("/api/v1/auth/me")).json()["email"]
            original = router.register_user
            calls = AsyncMock(wraps=original)
            monkeypatch.setattr(router, "register_user", calls)
            data = {"email": email, "password": "Register-2026!"}
            # 初始注册已占邮箱一次；两次重复仍真实校验，第四次在哈希前拒绝。
            for _ in range(2):
                assert (
                    await owner.post("/api/v1/auth/register", json=data)
                ).status_code == 409
            response = await owner.post("/api/v1/auth/register", json=data)
            assert response.status_code == 429
            assert response.json()["error"]["code"] == "registration_rate_limited"
            assert 1 <= int(response.headers["Retry-After"]) <= 60
            assert response.headers["Cache-Control"] == "no-store"
            assert calls.await_count == 2
            assert data["password"] not in response.text

    asyncio.run(scenario())


def test_registration_ip_quota_is_committed_expires_and_does_not_block_login(tmp_path):
    async def scenario():
        async with harness(tmp_path) as (_, _, factory, _, _, _):
            marker = uuid4().hex
            source = "registration-ip-" + marker
            async with factory() as session:
                for i in range(5):
                    assert (
                        await service.check_registration_rate(
                            session, source, f"registration-{marker}-{i}@example.com"
                        )
                        == 0
                    )
            async with factory() as session:
                email = f"registration-{marker}-next@example.com"
                assert await service.check_registration_rate(session, source, email) > 0
                assert await service.check_login_rate(session, source, email) == 0
            async with factory() as session, session.begin():
                await session.execute(
                    update(LoginRateBucket)
                    .where(
                        LoginRateBucket.key
                        == "register_ip:" + sha256(source.encode()).hexdigest()
                    )
                    .values(resets_at=func.now() - timedelta(seconds=1))
                )
            async with factory() as session:
                assert (
                    await service.check_registration_rate(session, source, email) == 0
                )

    asyncio.run(scenario())
