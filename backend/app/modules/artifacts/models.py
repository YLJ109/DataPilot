from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Artifact(Base):
    __tablename__ = "artifacts"
    __table_args__ = (
        CheckConstraint(
            "size_bytes >= 0",
            name="artifacts_size_check",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        primary_key=True,
        default=uuid4,
    )

    owner_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        index=True,
    )

    # 用户上传时的文件名，仅用于展示
    original_name: Mapped[str] = mapped_column(String(255))

    # 服务端生成的存储标识，不直接使用原文件名
    storage_key: Mapped[str] = mapped_column(
        String(255),
        unique=True,
    )

    size_bytes: Mapped[int] = mapped_column(BigInteger)

    # 实际文件内容的摘要，用于检查完整性
    sha256: Mapped[str] = mapped_column(String(64))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
