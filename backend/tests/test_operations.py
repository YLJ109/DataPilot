import json
from pathlib import Path

import pytest

from app.core.config import Settings
from app.operations import restore, snapshot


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
