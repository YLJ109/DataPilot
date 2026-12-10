import asyncio
import os
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from task_support import PLAN, harness, new_task

from app.modules.execution.calculator import calculate
from app.modules.tasks.errors import LeaseLost
from app.modules.tasks.models import TaskStep
from app.modules.tasks.repository import (
    claim_next_task,
    fail_step,
    finish_step,
    finish_task,
    start_step,
)
from app.modules.tasks.worker import run_once

pytestmark = pytest.mark.skipif(os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="需要显式启用数据库回滚测试")


def test_confirmed_manual_plan_cannot_invent_knowledge_citations(tmp_path, monkeypatch):
    calls = []

    async def planner(*args, **kwargs):
        calls.append(kwargs["role"])
        assert kwargs["role"] == "planner"
        return {"data": {"status": "ready", "plan": PLAN, "questions": []},
                "model": "controlled-fixture", "usage": [], "tool_calls": []}

    async def lease(*args):
        return None

    async def unexpected_execution(*args, **kwargs):
        raise AssertionError("无效知识引用不得进入计算")

    monkeypatch.setattr("app.modules.tasks.pipeline.run_role", planner)
    monkeypatch.setattr("app.modules.tasks.pipeline.claim_execution_lease", lease)
    monkeypatch.setattr("app.modules.tasks.pipeline.execute", unexpected_execution)

    async def scenario():
        async with harness(tmp_path) as (owner, other, factory, settings, dataset, version):
            task = await new_task(owner, dataset, version)
            endpoint = "/api/v1/tasks/" + task["id"]
            assert await run_once(factory, settings, "citation-planning")
            edited = await owner.put(endpoint + "/plan", json={
                "revision": 1, "plan": {**PLAN, "evidence_ids": ["nonexistent-citation"]},
            })
            assert edited.status_code == 200, edited.text
            assert (await owner.post(endpoint + "/approve", json={"revision": 2})).status_code == 200
            assert await run_once(factory, settings, "citation-execution")
            final = (await owner.get(endpoint)).json()
            assert final["status"] == "failed" and final["error_code"] == "invalid_plan"
            assert (await owner.get("/api/v1/reports")).json()["total"] == 0
            assert calls == ["planner"]

    asyncio.run(scenario())


def test_fencing_and_immutable_attempts(tmp_path):
    async def scenario():
        async with harness(tmp_path) as (owner, other, factory, settings, dataset, version):
            created = await new_task(owner, dataset, version)
            now = datetime.now(timezone.utc)
            async with factory() as session:
                first = await claim_next_task(session, "first", now, now - timedelta(seconds=1))
            async with factory() as session:
                second = await claim_next_task(session, "second", now, now + timedelta(seconds=60))
            assert second.fencing_token > first.fencing_token
            with pytest.raises(LeaseLost):
                async with factory() as session:
                    await start_step(session, first.id, first.fencing_token, step_no=1, kind="test", input_payload={})
            async with factory() as session:
                assert await start_step(session, second.id, second.fencing_token, step_no=1, kind="test", input_payload={}) == 1
            async with factory() as session:
                await fail_step(session, second.id, second.fencing_token, step_no=1, error_code="first_error", error_message="first failure")
            async with factory() as session:
                assert await start_step(session, second.id, second.fencing_token, step_no=1, kind="test", input_payload={}) == 2
            async with factory() as session:
                await finish_step(session, second.id, second.fencing_token, step_no=1, output_payload={"ok": True})
            async with factory() as session:
                attempts = list(await session.scalars(select(TaskStep).where(TaskStep.task_id == second.id).order_by(TaskStep.attempt_no)))
                assert [item.status for item in attempts] == ["failed", "succeeded"]
                assert attempts[0].error_code == "first_error"
            cancelled = await owner.post(f"/api/v1/tasks/{created['id']}/cancel")
            assert cancelled.json()["status"] == "cancelling"
            async with factory() as session:
                assert not await finish_task(session, second.id, second.fencing_token, status="succeeded", error_code=None, now=now, event_type="task_succeeded", payload={})
    asyncio.run(scenario())


