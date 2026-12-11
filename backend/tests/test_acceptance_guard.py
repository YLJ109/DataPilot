"""授权文件跨进程互斥；全部使用临时计数与内存假响应，不调用供应商。"""

import asyncio
import json
import subprocess
import sys
import time

import httpx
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


@pytest.mark.parametrize("usage", [{"total_tokens": 12}, None])
def test_stream_response_preserves_usage_counter_without_saving_content(tmp_path, usage):
    path = guard_file(tmp_path)

    async def scenario():
        guard = ProviderGuard(path, "provider.invalid")
        payload = 'data: {"choices":[{"delta":{"content":"private synthetic content"}}]}\n\n'
        payload += "data: " + json.dumps({"choices": [], "usage": usage}) + "\n\ndata: [DONE]\n\n"

        async def response(*args, **kwargs):
            return httpx2.Response(200, text=payload, headers={"content-type": "text/event-stream; charset=utf-8"})

        try:
            result = await guard.wrap(response)(None, httpx2.Request("POST", "https://provider.invalid/chat/completions"))
            assert result.text == payload
            assert guard.state["calls"]["chat"] == 262
            assert guard.state["requests"][-1]["usage"] == usage
            assert "private synthetic content" not in path.read_text("utf-8")
        finally:
            guard.close()

    asyncio.run(scenario())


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

class BlockingSSE(httpx2.AsyncByteStream, httpx.AsyncByteStream):
    def __init__(self, chunks):
        self.chunks = chunks
        self.waiting = asyncio.Event()
        self.closed = False

    async def __aiter__(self):
        for chunk in self.chunks:
            yield chunk
        self.waiting.set()
        await asyncio.Event().wait()

    async def aclose(self):
        self.closed = True


@pytest.mark.parametrize("http", [httpx, httpx2])
def test_guard_stream_delivers_done_without_waiting_for_eof(tmp_path, http):
    path = guard_file(tmp_path)

    async def scenario():
        guard = ProviderGuard(path, "provider.invalid")
        payload = ('data: {"choices":[{"delta":{"content":"私密正文"}}]}\r\n\r\n'
                   'data: {"usage":{"total_tokens":17}}\n\ndata: [DONE]\n\n').encode()
        # Split both UTF8 codepoints and SSE field/JSON boundaries.
        source = BlockingSSE([payload[index:index + 2] for index in range(0, len(payload), 2)])

        async def response(*args, **kwargs):
            return http.Response(200, stream=source, headers={"content-type": "text/event-stream"})

        try:
            result = await asyncio.wait_for(guard.wrap(response)(None, http.Request("POST", "https://provider.invalid/chat/completions"), stream=True), 1)
            async def consume():
                lines = []
                async for line in result.aiter_lines():
                    lines.append(line)
                    if line == "data: [DONE]":
                        break
                await result.aclose()
                return lines
            lines = await asyncio.wait_for(consume(), 1)
            assert any("私密正文" in line for line in lines)
            assert not source.waiting.is_set()
            assert source.closed
            state = json.loads(path.read_text("utf-8"))
            assert state["requests"][-1]["usage"] == {"total_tokens": 17}
            assert "error_type" not in state["requests"][-1]
            assert "私密正文" not in path.read_text("utf-8")
        finally:
            guard.close()

    asyncio.run(scenario())


def test_guard_stream_cancellation_and_closed_guard_never_overwrite(tmp_path):
    path = guard_file(tmp_path)

    async def scenario():
        old = ProviderGuard(path, "provider.invalid")
        source = BlockingSSE([b'data: {"usage":{"total_tokens":4}}\n\n'])
        async def response(*args, **kwargs):
            return httpx2.Response(200, stream=source, headers={"content-type": "text/event-stream"})
        request = httpx2.Request("POST", "https://provider.invalid/chat/completions")
        result = await old.wrap(response)(None, request, stream=True)
        async def consume():
            async for _ in result.aiter_bytes():
                pass
        job = asyncio.create_task(consume())
        await source.waiting.wait()
        job.cancel()
        with pytest.raises(asyncio.CancelledError):
            await job
        assert old.state["requests"][-1]["error_type"] == "CancelledError"
        old.close()
        current = ProviderGuard(path, "provider.invalid")
        try:
            async def immediate(*args, **kwargs):
                return httpx2.Response(200, json={"usage": {}})
            await current.wrap(immediate)(None, request)
            await result.aclose()
            assert json.loads(path.read_text("utf-8"))["calls"]["chat"] == 263
        finally:
            current.close()
    asyncio.run(scenario())


def test_sse_parser_bounds_oversized_events_and_recovers():
    from scripts.acceptance import _SSEUsage
    found = []
    parser = _SSEUsage(found.append)
    for _ in range(80):
        parser.feed(b"x" * 1024)
        assert len(parser.line) <= parser.limit
    parser.feed(b'\n\ndata: {"usage":{"total_tokens":9}}\n\n')
    assert found == [{"total_tokens": 9}]


def test_actual_openai_sdk_transport_is_counted_by_acceptance_patch(tmp_path):
    """SDK升级若改换transport库，本测试必须失败，不能静默漏计。"""
    from unittest.mock import patch

    from openai import AsyncOpenAI

    path = guard_file(tmp_path)

    async def scenario():
        guard = ProviderGuard(path, "provider.invalid")
        calls = []

        async def transport(request):
            assert request.url.host == "provider.invalid"
            assert request.url.path == "/v1/chat/completions"
            calls.append(True)
            return httpx2.Response(200, json={
                "id": "synthetic-completion", "object": "chat.completion", "created": 0,
                "model": "synthetic-model", "choices": [{"index": 0, "finish_reason": "stop",
                    "message": {"role": "assistant", "content": "PRIVATE-SDK-RESPONSE"}}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5}})

        try:
            async with httpx2.AsyncClient(transport=httpx2.MockTransport(transport)) as client:
                async with AsyncOpenAI(api_key="synthetic-key", base_url="https://provider.invalid/v1", http_client=client, max_retries=0) as sdk:
                    # 与acceptance.main完全相同的类级send补丁，所有I/O均由内存transport处理。
                    with patch.object(httpx2.AsyncClient, "send", guard.wrap(httpx2.AsyncClient.send)):
                        result = await sdk.chat.completions.create(model="synthetic-model", messages=[{"role": "user", "content": "PRIVATE-SDK-PROMPT"}])
            assert result.choices[0].message.content == "PRIVATE-SDK-RESPONSE"
            assert calls == [True]
            persisted = json.loads(path.read_text("utf-8"))
            assert persisted["calls"] == {"chat": 262, "embedding": 108}
            assert len(persisted["requests"]) == 1
            assert persisted["requests"][0]["usage"] == {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5}
            for private in ("PRIVATE-SDK-RESPONSE", "PRIVATE-SDK-PROMPT", "synthetic-key"):
                assert private not in path.read_text("utf-8")
        finally:
            guard.close()

    asyncio.run(scenario())
