"""公开对话复用任务事件持久化，不保存或展示模型内部推理。"""

from uuid import UUID

from sqlalchemy import select

from app.modules.tasks.models import TaskEvent
from app.modules.tasks.repository import insert_event


async def conversation_messages(session, task):
    rows = await session.scalars(
        select(TaskEvent)
        .where(TaskEvent.task_id == task.id, TaskEvent.type == "chat_message")
        .order_by(TaskEvent.id)
    )
    messages = [
        {**row.payload, "id": row.id, "created_at": row.created_at.isoformat()}
        for row in rows
    ]
    if not messages:
        messages = [
            {
                "id": 0,
                "role": "user",
                "content": task.question,
                "revision": task.plan_revision,
                "created_at": task.created_at.isoformat(),
            }
        ]
    if not any(
        item["role"] != "user" and item["revision"] == task.plan_revision
        for item in messages
    ):
        result = task.result or {}
        content, metadata, role = "", {}, "system"
        if result.get("report_id"):
            from app.modules.reports.service import report_content

            report = await report_content(
                session, task.owner_id, UUID(result["report_id"])
            )
            if report:
                content = "\n".join(
                    item["text"] for item in report["analysis"]["claims"]
                )
                metadata = {"report_id": result["report_id"]}
                role = "assistant"
        elif task.status == "awaiting_input":
            content = "\n".join(
                [
                    *("口径冲突：" + item for item in result.get("conflicts", [])),
                    *result.get("questions", []),
                ]
            )
            role = "assistant"
        elif task.status == "awaiting_approval" and task.plan:
            content, metadata = (
                "分析计划已生成，请核对并确认执行。",
                {"plan": task.plan},
            )
        if content:
            messages.append(
                {
                    "id": -1,
                    "role": role,
                    "content": content,
                    "revision": task.plan_revision,
                    "created_at": task.created_at.isoformat(),
                    **metadata,
                }
            )
    return messages


async def append_message(session, task_id, role, content, revision, **metadata):
    await insert_event(
        session,
        task_id,
        "chat_message",
        {
            "role": role,
            "content": content,
            "revision": revision,
            **metadata,
        },
    )
