"""执行器自有容器的超时回收；不依赖分析 worker 存活。"""

import asyncio
import json
import logging
import re
from datetime import UTC, datetime

logger = logging.getLogger(__name__)


async def docker_output(*arguments):
    process = await asyncio.create_subprocess_exec(
        "docker",
        *arguments,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        output, _ = await asyncio.wait_for(process.communicate(), 15)
    except BaseException:
        if process.returncode is None:
            process.kill()
            await process.wait()
        raise
    if process.returncode:
        raise RuntimeError("无法查询 Docker 执行状态")
    return output


async def reap_expired(remove, *, max_age_seconds=180, now=None):
    """绝对寿命大于执行硬超时，进程崩溃与取消失败均可恢复清理。"""
    now = now or datetime.now(UTC)
    identifiers = (
        (
            await docker_output(
                "ps",
                "-aq",
                "--filter",
                "label=datapilot.task",
            )
        )
        .decode()
        .split()
    )
    removed = 0
    for identifier in identifiers:
        records = json.loads(await docker_output("inspect", identifier))
        for record in records:
            labels = record.get("Config", {}).get("Labels") or {}
            name = record.get("Name", "").removeprefix("/")
            task = labels.get("datapilot.task", "")
            if (
                labels.get("datapilot.executor") not in {None, "datapilot"}
                or not re.fullmatch(r"[0-9a-f]{32}", task)
                or not re.fullmatch(
                    r"datapilot-exec-" + task + r"-r\d+(?:-f\d+)?(?:-c[0-9a-f]+)?", name
                )
            ):
                continue
            created = datetime.fromisoformat(record["Created"].replace("Z", "+00:00"))
            if (now - created).total_seconds() >= max_age_seconds:
                # 用不可复用的容器 ID，避免同名容器在检查后被新执行替换。
                await remove(record["Id"])
                removed += 1
    return removed


async def cleanup_loop(remove, state, *, interval=30):
    while True:
        try:
            state["removed"] += await reap_expired(remove)
            state["last_success"] = datetime.now(UTC).isoformat()
            state["error"] = False
        except asyncio.CancelledError:
            raise
        except Exception:
            state["error"] = True
            logger.warning("执行器定期清理失败", exc_info=False)
        await asyncio.sleep(interval)
