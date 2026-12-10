"""独立启动：uvicorn executor:app --host 127.0.0.1 --port 8090。"""

import asyncio
import hashlib
import json
import os
import re
import secrets
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field

from app.modules.agents.contracts import AnalysisPlan
from executor_cleanup import cleanup_loop


@asynccontextmanager
async def lifespan(app):
    state = {"removed": 0, "last_success": None, "error": False}
    app.state.cleanup = state
    job = asyncio.create_task(cleanup_loop(remove, state))
    try:
        yield
    finally:
        job.cancel()
        with suppress(asyncio.CancelledError):
            await job


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
slots = asyncio.Semaphore(2)
locks: dict[str, asyncio.Lock] = {}
active: dict[str, asyncio.subprocess.Process] = {}
launch_locks: dict[str, asyncio.Lock] = {}
MAX_INPUT = 32 * 1024 * 1024
MAX_OUTPUT = 1024 * 1024


def authenticate(authorization: str = Header(default="")):
    expected = os.environ.get("EXECUTION_TOKEN", "")
    if not expected:
        token_file = Path(os.environ.get("EXECUTION_TOKEN_FILE", ".execution-token"))
        if token_file.is_file():
            expected = token_file.read_text(encoding="utf-8").strip()
    if len(expected) < 32 or not secrets.compare_digest(
        authorization, "Bearer " + expected
    ):
        raise HTTPException(403, "执行服务身份验证失败")


class ExecutionRequest(BaseModel):
    rows: list[dict[str, str]] = Field(max_length=100_000)
    plan: AnalysisPlan
    code: str | None = Field(default=None, min_length=1, max_length=12000)


def name_for(identifier):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", identifier):
        raise HTTPException(422, "无效执行标识")
    return "datapilot-exec-" + identifier


