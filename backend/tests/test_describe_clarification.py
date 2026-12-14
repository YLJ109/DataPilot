import asyncio
import os
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from task_support import harness

from app.modules.tasks.models import AnalysisTask, TaskStep
from app.modules.tasks.worker import run_once


@pytest.mark.skipif(os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="真实隔离PG业务澄清边界")
@pytest.mark.parametrize("categories,operation,program_error,clarifies", [
    (["definition", "definition"], "describe", False, True),
    (["missing_evidence"], "describe", False, True),
    (["number"], "describe", False, False),
    (["unsupported"], "describe", False, False),
    (["definition", "number"], "describe", False, False),
    ([], "describe", False, False),
    (["definition"], "describe", True, False),
    (["definition"], "correlation", False, False),
])
def test_only_semantic_describe_gaps_ask_for_input_without_publishing(tmp_path, monkeypatch, categories, operation, program_error, clarifies):
    roles = []

    async def role(*args, **kwargs):
        roles.append(kwargs["role"])
        if kwargs["role"] == "analyst":
            execution = await kwargs["execute_analytics"]()
            return {"data": {"title": "不应发布的候选", "claims": [{
                "text": "不应展示的候选100行" if program_error else "不应展示的候选{{sample_count}}行", "kind": "observation",
                "result_refs": ["sample_count"], "evidence_ids": [],
            }]}, "model": "controlled-test", "tool_calls": [{"tool": "execute_analytics", "result": execution}]}
        assert kwargs["role"] == "verifier"
        return {"data": {"status": "unknown", "issues": [{"category": category, "message": "请明确标识和缺失值口径"} for category in categories]}}

    monkeypatch.setattr("app.modules.tasks.pipeline.run_role", role)

    async def scenario():
        async with harness(tmp_path) as (owner, _, factory, settings, dataset, version):
            created = await owner.post("/api/v1/tasks", json={"question": "查看基础统计和业务口径", "dataset_id": str(dataset.id),
                "dataset_version_id": str(version.id)}, headers={"Idempotency-Key": uuid4().hex})
            assert created.status_code == 201
            identifier = UUID(created.json()["id"])
            endpoint = "/api/v1/tasks/" + str(identifier)
            parameters = {"columns": ["金额"]} if operation == "describe" else {"x_column": "金额", "y_column": "金额"}
            async with factory() as session, session.begin():
                task = await session.get(AnalysisTask, identifier)
                task.plan = {"analysis_kind": "analytics", "operation": operation, "parameters": parameters}
                task.status = "awaiting_approval"
            assert (await owner.post(endpoint + "/approve", json={"revision": 1})).status_code == 200
            assert await run_once(factory, settings, "clarification-controlled")
            final = (await owner.get(endpoint)).json()
            assert roles == ["analyst", "verifier", "analyst", "verifier"]
            assert (await owner.get("/api/v1/reports")).json()["total"] == 0
            assert not any("不应展示的候选" in message["content"] for message in final["messages"])
            async with factory() as session:
                task = await session.get(AnalysisTask, identifier)
                assert task.lease_owner is None and task.lease_expires_at is None
                steps = list(await session.scalars(select(TaskStep).where(TaskStep.task_id == identifier)))
                assert any(step.kind == "calculation" and step.status == "succeeded" for step in steps)
                assert any(step.kind == "validation" and step.output_payload["passed"] for step in steps)
            if not clarifies:
                assert final["status"] == "failed" and final["error_code"] == "verification_failed"
                return
            assert final["status"] == "awaiting_input" and final["phase"] == "clarification"
            assert final["error_code"] is None and final["finished_at"] is None
            assert final["result"]["questions"].count("请明确标识和缺失值口径") == 1
            assert final["messages"][-1]["role"] == "assistant" and final["messages"][-1]["revision"] == 1
            supplemented = await owner.post(endpoint + "/supplement", json={"revision": 1, "answer": "标识是业务唯一键，金额均值只统计有效记录，缺失不填零"})
            assert supplemented.status_code == 200
            continued = supplemented.json()
            assert continued["status"] == "pending" and continued["plan_revision"] == 2
            assert continued["plan"] is None and continued["approved_revision"] is None

    asyncio.run(scenario())
