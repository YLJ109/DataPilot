import asyncio
import csv
import io
import os
from uuid import uuid4

import httpx
import pytest
from task_support import CSV, PLAN

import executor


def test_execution_service_requires_strong_service_identity(monkeypatch):
    monkeypatch.setenv("EXECUTION_TOKEN", "x" * 32)

    async def scenario():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=executor.app), base_url="http://executor"
        ) as client:
            assert (await client.post("/executions/test", json={})).status_code == 403

    asyncio.run(scenario())


@pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_SANDBOX") != "1",
    reason="需要显式启用真实 Docker 测试",
)
def test_real_container_execution_isolation_idempotency_and_cleanup(
    tmp_path, monkeypatch
):
    token = uuid4().hex
    monkeypatch.setenv("EXECUTION_TOKEN", token)
    monkeypatch.setenv("EXECUTION_RESULTS_DIR", str(tmp_path))

    async def scenario():
        executor.slots = asyncio.Semaphore(2)
        executor.locks.clear()
        executor.launch_locks.clear()
        transport = httpx.ASGITransport(app=executor.app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://executor",
            headers={"Authorization": "Bearer " + token},
            timeout=90,
        ) as client:
            identifier = uuid4().hex + "-r1"
            payload = {"rows": list(csv.DictReader(io.StringIO(CSV))), "plan": PLAN}
            first = await client.post("/executions/" + identifier, json=payload)
            assert first.status_code == 200, first.text
            assert first.json()["result"]["delta"] == "-100.00"
            helper_code = (
                "import json,sys,runpy\n"
                "data=json.load(sys.stdin)\n"
                "calculate=runpy.run_path('/app/calculator.py')['calculate']\n"
                "print(json.dumps({'result':calculate(data['rows'],data['plan'])}))\n"
            )
            changed_rows = [dict(row) for row in payload["rows"]]
            changed_rows[0]["金额"] = "150.00"
            reused = await client.post(
                "/executions/" + uuid4().hex,
                json={"rows": changed_rows, "plan": PLAN, "code": helper_code},
            )
            assert reused.status_code == 200, reused.text
            assert reused.json()["result"]["baseline_total"] == "350.00"
            from app.modules.validation.checks import independent_check

            assert independent_check(changed_rows, PLAN, reused.json()["result"])["passed"]
            assert (
                await client.post("/executions/" + identifier, json=payload)
            ).json() == first.json()
            conflict = await client.post(
                "/executions/" + identifier, json={**payload, "rows": []}
            )
            assert conflict.status_code == 409
            code = """import json, os, socket
root_readonly = False
try:
    open('/forbidden', 'w').write('x')
except OSError:
    root_readonly = True
network_blocked = False
try:
    socket.create_connection(('1.1.1.1', 443), timeout=1)
except OSError:
    network_blocked = True
print(json.dumps({'result': {'uid': os.getuid(), 'root_readonly': root_readonly, 'network_blocked': network_blocked, 'secret_present': 'EXECUTION_TOKEN' in os.environ}}))
"""
            inspected = await client.post(
                "/executions/" + uuid4().hex, json={**payload, "code": code}
            )
            assert inspected.status_code == 200, inspected.text
            result = inspected.json()["result"]
            assert result == {
                "uid": 65532,
                "root_readonly": True,
                "network_blocked": True,
                "secret_present": False,
            }
            cancelled = uuid4().hex
            assert (await client.delete("/tasks/" + cancelled)).status_code == 200
            assert (
                await client.post("/executions/" + cancelled + "-r1", json=payload)
            ).status_code == 409
            flooded = await client.post(
                "/executions/" + uuid4().hex,
                json={**payload, "code": "print('x' * 2000000)"},
            )
            assert flooded.status_code == 503
            assert not executor.active
            running_id = uuid4().hex + "-r1"
            running = asyncio.create_task(
                client.post(
                    "/executions/" + running_id,
                    json={**payload, "code": "import time; time.sleep(50)"},
                )
            )
            async with asyncio.timeout(20):
                while running_id not in executor.active:
                    await asyncio.sleep(0.05)
            stopped = await client.delete("/tasks/" + running_id.split("-", 1)[0])
            assert stopped.status_code == 200
            await asyncio.wait_for(running, 15)
            assert running_id not in executor.active
            assert (
                await client.post("/executions/" + running_id, json=payload)
            ).status_code == 409
            task_id = uuid4().hex
            assert (await client.put(f"/tasks/{task_id}/leases/1")).status_code == 200
            old_id = task_id + "-r1-f1"
            old = asyncio.create_task(
                client.post(
                    "/executions/" + old_id,
                    json={**payload, "code": "import time; time.sleep(50)"},
                )
            )
            async with asyncio.timeout(20):
                while old_id not in executor.active:
                    await asyncio.sleep(0.05)
            assert (await client.put(f"/tasks/{task_id}/leases/2")).status_code == 200
            await asyncio.wait_for(old, 15)
            assert (
                await client.post("/executions/" + old_id, json=payload)
            ).status_code == 409
            assert (await client.put(f"/tasks/{task_id}/leases/1")).status_code == 409
            replacement = await client.post(
                "/executions/" + task_id + "-r1-f2", json=payload
            )
            assert replacement.status_code == 200, replacement.text

    asyncio.run(scenario())
