"""独立入口必须自行加载外键依赖，不能借用测试进程导入的模型。"""

import subprocess
import sys
from pathlib import Path


def test_worker_entrypoint_resolves_foreign_keys_in_fresh_process():
    result = subprocess.run(
        [sys.executable, "-c", """
import app.worker
from app.core.database import Base
from app.modules.tasks.models import AnalysisTask

assert 'datasets' in Base.metadata.tables
assert 'data_sources' in Base.metadata.tables
for table in Base.metadata.tables.values():
    for foreign_key in table.foreign_keys:
        assert foreign_key.column is not None
# ORM flush uses this dependency ordering when persisting a claimed task.
assert AnalysisTask.__table__ in AnalysisTask.__mapper__._sorted_tables
"""],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