async def remove(name):
    process = await asyncio.create_subprocess_exec(
        "docker",
        "rm",
        "-f",
        name,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    await asyncio.wait_for(process.wait(), 15)
    verify = await asyncio.create_subprocess_exec(
        "docker",
        "ps",
        "-a",
        "--filter",
        f"id={name}" if re.fullmatch(r"[0-9a-f]{64}", name) else f"name=^/{name}$",
        "--format",
        "{{.Names}}",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    output, _ = await asyncio.wait_for(verify.communicate(), 15)
    if verify.returncode != 0 or output.strip():
        raise HTTPException(503, "无法确认执行容器已经清理")


def result_root():
    path = Path(os.environ.get("EXECUTION_RESULTS_DIR", "execution-results")).resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


async def bounded_read(stream):
    chunks, size = [], 0
    while block := await stream.read(65_536):
        size += len(block)
        if size > MAX_OUTPUT:
            raise ValueError("执行输出超过限制")
        chunks.append(block)
    return b"".join(chunks)


def is_cancelled(identifier):
    root = result_root()
    task_id = identifier.split("-", 1)[0]
    lease = root / (task_id + ".lease")
    if lease.exists():
        match = re.fullmatch(r"[0-9a-f]{32}-r\d+-f(\d+)(?:-c[0-9a-f]+)?", identifier)
        if not match or int(match[1]) < int(lease.read_text()):
            return True
    return (root / (identifier + ".cancelled")).exists() or (
        root / (identifier.split("-", 1)[0] + ".task-cancelled")
    ).exists()


async def launch(identifier, name, image, data):
    task_id = identifier.split("-", 1)[0]
    async with launch_locks.setdefault(task_id, asyncio.Lock()):
        try:
            if is_cancelled(identifier):
                raise HTTPException(409, "执行已取消或租约已失效")
            process = await asyncio.create_subprocess_exec(
                "docker",
                "create",
                "--name",
                name,
                "-i",
                "--network=none",
                "--read-only",
                "--user=65532:65532",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                "--memory=256m",
                "--memory-swap=256m",
                "--cpus=1",
                "--pids-limit=32",
                "--tmpfs=/tmp:rw,noexec,nosuid,size=16m",
                "--log-driver=none",
                "--label",
                "datapilot.task=" + identifier.split("-", 1)[0],
                "--label",
                "datapilot.executor=datapilot",
                *(["--entrypoint=python"] if data.code else []),
                image,
                *(["-I", "-c", data.code] if data.code else []),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            output, _ = await process.communicate()
            if process.returncode != 0:
                raise HTTPException(503, "无法创建执行容器")
            if is_cancelled(identifier):
                raise HTTPException(409, "执行已取消")
            return await asyncio.create_subprocess_exec(
                "docker",
                "start",
                "-ai",
                name,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except BaseException:
            await asyncio.shield(remove(name))
            raise


@app.post("/executions/{identifier}", dependencies=[Depends(authenticate)])
async def run(identifier: str, request: Request):
    name = name_for(identifier)
    raw = bytearray()
    async for block in request.stream():
        raw.extend(block)
        if len(raw) > MAX_INPUT:
            raise HTTPException(413, "执行输入超过限制")
    try:
        data = ExecutionRequest.model_validate_json(raw)
    except ValueError:
        raise HTTPException(422, "执行参数无效") from None
    payload = data.model_dump_json().encode()
    fingerprint = hashlib.sha256(payload).hexdigest()
    cache = result_root()
    path = cache / (identifier + ".json")
    lock = locks.setdefault(identifier, asyncio.Lock())
    async with lock, slots:
        if is_cancelled(identifier):
            raise HTTPException(409, "执行已取消")
        if path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
            if saved["fingerprint"] != fingerprint:
                raise HTTPException(409, "执行标识已绑定不同输入")
            return saved["response"]
        saved_files = list(cache.glob("*.json"))
        if (
            len(saved_files) >= 10000
            or sum(item.stat().st_size for item in saved_files) >= 1024 * 1024 * 1024
        ):
            raise HTTPException(507, "执行结果存储配额已用完")
        # 相同幂等执行标识的遗留容器必须先被回收。
        await remove(name)
        image = os.environ.get("EXECUTION_IMAGE", "datapilot-sandbox:local")
        process = await launch(identifier, name, image, data)
        active[identifier] = process

        async def write():
            process.stdin.write(payload)
            await process.stdin.drain()
            process.stdin.close()

        jobs = [
            asyncio.create_task(write()),
            asyncio.create_task(bounded_read(process.stdout)),
            asyncio.create_task(bounded_read(process.stderr)),
        ]
        try:
            async with asyncio.timeout(60):
                _, stdout, stderr = await asyncio.gather(*jobs)
                code = await process.wait()
            body = (
                json.loads(stdout)
                if code in {0, 2}
                else {
                    "error": stderr[-2000:].decode("utf-8", errors="replace")
                    or f"执行进程退出：{code}"
                }
            )
            temporary = path.with_suffix(".tmp")
            temporary.write_text(
                json.dumps({"fingerprint": fingerprint, "response": body}),
                encoding="utf-8",
            )
            temporary.replace(path)
            return body
        except TimeoutError, ValueError, BrokenPipeError:
            raise HTTPException(503, "受控执行超时或输出无效") from None
        finally:
            try:
                await asyncio.shield(remove(name))
            finally:
                for job in jobs:
                    job.cancel()
                await asyncio.gather(*jobs, return_exceptions=True)
                if process.stdin:
                    process.stdin.close()
                try:
                    await asyncio.wait_for(process.communicate(), 10)
                except TimeoutError, BrokenPipeError, ConnectionResetError:
                    if process.returncode is None:
                        process.kill()
                    await process.wait()
                active.pop(identifier, None)


@app.delete("/executions/{identifier}", dependencies=[Depends(authenticate)])
async def stop(identifier: str):
    name_for(identifier)
    (result_root() / (identifier + ".cancelled")).touch()
    async with launch_locks.setdefault(identifier.split("-", 1)[0], asyncio.Lock()):
        await remove(name_for(identifier))
    return {"stopped": True}


@app.get("/health", dependencies=[Depends(authenticate)])
async def health():
    state = getattr(app.state, "cleanup", {})
    if not state.get("last_success") or state.get("error"):
        raise HTTPException(503, "执行器清理或 Docker 检查尚未就绪")
    return {"status": "ready", "active": len(active), "cleanup": state}


async def task_containers(task_id):
    process = await asyncio.create_subprocess_exec(
        "docker",
        "ps",
        "-a",
        "--filter",
        "label=datapilot.task=" + task_id,
        "--format",
        "{{.Names}}",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    output, _ = await asyncio.wait_for(process.communicate(), 15)
    if process.returncode != 0:
        raise HTTPException(503, "无法查询执行容器")
    return [
        name
        for name in output.decode().splitlines()
        if name.startswith("datapilot-exec-" + task_id)
    ]


@app.put("/tasks/{task_id}/leases/{fencing}", dependencies=[Depends(authenticate)])
async def claim_lease(task_id: str, fencing: int):
    if not re.fullmatch(r"[0-9a-f]{32}", task_id) or fencing < 1:
        raise HTTPException(422, "执行租约参数无效")
    async with launch_locks.setdefault(task_id, asyncio.Lock()):
        lease = result_root() / (task_id + ".lease")
        previous = int(lease.read_text()) if lease.exists() else 0
        if fencing < previous:
            raise HTTPException(409, "执行租约已被接管")
        temporary = lease.with_suffix(".lease.tmp")
        temporary.write_text(str(fencing))
        temporary.replace(lease)
        for name in await task_containers(task_id):
            match = re.search(r"-f(\d+)(?:-c[0-9a-f]+)?$", name)
            if not match or int(match[1]) < fencing:
                await remove(name)
    return {"fencing_token": fencing}


@app.delete("/tasks/{task_id}", dependencies=[Depends(authenticate)])
async def stop_task(task_id: str):
    if not re.fullmatch(r"[0-9a-f]{32}", task_id):
        raise HTTPException(422, "任务标识无效")
    (result_root() / (task_id + ".task-cancelled")).touch()
    async with launch_locks.setdefault(task_id, asyncio.Lock()):
        for name in await task_containers(task_id):
            await remove(name)
    return {"stopped": True}
