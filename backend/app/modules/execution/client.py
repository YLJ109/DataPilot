import asyncio

import httpx

from app.core.config import Settings
from app.modules.tasks.errors import StepFailed


async def execute(
    settings: Settings,
    execution_id: str,
    rows: list[dict],
    plan: dict,
    code: str | None = None,
) -> dict:
    if settings.execution_token is None:
        raise StepFailed("execution_not_configured", "尚未配置独立执行服务")
    headers = {"Authorization": "Bearer " + settings.execution_token.get_secret_value()}
    async with httpx.AsyncClient(
        base_url=settings.execution_url,
        headers=headers,
        timeout=settings.analysis_timeout_seconds,
        trust_env=False,
    ) as client:
        try:
            response = await client.post(
                "/executions/" + execution_id,
                json={"rows": rows, "plan": plan, "code": code},
            )
            response.raise_for_status()
            body = response.json()
            if body.get("error"):
                raise StepFailed("calculation_failed", str(body["error"])[:500])
            return body["result"]
        except asyncio.CancelledError:
            # 取消返回前必须确认执行器已清理容器。
            stop = await asyncio.shield(client.delete("/executions/" + execution_id))
            stop.raise_for_status()
            raise
        except httpx.HTTPError:
            raise StepFailed(
                "execution_unavailable", "执行服务不可用，任务未发布报告"
            ) from None


async def stop_task_executions(settings: Settings, task_id: str):
    if settings.execution_token is None:
        raise StepFailed("cleanup_unavailable", "执行服务未配置，无法确认清理")
    async with httpx.AsyncClient(
        base_url=settings.execution_url,
        timeout=40,
        trust_env=False,
        headers={
            "Authorization": "Bearer " + settings.execution_token.get_secret_value()
        },
    ) as client:
        response = await client.delete("/tasks/" + task_id)
        response.raise_for_status()


async def claim_execution_lease(settings: Settings, task_id: str, fencing: int):
    if settings.execution_token is None:
        raise StepFailed("execution_not_configured", "尚未配置独立执行服务")
    try:
        async with httpx.AsyncClient(
            base_url=settings.execution_url,
            timeout=40,
            trust_env=False,
            headers={
                "Authorization": "Bearer " + settings.execution_token.get_secret_value()
            },
        ) as client:
            response = await client.put(f"/tasks/{task_id}/leases/{fencing}")
            response.raise_for_status()
    except httpx.HTTPError:
        raise StepFailed(
            "execution_lease_failed", "无法确认原执行已停止，暂不接管分析"
        ) from None
