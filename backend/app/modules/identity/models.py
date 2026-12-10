from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class User(Base):
    __tablename__ = "users"
    # 沿用已建数据库的约束名，不修改已执行的历史迁移。
    __table_args__ = (UniqueConstraint("email", name="users_email_key"),)

    # 插入用户时生成唯一 ID
    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=uuid4,
    )

    # 数据库保证邮箱不重复
    email: Mapped[str] = mapped_column(
        String(320),
    )

    # 只保存密码哈希
    password_hash: Mapped[str] = mapped_column(String(255))

    # 由数据库记录创建时间
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )


class LoginSession(Base):
    __tablename__ = "login_sessions"
    __table_args__ = (
        UniqueConstraint(
            "token_hash",
            name="login_sessions_token_hash_key",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=uuid4,
    )

    # 会话属于哪个用户
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
    )

    # 只保存随机登录凭证的摘要
    token_hash: Mapped[str] = mapped_column(String(64))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    # 到期时间由登录服务设置
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        index=True,
    )

    # 退出登录时记录撤销时间
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
    )


class LoginRateBucket(Base):
    __tablename__ = "login_rate_buckets"

    # 区分 IP 和邮箱；例如 ip:摘要、email:摘要
    key: Mapped[str] = mapped_column(String(80), primary_key=True)

    attempts: Mapped[int] = mapped_column(Integer)

    # 当前计数窗口的结束时间
    resets_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        index=True,
    )


class LoginAudit(Base):
    __tablename__ = "login_audits"
    __table_args__ = (
        CheckConstraint(
            "event IN ('login_succeeded', 'login_failed')",
            name="login_audits_event_check",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=uuid4,
    )

    event: Mapped[str] = mapped_column(String(32))

    # 用邮箱摘要关联同一个登录目标，不保存明文邮箱
    account_key: Mapped[str] = mapped_column(
        String(64),
        index=True,
    )

    # 失败时为空；成功时记录已验证的用户
    user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        index=True,
    )
