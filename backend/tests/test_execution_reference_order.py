"""真实隔离数据库管线；执行与角色受控，无供应商调用。"""

import asyncio
import os
from copy import deepcopy
from decimal import Decimal

import pytest
from task_support import PLAN, harness, new_task

from app.modules.execution.calculator import calculate
from app.modules.tasks import pipeline
from app.modules.tasks.worker import run_once
from app.modules.validation.checks import render_claims

pytestmark = pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="真实隔离PG"
)


@pytest.mark.parametrize("mode", ["normal", "sorted", "tampered"])
def test_code_execution_uses_authoritative_reference_order(tmp_path, monkeypatch, mode):
    observations = []
    leases = []

    async def claim_lease(settings, task_id, fencing):
        # 受控执行器也要在首次计算前取得当前任务的租约。
        assert fencing > 0
        leases.append((task_id, fencing))

    async def execute(settings, identifier, rows, plan, code=None):
        assert len(leases) == 1
        task_id, fencing = leases[0]
        assert identifier.startswith(f"{task_id}-r1-f{fencing}")
        result = calculate(rows, plan)
        if code == "sorted":
            result["groups"].sort(key=lambda item: abs(Decimal(item["delta"])), reverse=True)
        elif code == "tampered":
            result["groups"][0]["delta"] = "999999.00"
        return result

    async def role(*args, **kwargs):
        payload = kwargs["payload"]
        output = {"model": "controlled-test", "tool_calls": []}
        if kwargs["role"] == "planner":
            output["data"] = {
                "status": "ready", "plan": PLAN, "questions": [], "conflicts": []
            }
        elif kwargs["role"] == "analyst":
            execution = await kwargs["execute_code"](mode)
            if mode == "tampered":
                assert "error" in execution and "verified" not in execution
                assert execution["checks"]["passed"] is False
                assert "calculation" not in execution
                execution = await kwargs["execute_code"]("normal")
            assert execution["verified"] is True
            assert execution["calculation"] == payload["calculation"]
            # 验证排序后的候选没有变成后续结论引用的数据源。
            canonical = payload["calculation"]
            assert canonical["groups"][0]["name"] != canonical["groups"][1]["name"]
            claim = {
                "text": "{{groups.0.name}}变化{{groups.0.delta}}",
                "kind": "observation",
                "result_refs": ["groups.0.name", "groups.0.delta"],
                "evidence_ids": [],
            }
            data = {"title": "统一结果引用回归", "claims": [claim]}
            observations.append(render_claims(deepcopy(data), execution["calculation"]))
            output["data"] = data
            output["tool_calls"] = [{"tool": "execute_analysis", "result": execution}]
        else:
            assert render_claims(payload["candidate"], payload["calculation"]) == observations[-1]
            output["data"] = {"status": "passed", "issues": []}
        return output

    monkeypatch.setattr(pipeline, "claim_execution_lease", claim_lease)
    monkeypatch.setattr(pipeline, "execute", execute)
    monkeypatch.setattr(pipeline, "run_role", role)

    async def scenario():
        async with harness(tmp_path) as (owner, _, factory, settings, dataset, version):
            task = await new_task(owner, dataset, version)
            endpoint = "/api/v1/tasks/" + task["id"]
            assert await run_once(factory, settings, "reference-order-test")
            response = await owner.post(endpoint + "/approve", json={"revision": 1})
            assert response.status_code == 200, response.text
            assert await run_once(factory, settings, "reference-order-test")
            final = (await owner.get(endpoint)).json()
            assert final["status"] == "succeeded", final
            assert len(leases) == 1 and leases[0][0] == task["id"].replace("-", "")
            assert len(observations) == 1
            assert (await owner.get("/api/v1/reports")).json()["total"] == 1

    asyncio.run(scenario())
