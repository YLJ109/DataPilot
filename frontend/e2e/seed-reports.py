"""Controlled UI fixtures only. No model was run; never used as Agent quality evidence."""

import asyncio
import hashlib
import json
import os
import sys
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.database import create_db_engine
from app.main import create_app  # noqa: F401 - registers application models
from app.modules.artifacts.models import Artifact
from app.modules.datasets.models import Dataset, DatasetVersion
from app.modules.datasets.parser import inspect_csv
from app.modules.identity.models import User
from app.modules.reports.models import Report
from app.modules.tasks.models import AnalysisTask


async def main():
    url = os.environ["E2E_DATABASE_URL"]
    if not (make_url(url).database or "").startswith("datapilot_browser_"):
        raise RuntimeError("Only the isolated browser database is permitted")
    owner = UUID(sys.argv[1])
    engine = create_db_engine(url)
    try:
        async with (
            async_sessionmaker(engine, expire_on_commit=False)() as session,
            session.begin(),
        ):
            user = await session.get(User, owner)
            if (
                not user
                or not user.email.startswith("workspace-fixture-")
                or not user.email.endswith("@example.com")
            ):
                raise RuntimeError(
                    "Owner must be a newly registered synthetic UI fixture account"
                )
            raw = "日期,金额\n2026-01-01,0\n2026-02-01,10\n2026-02-02,20\n".encode(
                "utf-8"
            )
            storage = Path(os.environ.get("E2E_STORAGE_DIR", ".e2e-storage")).resolve()
            storage.mkdir(parents=True, exist_ok=True)
            storage_key = "ui-fixture-" + uuid4().hex
            source = storage / storage_key
            source.write_bytes(raw)
            artifact = Artifact(
                owner_id=owner,
                original_name="controlled-ui.csv",
                storage_key=storage_key,
                size_bytes=len(raw),
                sha256=hashlib.sha256(raw).hexdigest(),
            )
            dataset = Dataset(owner_id=owner, name="受控UI夹具：非模型分析数据")
            session.add_all([artifact, dataset])
            await session.flush()
            version = DatasetVersion(
                dataset_id=dataset.id,
                artifact_id=artifact.id,
                version_no=1,
                status="ready",
                profile=inspect_csv(source),
            )
            session.add(version)
            await session.flush()
            reports = []
            for method in ["analytics", "sales"]:
                plan = (
                    {
                        "analysis_kind": "analytics",
                        "operation": "describe",
                        "parameters": {"columns": ["金额"]},
                        "evidence_ids": [],
                        "limitations": ["受控页面夹具，未调用模型"],
                    }
                    if method == "analytics"
                    else {
                        "metric": "销售额",
                        "definition": "受控页面夹具",
                        "date_column": "日期",
                        "amount_column": "金额",
                        "dimension_column": None,
                        "currency": "CNY",
                        "baseline": {"start": "2026-01-01", "end": "2026-01-31"},
                        "comparison": {"start": "2026-02-01", "end": "2026-02-28"},
                        "filters": {},
                        "evidence_ids": [],
                        "limitations": ["受控页面夹具，未调用模型"],
                    }
                )
                task = AnalysisTask(
                    owner_id=owner,
                    dataset_id=dataset.id,
                    dataset_version_id=version.id,
                    question="受控页面夹具，不代表真实模型验收",
                    plan=plan,
                    approved_revision=1,
                    status="succeeded",
                    phase="completed",
                    idempotency_key=uuid4().hex,
                    review_mode="dual",
                )
                session.add(task)
                await session.flush()
                calculation = (
                    {
                        "sample_count": 3,
                        "columns": {
                            "金额": {
                                "row_count": 3,
                                "numeric_count": 3,
                                "excluded": {
                                    "missing": 0,
                                    "non_numeric": 0,
                                    "non_finite": 0,
                                },
                                "min": 0,
                                "max": 20,
                                "mean": 10,
                                "median": 10,
                                "std": 10,
                                "q1": 5,
                                "q2": 10,
                                "q3": 15,
                            }
                        },
                        "limitations": ["受控页面夹具"],
                    }
                    if method == "analytics"
                    else {
                        "baseline_total": "0",
                        "comparison_total": "30",
                        "delta": "30",
                        "growth_rate": None,
                        "currency": "CNY",
                        "groups": [],
                    }
                )
                content = {
                    "analysis_kind": method,
                    "dataset_id": str(dataset.id),
                    "dataset_version_id": str(version.id),
                    "source_sha256": artifact.sha256,
                    "question": task.question,
                    "plan": plan,
                    "knowledge_version_ids": [],
                    "calculation": calculation,
                    "analysis": {
                        "title": "受控UI夹具",
                        "claims": [
                            {
                                "text": "受控页面报告，未调用真实模型",
                                "kind": "limitation",
                                "result_refs": [],
                                "evidence_ids": [],
                            }
                        ],
                    },
                    "evidence": [],
                    "validation": {"passed": True, "checks": {}},
                    "verification": {"status": "passed"},
                    "cost_cents": None,
                }
                report = Report(
                    owner_id=owner,
                    task_id=task.id,
                    plan_revision=1,
                    title=f"受控UI夹具-{method}（非模型）",
                    content=content,
                )
                session.add(report)
                await session.flush()
                task.result = {"report_id": str(report.id)}
                reports.append(str(report.id))
            print(json.dumps({"reports": reports}))
    finally:
        await engine.dispose()


asyncio.run(main())
