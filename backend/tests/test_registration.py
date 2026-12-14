"""边界回归测试：不连接开发数据库，不启动 Docker。"""

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.core.database import get_session
from app.main import create_app
from app.modules.identity import repository, router, service
from app.modules.identity.errors import EmailAlreadyExists
from app.modules.identity.models import User
from app.modules.identity.schemas import RegisterInput, UserOutput


@pytest.mark.parametrize(
    "password,valid",
    [
        ("a1234567", True),
        ("1" * 19 + "a", True),
        ("1234567!", True),
        ("abc123!", False),
        ("a" * 21, False),
        ("12345678", False),
        ("1234567 ", False),
    ],
)
def test_password_policy(password, valid):
    if valid:
        assert RegisterInput(email="learner@example.com", password=password)
    else:
        with pytest.raises(ValidationError):
            RegisterInput(email="learner@example.com", password=password)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(router, "check_registration_rate", AsyncMock(return_value=0))
    app = create_app(
        Settings(
            _env_file=None,
            environment="test",
            database_url="postgresql+asyncpg://unused:unused@127.0.0.1/unused",
        )
    )

    async def no_database():
        yield None

    app.dependency_overrides[get_session] = no_database
    # 不进入 lifespan；此处只测 HTTP 契约，数据库另行集成验收。
    test_client = TestClient(app, raise_server_exceptions=False)
    try:
        yield test_client
    finally:
        test_client.close()


def test_validation_does_not_echo_password(client):
    password = "short!"
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "learner@example.com",
            "password": password,
        },
    )
    assert response.status_code == 422
    assert password not in response.text
    assert response.json()["error"]["code"] == "validation_error"
    assert response.json()["error"]["details"][0]["field"] == "body.password"


def test_extra_registration_fields_rejected(client):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "learner@example.com",
            "password": "DemoOnly-2026!",
            "is_admin": True,
        },
    )
    assert response.status_code == 422
    assert any(
        issue["code"] == "extra_forbidden"
        for issue in response.json()["error"]["details"]
    )


def test_duplicate_email_contract(client, monkeypatch):
    monkeypatch.setattr(
        router, "register_user", AsyncMock(side_effect=EmailAlreadyExists)
    )
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "learner@example.com",
            "password": "DemoOnly-2026!",
        },
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "email_already_exists"


def test_success_response_has_only_public_fields(client, monkeypatch):
    user = UserOutput(
        id=uuid4(), email="learner@example.com", created_at=datetime.now(UTC)
    )
    monkeypatch.setattr(router, "register_user", AsyncMock(return_value=user))
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "learner@example.com",
            "password": "DemoOnly-2026!",
        },
    )
    assert response.status_code == 201
    assert set(response.json()) == {"id", "email", "created_at"}


def test_unexpected_error_is_not_exposed(client, monkeypatch):
    monkeypatch.setattr(
        router,
        "register_user",
        AsyncMock(side_effect=RuntimeError("private-database-details")),
    )
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "learner@example.com",
            "password": "DemoOnly-2026!",
        },
    )
    assert response.status_code == 500
    assert "private-database-details" not in response.text
    assert response.json()["error"]["code"] == "internal_error"


def make_integrity_error(constraint, sqlstate="23505"):
    driver = Exception("driver error")
    driver.constraint_name = constraint
    original = Exception("adapter error")
    original.sqlstate = sqlstate
    original.__cause__ = driver
    return IntegrityError("INSERT", {}, original, hide_parameters=True)


@pytest.mark.parametrize(
    "constraint,sqlstate,expected",
    [
        ("users_email_key", "23505", EmailAlreadyExists),
        ("users_pkey", "23505", IntegrityError),
        ("users_email_key", "23502", IntegrityError),
    ],
)
def test_only_email_unique_violation_becomes_duplicate(constraint, sqlstate, expected):
    session = SimpleNamespace(
        add=MagicMock(),
        flush=AsyncMock(side_effect=make_integrity_error(constraint, sqlstate)),
    )
    with pytest.raises(expected):
        asyncio.run(repository.insert_user(session, User()))


class Transaction:
    def __init__(self, commit_error=None):
        self.committed = False
        self.rolled_back = False
        self.commit_error = commit_error

    async def __aenter__(self):
        return self

    async def __aexit__(self, kind, value, traceback):
        if kind is not None:
            self.rolled_back = True
        elif self.commit_error:
            raise self.commit_error
        else:
            self.committed = True


def test_service_hashes_password_normalizes_email_and_commits(monkeypatch):
    transaction = Transaction()
    session = SimpleNamespace(begin=lambda: transaction)
    saved = []

    async def insert(session, user):
        user.id = uuid4()
        user.created_at = datetime.now(UTC)
        saved.append(user)

    monkeypatch.setattr(service, "insert_user", insert)
    data = RegisterInput(email="Learner@example.com", password="DemoOnly-2026!")
    result = asyncio.run(service.register_user(session, data))
    assert result.email == "learner@example.com"
    assert transaction.committed
    assert service.password_hasher.verify(
        data.password.get_secret_value(), saved[0].password_hash
    )
    assert data.password.get_secret_value() not in repr(data)
    assert "password" not in result.model_dump()


def test_service_propagates_conflict_and_rolls_back(monkeypatch):
    transaction = Transaction()
    session = SimpleNamespace(begin=lambda: transaction)
    monkeypatch.setattr(
        service, "insert_user", AsyncMock(side_effect=EmailAlreadyExists)
    )
    data = RegisterInput(email="learner@example.com", password="DemoOnly-2026!")
    with pytest.raises(EmailAlreadyExists):
        asyncio.run(service.register_user(session, data))
    assert transaction.rolled_back
    assert not transaction.committed


def test_commit_failure_cannot_return_success(monkeypatch):
    transaction = Transaction(commit_error=RuntimeError("commit failed"))
    session = SimpleNamespace(begin=lambda: transaction)

    async def insert(session, user):
        user.id = uuid4()
        user.created_at = datetime.now(UTC)

    monkeypatch.setattr(service, "insert_user", insert)
    data = RegisterInput(email="learner@example.com", password="DemoOnly-2026!")
    with pytest.raises(RuntimeError, match="commit failed"):
        asyncio.run(service.register_user(session, data))
