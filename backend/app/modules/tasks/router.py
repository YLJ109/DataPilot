from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.exception_handlers import ApiError
from app.modules.identity.dependencies import CurrentUserDep, require_trusted_origin
from app.modules.tasks.repository import (
    find_owned_task,
    list_events_after,
    list_steps,
    list_tasks_page,
    summarize_usage,
    worker_available,
)
from app.modules.tasks.schemas import (
    PlanUpdate,
    RevisionCommand,
    StepOutput,
    TaskCreate,
    TaskDetail,
    TaskEventOutput,
    TaskMessage,
    TaskOutput,
    TaskPage,
    TaskServiceStatus,
    TaskStatus,
    TaskSupplement,
)
from app.modules.tasks.service import (
    approve_task,
    cancel_task,
    create_task,
    delete_conversation,
    retry_task,
    send_message,
    supplement_task,
    update_plan,
)

router = APIRouter(prefix="/api/v1/tasks", tags=["tasks"])
SessionDep = Annotated[AsyncSession, Depends(get_session)]


@router.post("", status_code=201, dependencies=[Depends(require_trusted_origin)])
async def create(
    data: TaskCreate,
    request: Request,
    user: CurrentUserDep,
    session: SessionDep,
    response: Response,
    idempotency_key: Annotated[
        str, Header(alias="Idempotency-Key", min_length=8, max_length=64)
    ],
) -> TaskOutput:
    if "\x00" in data.question:
        raise ApiError(422, "invalid_question", "问题不能包含 NUL 字符")

    output, created = await create_task(
        session,
        user.id,
        data,
        idempotency_key,
        max_open_tasks=request.app.state.settings.user_max_open_tasks,
        settings=request.app.state.settings,
    )
    if not created:
        response.status_code = 200  # 幂等命中：返回旧任务而不是再造一个
    response.headers["Cache-Control"] = "no-store"
    return output


