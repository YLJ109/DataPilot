import asyncio
import hashlib
import os
import selectors
import socket
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen
from uuid import uuid4

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from task_support import CSV, PLAN

from app.core.config import Settings
from app.core.database import Base
from app.main import create_app
from app.modules.artifacts.models import Artifact
from app.modules.datasets.models import Dataset, DatasetVersion
from app.modules.datasets.parser import inspect_csv
from app.modules.identity.models import User
from app.modules.reports.models import Report
from app.modules.tasks.models import AnalysisTask, TaskStep


@pytest.fixture
def recovery_executor(tmp_path, monkeypatch):
    """子进程验收自带执行器，不能依赖开发机已启动的服务或密钥。"""
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    token = uuid4().hex
    monkeypatch.setenv("EXECUTION_URL", f"http://127.0.0.1:{port}")
    monkeypatch.setenv("EXECUTION_TOKEN", token)
    monkeypatch.setenv("EXECUTION_RESULTS_DIR", str(tmp_path / "executions"))
    with (tmp_path / "executor.log").open("w", encoding="utf-8") as output:
        child = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "executor:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=Path(__file__).resolve().parents[1], stdout=output, stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 25
            ready = False
            while child.poll() is None and time.monotonic() < deadline:
                try:
                    request = Request(f"http://127.0.0.1:{port}/health", headers={"Authorization": "Bearer " + token})
                    with urlopen(request, timeout=1) as response:
                        ready = response.status == 200
                    if ready:
                        break
                except (URLError, TimeoutError):
                    time.sleep(0.1)
            assert ready, (tmp_path / "executor.log").read_text(encoding="utf-8")
            yield
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)


@pytest.mark.skipif(os.getenv("DATAPILOT_TEST_DATABASE") != "1" or os.getenv("DATAPILOT_TEST_SANDBOX") != "1",
                    reason="强杀恢复验收需真实PostgreSQL与Docker")
def test_worker_process_kill_resumes_without_recalculating_or_duplicate_report(tmp_path, recovery_executor):
    async def scenario():
        settings = Settings(storage_dir=tmp_path, worker_enabled=False)
        create_app(settings)
        schema = "recovery_" + uuid4().hex
        admin = create_async_engine(settings.database_url.get_secret_value())
        engine = create_async_engine(settings.database_url.get_secret_value(),
            connect_args={"server_settings": {"search_path": schema + ",public"}})
        factory = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with admin.begin() as connection:
                await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
            async with engine.begin() as connection:
                await connection.run_sync(lambda sync: Base.metadata.create_all(sync, checkfirst=False))
            raw = CSV.encode()
            (tmp_path / "source").write_bytes(raw)
            async with factory() as session, session.begin():
                user = User(email="recovery@example.com", password_hash="not-a-login-fixture")
                session.add(user)
                await session.flush()
                artifact = Artifact(owner_id=user.id, original_name="sales.csv", storage_key="source",
                    size_bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
                dataset = Dataset(owner_id=user.id, name="强杀恢复验收")
                session.add_all([artifact, dataset])
                await session.flush()
                version = DatasetVersion(dataset_id=dataset.id, artifact_id=artifact.id,
                    version_no=1, status="ready", profile=inspect_csv(tmp_path / "source"))
                session.add(version)
                await session.flush()
                task = AnalysisTask(owner_id=user.id, dataset_id=dataset.id, dataset_version_id=version.id,
                    question="恢复合成验收", plan=PLAN, plan_revision=1, approved_revision=1,
                    phase="execution", status="pending", idempotency_key=uuid4().hex)
                session.add(task)
                await session.flush()
                task_id = task.id
            marker = tmp_path / "worker-reached-analysis"
            child_env = {**os.environ, "RECOVERY_SCHEMA": schema, "RECOVERY_STORAGE": str(tmp_path),
                         "RECOVERY_MARKER": str(marker), "RECOVERY_PHASE": "crash"}
            child_script = Path(__file__).with_name("worker_process.py")
            with (tmp_path / "child.log").open("w", encoding="utf-8") as output:
                child = subprocess.Popen([sys.executable, str(child_script)], env=child_env,
                    stdout=output, stderr=subprocess.STDOUT)
                try:
                    deadline = time.monotonic() + 30
                    while not marker.exists() and child.poll() is None and time.monotonic() < deadline:
                        await asyncio.sleep(0.1)
                    assert marker.exists(), (tmp_path / "child.log").read_text(encoding="utf-8")
                    child.kill()
                    child.wait(timeout=10)
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.wait(timeout=10)
            async with factory() as session, session.begin():
                task = await session.get(AnalysisTask, task_id)
                assert task.status == "running" and task.fencing_token == 1
                # 显式推进租约过期条件；强杀是真实进程操作，不等待一分钟。
                task.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
                assert await session.scalar(select(func.count()).select_from(Report)) == 0
            child_env["RECOVERY_PHASE"] = "resume"
            result = await asyncio.to_thread(subprocess.run, [sys.executable, str(child_script)],
                env=child_env, capture_output=True, text=True, timeout=45)
            assert result.returncode == 0, result.stderr
            async with factory() as session:
                task = await session.get(AnalysisTask, task_id)
                assert task.status == "succeeded" and task.fencing_token == 2
                assert await session.scalar(select(func.count()).select_from(Report)) == 1
                calculations = list(await session.scalars(select(TaskStep).where(TaskStep.kind == "calculation")))
                assert len(calculations) == 1 and calculations[0].status == "succeeded"
                attempts = list(await session.scalars(select(TaskStep).where(TaskStep.kind == "analysis").order_by(TaskStep.attempt_no)))
                assert [step.status for step in attempts] == ["failed", "succeeded"]
                assert attempts[0].error_code == "worker_interrupted"
        finally:
            await engine.dispose()
            # 仅删除本测试生成并持有的独立 schema，绝不操作 public。
            async with admin.begin() as connection:
                await connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
            await admin.dispose()
    if sys.platform == "win32":
        with asyncio.Runner(loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector())) as runner:
            runner.run(scenario())
    else:
        asyncio.run(scenario())