@pytest.mark.parametrize("verification_status", ["passed", "failed", "repair_unexecuted", "repair_verified"])
def test_pipeline_confirmation_calculation_and_publication(tmp_path, monkeypatch, verification_status):
    calls = []
    retry_verified = [False]
    async def fake_role(*args, **kwargs):
        calls.append(kwargs)
        if kwargs["role"] == "planner":
            data = {"status": "ready", "plan": PLAN, "questions": []}
        elif kwargs["role"] == "analyst":
            data = {"title": "季度销售额变化", "claims": [{"text": "销售额由{{baseline_total}}降至{{comparison_total}}", "kind": "observation", "result_refs": ["baseline_total", "comparison_total"], "evidence_ids": []}]}
        else:
            status = "passed" if retry_verified[0] or verification_status == "passed" or (verification_status.startswith("repair_") and kwargs["attempt"] == 2) else "failed"
            data = {"status": status, "issues": [] if status == "passed" else [{"claim_index": 0, "category": "unsupported", "message": "测试拒绝"}]}
        return {"data": data, "model": "test-double", "usage": [], "cost_cents": None, "tool_calls": [{"tool": "execute_analysis", "result": {"verified": not (verification_status == "repair_unexecuted" and kwargs["role"] == "analyst" and kwargs["attempt"] == 2)}}]}
    async def fake_execution(settings, identifier, rows, plan, code=None):
        return calculate(rows, plan)
    monkeypatch.setattr("app.modules.tasks.pipeline.run_role", fake_role)
    monkeypatch.setattr("app.modules.tasks.pipeline.execute", fake_execution)
    async def lease(*args):
        return None
    monkeypatch.setattr("app.modules.tasks.pipeline.claim_execution_lease", lease)
    async def scenario():
        async with harness(tmp_path) as (owner, other, factory, settings, dataset, version):
            task = await new_task(owner, dataset, version)
            endpoint = "/api/v1/tasks/" + task["id"]
            assert await run_once(factory, settings, "test")
            waiting = (await owner.get(endpoint)).json()
            assert waiting["status"] == "awaiting_approval"
            assert (await owner.get("/api/v1/reports")).json()["total"] == 0
            assert not await run_once(factory, settings, "test")
            assert (await owner.post(endpoint + "/approve", json={"revision": 1})).status_code == 200
            assert await run_once(factory, settings, "test")
            final = (await owner.get(endpoint)).json()
            assert final["status"] == ("succeeded" if verification_status in {"passed", "repair_verified"} else "failed")
            if verification_status == "repair_unexecuted":
                assert final["error_code"] == "repair_not_executed"
            reports = (await owner.get("/api/v1/reports")).json()
            assert reports["total"] == (1 if verification_status in {"passed", "repair_verified"} else 0)
            assert all(call["dataset_version_id"] == version.id for call in calls)
            if final["status"] == "failed":
                previous_calls = len(calls)
                retry_verified[0] = True
                assert (await owner.post(endpoint + "/retry")).status_code == 200
                assert await run_once(factory, settings, "retry-test")
                assert (await owner.get(endpoint)).json()["status"] == "succeeded"
                assert len(calls) > previous_calls
                assert (await owner.get("/api/v1/reports")).json()["total"] == 1

            if verification_status in {"passed", "repair_verified"}:
                identifier = reports["items"][0]["id"]
                assert (await other.get("/api/v1/reports/" + identifier)).status_code == 404
                content = (await owner.get("/api/v1/reports/" + identifier)).json()["content"]
                assert content["calculation"]["delta"] == "-100.00"
                assert content["validation"]["passed"]
                assert (await owner.get(f"/api/v1/reports/{identifier}/export?format=csv")).status_code == 200
                if verification_status == "passed":
                    from uuid import uuid4
                    reply = await owner.post(endpoint + "/messages", json={
                        "revision": 1, "content": "保留相同口径，再检查一次", "client_id": str(uuid4()),
                    })
                    assert reply.status_code == 200, reply.text
                    assert reply.json()["approved_revision"] is None
                    assert await run_once(factory, settings, "followup")
                    history = next(call["payload"]["conversation"] for call in reversed(calls) if call["role"] == "planner")
                    assert any(item.get("report_id") == identifier for item in history)
                    assert (await owner.post(endpoint + "/approve", json={"revision": 2})).status_code == 200
                    assert await run_once(factory, settings, "followup")
                    after = (await owner.get(endpoint)).json()
                    assert after["status"] == "succeeded"
                    assert after["result"]["report_id"] != identifier
                    assert sum(bool(item.get("report_id")) for item in after["messages"]) == 2
                    assert (await owner.get("/api/v1/reports")).json()["total"] == 2
                    assert (await owner.get(f"/api/v1/reports/{identifier}")).json()["content"] == content
                from app.core.exception_handlers import ApiError

                async def withdrawn(*args, **kwargs):
                    raise ApiError(409, "knowledge_unavailable", "知识已撤回")

                monkeypatch.setattr("app.modules.reports.service.check_analysis_sources", withdrawn)
                assert (await owner.get("/api/v1/reports")).json()["items"][0]["status"] == "invalidated"
                assert (await owner.get(f"/api/v1/reports/{identifier}")).json()["status"] == "invalidated"
                assert (await owner.get(f"/api/v1/reports/{identifier}/export?format=csv")).status_code == 409

    asyncio.run(scenario())