@router.get("")
async def list_tasks(
    user: CurrentUserDep,
    session: SessionDep,
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=50)] = 20,
    q: Annotated[str, Query(max_length=200)] = "",
    status: TaskStatus | None = None,
    chat_only: bool = False,
) -> TaskPage:
    items, total = await list_tasks_page(session, user.id, page, page_size, q, status, chat_only)
    return TaskPage(
        items=[TaskOutput.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.delete("/{task_id}/conversation", status_code=204, dependencies=[Depends(require_trusted_origin)])
async def remove_conversation(task_id: UUID, user: CurrentUserDep, session: SessionDep):
    await delete_conversation(session, user.id, task_id)
    return Response(status_code=204)


@router.get("/service-status")
async def service_status(user: CurrentUserDep, session: SessionDep, response: Response) -> TaskServiceStatus:
    available = await worker_available(session)
    response.headers["Cache-Control"] = "no-store"
    return TaskServiceStatus(available=available, reason=None if available else "worker_offline")


@router.get("/{task_id}")
async def read_task(
    task_id: UUID, request: Request, user: CurrentUserDep, session: SessionDep
) -> TaskDetail:
    task = await find_owned_task(session, user.id, task_id)
    if task is None:
        raise ApiError(404, "task_not_found", "任务不存在")
    steps = await list_steps(session, task.id)
    detail = TaskDetail.model_validate(task)
    detail.set_conversation_budget(request.app.state.settings)
    detail.steps = [StepOutput.model_validate(step) for step in steps]
    detail.usage = await summarize_usage(session, task.id, task.model_call_count)
    from app.modules.tasks.conversation import conversation_messages

    detail.messages = await conversation_messages(session, task)
    return detail


@router.post("/{task_id}/messages", dependencies=[Depends(require_trusted_origin)])
async def message(
    task_id: UUID,
    data: TaskMessage,
    request: Request,
    user: CurrentUserDep,
    session: SessionDep,
) -> TaskOutput:
    return await send_message(
        session, user.id, task_id, data, request.app.state.settings
    )


@router.post("/{task_id}/cancel", dependencies=[Depends(require_trusted_origin)])
async def cancel(
    task_id: UUID, user: CurrentUserDep, session: SessionDep
) -> TaskOutput:
    try:
        output = await cancel_task(session, user.id, task_id)
    except ValueError:
        raise ApiError(409, "task_not_cancellable", "任务当前状态不能取消") from None
    if output is None:
        raise ApiError(404, "task_not_found", "任务不存在")
    return output


@router.get("/{task_id}/events")
async def read_events(
    task_id: UUID,
    user: CurrentUserDep,
    session: SessionDep,
    after: Annotated[int, Query(ge=0)] = 0,
) -> list[TaskEventOutput]:
    task = await find_owned_task(session, user.id, task_id)
    if task is None:
        raise ApiError(404, "task_not_found", "任务不存在")
    events = await list_events_after(session, task.id, after)
    return [TaskEventOutput.model_validate(event) for event in events]


@router.put("/{task_id}/plan", dependencies=[Depends(require_trusted_origin)])
async def edit_plan(
    task_id: UUID, data: PlanUpdate, request: Request, user: CurrentUserDep, session: SessionDep
) -> TaskOutput:
    return await update_plan(
        session, user.id, task_id, data,
        max_open_tasks=request.app.state.settings.user_max_open_tasks,
    )


@router.post("/{task_id}/approve", dependencies=[Depends(require_trusted_origin)])
async def approve(
    task_id: UUID, data: RevisionCommand, user: CurrentUserDep, session: SessionDep
) -> TaskOutput:
    return await approve_task(session, user.id, task_id, data.revision)


@router.post("/{task_id}/supplement", dependencies=[Depends(require_trusted_origin)])
async def supplement(
    task_id: UUID, data: TaskSupplement, request: Request, user: CurrentUserDep, session: SessionDep
) -> TaskOutput:
    return await supplement_task(session, user.id, task_id, data.revision, data.answer, request.app.state.settings)


@router.post("/{task_id}/retry", dependencies=[Depends(require_trusted_origin)])
async def retry(task_id: UUID, request: Request, user: CurrentUserDep, session: SessionDep) -> TaskOutput:
    return await retry_task(
        session, user.id, task_id,
        max_open_tasks=request.app.state.settings.user_max_open_tasks,
    )


@router.get("/{task_id}/stream")
async def stream(
    task_id: UUID,
    request: Request,
    user: CurrentUserDep,
    session: SessionDep,
    after: Annotated[int, Query(ge=0)] = 0,
):
    import asyncio
    import json

    from app.modules.identity.errors import SessionNotAuthenticated
    from app.modules.identity.service import read_current_user

    if await find_owned_task(session, user.id, task_id) is None:
        raise ApiError(404, "task_not_found", "任务不存在")
    try:
        cursor = max(after, int(request.headers.get("Last-Event-ID", "0")))
    except ValueError:
        raise ApiError(422, "invalid_cursor", "事件游标无效") from None

    async def events():
        nonlocal cursor
        while not await request.is_disconnected():
            async with request.app.state.session_factory() as fresh:
                try:
                    identity = await read_current_user(
                        fresh, request.cookies.get("datapilot_session")
                    )
                except SessionNotAuthenticated:
                    yield "event: session_expired\ndata: {}\n\n"
                    return
                if (
                    identity.id != user.id
                    or await find_owned_task(fresh, user.id, task_id) is None
                ):
                    return
                rows = await list_events_after(fresh, task_id, cursor)
                for row in rows:
                    cursor = row.id
                    body = json.dumps(
                        TaskEventOutput.model_validate(row).model_dump(mode="json"),
                        ensure_ascii=False,
                    )
                    yield f"id: {row.id}\nevent: task_event\ndata: {body}\n\n"
            if not rows:
                yield ": heartbeat\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
