import json
import subprocess
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.config import Settings
from app.operations import release, restore, snapshot


def test_joint_snapshot_hashes_files_and_rejects_tampering(tmp_path, monkeypatch):
    storage = tmp_path / "source"
    storage.mkdir()
    (storage / "upload.csv").write_text("金额\n100", encoding="utf-8")
    settings = Settings(storage_dir=storage)
    destination = tmp_path / "backup"

    def database(*args, output=None, **kwargs):
        output.write(b"test-database-dump")

    monkeypatch.setattr("app.operations.database_command", database)
    with pytest.raises(ValueError, match="停止"):
        snapshot(settings, "postgres", destination, quiesced=False)
    result = snapshot(settings, "postgres", destination, quiesced=True)
    assert result["files"] == 2
    manifest = json.loads((destination / "manifest.json").read_text(encoding="utf-8"))
    assert set(manifest["files"]) == {"database.dump", "storage/upload.csv"}
    (destination / "storage/upload.csv").write_text("changed")
    with pytest.raises(ValueError, match="校验"):
        restore(
            settings,
            "postgres",
            destination,
            "datapilot_restore_test",
            tmp_path / "recovered",
        )
    with pytest.raises(ValueError, match="全新"):
        restore(settings, "postgres", destination, "datapilot", Path("unused"))
    with pytest.raises(FileExistsError):
        snapshot(settings, "postgres", destination, quiesced=True)


@pytest.fixture
def release_manifest(tmp_path):
    app = "datapilot-api@sha256:" + "a" * 64
    manifest = {
        "version": "acceptance",
        "database_heads": ["current-head"],
        "images": {
            "api": app,
            "worker": app,
            "dataset_worker": app,
            "executor": "datapilot-executor@sha256:" + "b" * 64,
            "web": "datapilot-web@sha256:" + "c" * 64,
        },
    }
    path = tmp_path / "release.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path, manifest


@pytest.mark.anyio
async def test_release_rejects_incompatible_database_without_starting_services(
    release_manifest, monkeypatch
):
    path, _ = release_manifest
    connection = AsyncMock()
    result = MagicMock()
    result.scalars.return_value = ["different-head"]
    connection.execute.return_value = result
    engine = MagicMock()
    engine.connect.return_value.__aenter__ = AsyncMock(return_value=connection)
    engine.dispose = AsyncMock()
    monkeypatch.setattr("app.operations.create_db_engine", lambda _: engine)
    started = []
    monkeypatch.setattr(
        "app.operations.subprocess.run", lambda *a, **k: started.append(a)
    )
    with pytest.raises(ValueError, match="数据库版本"):
        await release(Settings(), path, [Path("compose.yaml")])
    assert not started
    engine.dispose.assert_awaited_once()


@pytest.mark.anyio
async def test_release_failure_is_not_reported_as_success(
    release_manifest, monkeypatch
):
    path, _ = release_manifest
    connection = AsyncMock()
    result = MagicMock()
    result.scalars.return_value = ["current-head"]
    connection.execute.return_value = result
    engine = MagicMock()
    engine.connect.return_value.__aenter__ = AsyncMock(return_value=connection)
    engine.dispose = AsyncMock()
    monkeypatch.setattr("app.operations.create_db_engine", lambda _: engine)
    attempts = []

    def failed_publish(arguments, **kwargs):
        attempts.append(arguments)
        raise subprocess.CalledProcessError(1, arguments)

    monkeypatch.setattr("app.operations.subprocess.run", failed_publish)
    with pytest.raises(subprocess.CalledProcessError):
        await release(Settings(), path, [Path("compose.yaml")])
    # 失败须交给操作者处理；不自动执行破坏性的 down、数据库迁移或隐式回退。
    assert len(attempts) == 1
    assert "up" in attempts[0] and "--wait" in attempts[0]
    assert not any(value in attempts[0] for value in ("down", "--volumes", "alembic"))


@pytest.mark.anyio
@pytest.mark.parametrize(
    "unsafe_image", ["datapilot-api:latest", "datapilot-api@sha256:abc"]
)
async def test_release_requires_immutable_images_before_database_access(
    release_manifest, unsafe_image, monkeypatch
):
    path, manifest = release_manifest
    manifest["images"]["web"] = unsafe_image
    path.write_text(json.dumps(manifest), encoding="utf-8")

    def unexpected_database(_):
        pytest.fail("非法镜像清单不得访问数据库或启动部署")

    monkeypatch.setattr("app.operations.create_db_engine", unexpected_database)
    with pytest.raises(ValueError, match="不可变"):
        await release(Settings(), path, [Path("compose.yaml")])
