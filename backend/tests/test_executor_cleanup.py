import asyncio
import json
import os
import subprocess
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from executor_cleanup import reap_expired


def test_reaper_only_removes_expired_owned_container_by_id(monkeypatch):
    now = datetime.now(UTC)
    records = {}
    task = "a" * 32
    for key, age, owner, name in (
        ("old", 181, "datapilot", f"/datapilot-exec-{task}-r1-f1"),
        ("running", 40, "datapilot", f"/datapilot-exec-{task}-r1-f2"),
        ("foreign", 999, "other", f"/datapilot-exec-{task}-r1-f1"),
        ("bad_name", 999, "datapilot", "/postgres"),
        ("legacy", 181, None, f"/datapilot-exec-{task}-r1"),
    ):
        records[key] = {
            "Id": key,
            "Name": name,
            "Created": (now - timedelta(seconds=age)).isoformat(),
            "Config": {"Labels": {"datapilot.executor": owner, "datapilot.task": task}},
        }

    async def output(*args):
        if args[0] == "ps":
            assert "label=datapilot.task" in args
            return " ".join(records).encode()
        return json.dumps([records[args[1]]]).encode()

    removed = []

    async def remove(identifier):
        removed.append(identifier)

    monkeypatch.setattr("executor_cleanup.docker_output", output)
    assert asyncio.run(reap_expired(remove, now=now)) == 2
    assert removed == ["old", "legacy"]


@pytest.mark.skipif(os.getenv("DATAPILOT_TEST_SANDBOX") != "1", reason="真实Docker需显式启用")
def test_real_crashed_executor_container_can_be_reaped(monkeypatch):
    import executor
    import executor_cleanup

    task = uuid4().hex
    name = f"datapilot-exec-{task}-r1-f1"
    identifier = subprocess.check_output([
        "docker", "create", "--name", name, "--label", "datapilot.task=" + task,
        "--label", "datapilot.executor=datapilot", "datapilot-sandbox:local",
    ], text=True).strip()
    original = executor_cleanup.docker_output

    async def only_fixture(*arguments):
        if arguments[0] == "ps":
            return identifier.encode()
        return await original(*arguments)

    monkeypatch.setattr(executor_cleanup, "docker_output", only_fixture)
    try:
        assert asyncio.run(reap_expired(executor.remove, max_age_seconds=0)) == 1
        remaining = subprocess.check_output([
            "docker", "ps", "-aq", "--filter", "id=" + identifier,
        ], text=True)
        assert not remaining.strip()
    finally:
        subprocess.run(["docker", "rm", "-f", identifier], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=False)
