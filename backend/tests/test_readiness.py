import os

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


@pytest.mark.skipif(os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="需要真实数据库")
def test_ready_reflects_database_availability_without_exposing_failure():
    app = create_app(Settings(worker_enabled=False))
    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok"}
        assert client.get("/ready").json() == {"status": "ready"}

        class UnavailableEngine:
            def connect(self):
                raise RuntimeError("private connection credentials must not escape")

        original = app.state.db_engine
        app.state.db_engine = UnavailableEngine()
        try:
            response = client.get("/ready")
            assert response.status_code == 503
            assert response.json() == {"status": "unavailable"}
            assert client.get("/health").status_code == 200
        finally:
            app.state.db_engine = original
