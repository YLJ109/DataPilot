"""任务账本复用持久事件；调用前预留，返回后按供应商用量幂等对账。"""

from decimal import ROUND_CEILING, Decimal
from uuid import uuid4

from sqlalchemy import select

from app.modules.tasks.errors import StepFailed
from app.modules.tasks.models import TaskEvent


def priced(settings, *, embeddings=False):
    return (
        settings.embedding_input_price is not None
        if embeddings
        else settings.chat_input_price is not None
        and settings.chat_output_price is not None
    )


def amount(input_tokens, output_tokens, input_price, output_price):
    # 使用百万分之一分保存，汇总后才向上取整为分。
    return int(
        (
            Decimal(input_tokens) * Decimal(input_price) * 100
            + Decimal(output_tokens) * Decimal(output_price) * 100
        ).to_integral_value(rounding=ROUND_CEILING)
    )


async def ledger(session, task_id):
    events = list(
        await session.scalars(
            select(TaskEvent)
            .where(
                TaskEvent.task_id == task_id,
                TaskEvent.type.in_(("cost_reserved", "cost_settled")),
            )
            .order_by(TaskEvent.id)
        )
    )
    reservations, settlements = {}, {}
    for event in events:
        target = reservations if event.type == "cost_reserved" else settlements
        target[event.payload["reservation_id"]] = event.payload
    held = sum(
        settlements.get(key, {}).get("amount_units", item["amount_units"])
        for key, item in reservations.items()
    )
    known = sum(item["amount_units"] for item in settlements.values())
    return reservations, settlements, held, known


async def reserve(
    session, task, settings, *, role, revision, embeddings=False, input_tokens=None
):
    from app.modules.tasks.repository import insert_event

    configured = priced(settings, embeddings=embeddings)
    if task.budget_cents and not configured:
        raise StepFailed("pricing_unavailable", "金额预算所需模型价格未配置")
    reservations, settlements, held, _ = await ledger(session, task.id)
    if task.budget_cents and task.model_call_count > sum(
        not item.get("embedding") for item in reservations.values()
    ):
        raise StepFailed("cost_unknown", "已有调用缺少费用记录，不能启用金额预算")
    if task.budget_cents and any(
        not item.get("priced", True) for item in reservations.values()
    ):
        raise StepFailed("cost_unknown", "已有调用价格未知，不能继续金额预算任务")
    input_price = (
        settings.embedding_input_price if embeddings else settings.chat_input_price
    ) or Decimal(0)
    output_price = (
        Decimal(0) if embeddings else settings.chat_output_price
    ) or Decimal(0)
    maximum = amount(
        input_tokens or settings.model_max_input_tokens,
        0 if embeddings else settings.model_max_output_tokens,
        input_price,
        output_price,
    )
    if task.budget_cents and held + maximum > task.budget_cents * 1_000_000:
        raise StepFailed("cost_budget_exceeded", "任务剩余金额不足以预留下一次调用")
    identifier = uuid4().hex
    await insert_event(
        session,
        task.id,
        "cost_reserved",
        {
            "reservation_id": identifier,
            "amount_units": maximum,
            "input_price": str(input_price),
            "output_price": str(output_price),
            "model": settings.bailian_embedding_model
            if embeddings
            else settings.bailian_chat_model,
            "embedding": embeddings,
            "role": role,
            "revision": revision,
            "priced": configured,
        },
    )
    return identifier


async def settle(session, task_id, identifier, usage, model):
    from app.modules.tasks.repository import insert_event

    if not identifier:
        return
    reservations, settlements, _, _ = await ledger(session, task_id)
    if identifier in settlements:
        return
    entry = reservations.get(identifier)
    if (
        not entry
        or not entry.get("priced", True)
        or not isinstance(usage, dict)
        or model != entry["model"]
    ):
        return  # 供应商用量/模型不明确，保留预留；不能记作零费用。
    inputs, outputs = usage.get("input_tokens"), usage.get("output_tokens")
    if any(type(value) is not int or value < 0 for value in (inputs, outputs)):
        return
    units = amount(inputs, outputs, entry["input_price"], entry["output_price"])
    await insert_event(
        session,
        task_id,
        "cost_settled",
        {
            "reservation_id": identifier,
            "amount_units": units,
            "input_tokens": inputs,
            "output_tokens": outputs,
            "cached_input_tokens": (usage.get("input_token_details") or {}).get(
                "cache_read"
            ),
            "exceeded_reservation": units > entry["amount_units"],
        },
    )


async def summarize_cost(session, task_id, model_calls):
    reservations, settlements, held, known = await ledger(session, task_id)
    complete = (
        len(reservations) == len(settlements)
        and sum(not item.get("embedding") for item in reservations.values())
        == model_calls
    )
    return {
        "cost_cents": (known + 999999) // 1_000_000 if complete else None,
        "known_cost_cents": (known + 999999) // 1_000_000,
        "reserved_cost_cents": (held + 999999) // 1_000_000,
        "cost_complete": complete,
        "unsettled_calls": len(reservations) - len(settlements),
        "pricing_basis": "configured_CNY_rates_without_cache_discount",
    }
