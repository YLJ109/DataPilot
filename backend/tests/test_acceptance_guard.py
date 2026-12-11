"""授权文件跨进程互斥；全部使用临时计数与内存假响应，不调用供应商。"""

import asyncio
import json
import subprocess
import sys
import time

import httpx2
import pytest

from scripts.acceptance import ProviderGuard, is_infrastructure_failure, run_jobs


def guard_file(tmp_path):
    path = tmp_path / "authorization.json"
    path.write_text(
        json.dumps(
            {
                "calls": {"chat": 261, "embedding": 108},
                "authorization": {
                    "cumulative_chat_limit": 838,
                    "cumulative_embedding_limit": 209,
                },
                "requests": [],
            }
        ),
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize("forced", [False, True])
def test_guard_refuses_other_process_and_releases_on_exit(tmp_path, forced):
    path = guard_file(tmp_path)
    child = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "from pathlib import Path; import sys; from scripts.acceptance import ProviderGuard; g=ProviderGuard(Path(sys.argv[1]),'provider.invalid'); print('locked',flush=True); sys.stdin.readline(); g.close()",
            str(path),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout.readline().strip() == "locked"
        with pytest.raises(RuntimeError, match="ACCEPTANCE_GUARD_IN_USE"):
            ProviderGuard(path, "provider.invalid")
        if forced:
            child.kill()
        else:
            child.communicate("release\n", timeout=20)
        child.wait(timeout=20)
        # Windows终止进程后，内核释放文件句柄可能略晚于wait返回。
        deadline = time.monotonic() + 3
        while True:
            try:
                guard = ProviderGuard(path, "provider.invalid")
                break
            except RuntimeError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)
        try:
            assert guard.state["calls"] == {"chat": 261, "embedding": 108}
        finally:
            guard.close()
    finally:
        if child.poll() is None:
            child.kill()
        child.communicate(timeout=20)


def test_guard_preserves_counter_on_failed_send_and_reload(tmp_path):
    path = guard_file(tmp_path)

    async def scenario():
        guard = ProviderGuard(path, "provider.invalid")

        async def failed(*args, **kwargs):
            raise RuntimeError("synthetic-send-failure")

        try:
            with pytest.raises(RuntimeError, match="synthetic-send-failure"):
                await guard.wrap(failed)(
                    None,
                    httpx2.Request("POST", "https://provider.invalid/chat/completions"),
                )
        finally:
            guard.close()

    asyncio.run(scenario())
    guard = ProviderGuard(path, "provider.invalid")
    try:
        assert guard.state["calls"] == {"chat": 262, "embedding": 108}
        assert guard.state["requests"][-1]["error_type"] == "RuntimeError"
    finally:
        guard.close()


def test_guard_releases_lock_when_authorization_file_is_invalid(tmp_path):
    path = guard_file(tmp_path)
    path.write_text("invalid", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        ProviderGuard(path, "provider.invalid")
    path.write_text('{"calls": {"chat": 261}}', encoding="utf-8")
    guard = ProviderGuard(path, "provider.invalid")
    guard.close()


def test_closed_guard_cannot_send_with_stale_counters(tmp_path):
    guard = ProviderGuard(guard_file(tmp_path), "provider.invalid")
    guard.close()

    async def unexpected(*args, **kwargs):
        pytest.fail("closed guard must not reach transport")

    async def scenario():
        with pytest.raises(RuntimeError, match="ACCEPTANCE_GUARD_CLOSED"):
            await guard.wrap(unexpected)(
                None,
                httpx2.Request("POST", "https://provider.invalid/chat/completions"),
            )

    asyncio.run(scenario())


def test_inflight_send_cannot_overwrite_new_guard_after_close(tmp_path):
    path = guard_file(tmp_path)

    async def scenario():
        old = ProviderGuard(path, "provider.invalid")
        started, finish = asyncio.Event(), asyncio.Event()

        async def blocked(*args, **kwargs):
            started.set()
            await finish.wait()
            return httpx2.Response(200, json={"usage": {}})

        request = httpx2.Request("POST", "https://provider.invalid/chat/completions")
        pending = asyncio.create_task(old.wrap(blocked)(None, request))
        await started.wait()
        old.close()
        current = ProviderGuard(path, "provider.invalid")

        async def immediate(*args, **kwargs):
            return httpx2.Response(200, json={"usage": {}})

        try:
            await current.wrap(immediate)(None, request)
            assert current.state["calls"]["chat"] == 263
            finish.set()
            await pending
            persisted = json.loads(path.read_text(encoding="utf-8"))
            assert persisted["calls"]["chat"] == 263
            assert [entry["number"] for entry in persisted["requests"]] == [262, 263]
        finally:
            finish.set()
            await pending
            current.close()

    asyncio.run(scenario())


def test_job_failure_awaits_other_jobs_cleanup_before_guard_release(tmp_path):
    guard = ProviderGuard(guard_file(tmp_path), "provider.invalid")

    async def scenario():
        started, cleaned = asyncio.Event(), asyncio.Event()

        async def blocked():
            try:
                started.set()
                await asyncio.Event().wait()
            finally:
                await asyncio.sleep(0)
                assert guard._locked
                cleaned.set()

        async def failure():
            await started.wait()
            raise RuntimeError("synthetic-job-failure")

        try:
            with pytest.raises(RuntimeError, match="synthetic-job-failure"):
                await run_jobs([blocked(), failure()])
            assert cleaned.is_set()
        finally:
            guard.close()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "code,expected",
    [
        ("model_timeout", True),
        ("model_unavailable", True),
        ("calculation_failed", False),
        ("verification_failed", False),
        ("task_failed", False),
        (None, False),
    ],
)
def test_infrastructure_retry_requires_explicit_infrastructure_code(code, expected):
    assert is_infrastructure_failure(code) is expected
