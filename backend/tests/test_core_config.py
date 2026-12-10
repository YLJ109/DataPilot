"""基础设施移动后，配置仍定位正式后端目录。"""

from pathlib import Path

from app.core.config import BACKEND_DIR, Settings


def test_config_location_is_independent_of_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    backend = Path(__file__).resolve().parents[1]
    assert BACKEND_DIR == backend
    assert Settings.model_config["env_file"] == backend / ".env"
