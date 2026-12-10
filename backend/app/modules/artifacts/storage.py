from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import BinaryIO
from uuid import uuid4

from app.modules.artifacts.errors import UploadRejected


@dataclass(frozen=True)
class StoredFile:
    original_name: str
    storage_key: str
    size_bytes: int
    sha256: str


def store_upload(
    source: BinaryIO,
    filename: str | None,
    storage_dir: Path,
    max_bytes: int,
    *,
    allowed_suffixes: frozenset[str] = frozenset({".csv", ".xlsx"}),
) -> StoredFile:
    # 去掉文件名中可能携带的路径
    name = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    if not name or len(name) > 255 or any(ord(c) < 32 for c in name):
        raise UploadRejected(422, "invalid_filename", "文件名不合法")

    if Path(name).suffix.lower() not in allowed_suffixes:
        supported = "、".join(sorted(allowed_suffixes))
        raise UploadRejected(
            415,
            "unsupported_file_type",
            f"仅支持以下文件格式：{supported}",
        )

    root = storage_dir.resolve()
    root.mkdir(parents=True, exist_ok=True)

    storage_key = uuid4().hex
    digest = sha256()
    size = 0
    temporary = None

    try:
        # 先写临时文件，完整收到后再改名
        with NamedTemporaryFile(dir=root, prefix=".upload-", delete=False) as target:
            temporary = Path(target.name)
            source.seek(0)

            while chunk := source.read(64 * 1024):
                size += len(chunk)
                if size > max_bytes:
                    raise UploadRejected(413, "file_too_large", "文件超过大小限制")

                target.write(chunk)
                digest.update(chunk)

            if size == 0:
                raise UploadRejected(422, "empty_file", "不能上传空文件")

        # Windows 下需要先关闭文件再改名
        temporary.rename(root / storage_key)
        temporary = None
    finally:
        # 上传失败，删除未完成的文件
        if temporary is not None:
            temporary.unlink(missing_ok=True)

    return StoredFile(name, storage_key, size, digest.hexdigest())


def discard_upload(stored: StoredFile, storage_dir: Path) -> None:
    root = storage_dir.resolve()
    path = (root / stored.storage_key).resolve()
    if path.parent != root:
        raise ValueError("文件存储路径异常")
    path.unlink(missing_ok=True)
