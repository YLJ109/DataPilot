from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.modules.identity.dependencies import CurrentUserDep, require_trusted_origin
from app.modules.organizations import service
from app.modules.organizations.schemas import (
    InviteAccept,
    OrganizationCreate,
    RoleInput,
    ShareCreate,
)

router = APIRouter(prefix="/api/v1/organizations", tags=["团队协作"])
SessionDep = Annotated[AsyncSession, Depends(get_session)]
write = [Depends(require_trusted_origin)]


def output(data, status=200, export=False):
    headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
    if export:
        headers["Content-Disposition"] = 'attachment; filename="shared-report.json"'
    return JSONResponse(jsonable_encoder(data), status_code=status, headers=headers)


def request_id(request):
    return request.state.request_id


@router.get("")
async def listing(user: CurrentUserDep, session: SessionDep):
    return output(await service.listing(session, user.id))


@router.post("", dependencies=write)
async def create(
    data: OrganizationCreate,
    request: Request,
    user: CurrentUserDep,
    session: SessionDep,
):
    return output(
        await service.create(session, user.id, data, request_id(request)), 201
    )


@router.post("/preview-invite", dependencies=write)
async def preview(data: InviteAccept, user: CurrentUserDep, session: SessionDep):
    return output(await service.preview_invite(session, data.token))


@router.post("/accept-invite", dependencies=write)
async def accept(
    data: InviteAccept, request: Request, user: CurrentUserDep, session: SessionDep
):
    return output(
        await service.accept_invite(session, user.id, data.token, request_id(request))
    )


@router.get("/{organization_id}")
async def detail(organization_id: UUID, user: CurrentUserDep, session: SessionDep):
    return output(await service.detail(session, user.id, organization_id))


@router.get("/{organization_id}/invites")
async def invites(organization_id: UUID, user: CurrentUserDep, session: SessionDep):
    return output(await service.invites(session, user.id, organization_id))


@router.post("/{organization_id}/invites", dependencies=write)
async def invite(
    organization_id: UUID,
    data: RoleInput,
    request: Request,
    user: CurrentUserDep,
    session: SessionDep,
):
    return output(
        await service.create_invite(
            session, user.id, organization_id, data, request_id(request)
        ),
        201,
    )


@router.delete("/{organization_id}/invites/{invite_id}", dependencies=write)
async def revoke_invite(
    organization_id: UUID,
    invite_id: UUID,
    request: Request,
    user: CurrentUserDep,
    session: SessionDep,
):
    await service.revoke_invite(
        session, user.id, organization_id, invite_id, request_id(request)
    )
    return output(None)


@router.patch("/{organization_id}/members/{user_id}", dependencies=write)
async def change_member(
    organization_id: UUID,
    user_id: UUID,
    data: RoleInput,
    request: Request,
    user: CurrentUserDep,
    session: SessionDep,
):
    await service.change_member(
        session, user.id, organization_id, user_id, data.role, request_id(request)
    )
    return output(None)


@router.delete("/{organization_id}/members/{user_id}", dependencies=write)
async def remove_member(
    organization_id: UUID,
    user_id: UUID,
    request: Request,
    user: CurrentUserDep,
    session: SessionDep,
):
    await service.change_member(
        session, user.id, organization_id, user_id, None, request_id(request)
    )
    return output(None)


@router.get("/{organization_id}/reports")
async def shares(organization_id: UUID, user: CurrentUserDep, session: SessionDep):
    return output(await service.shares(session, user.id, organization_id))


@router.post("/{organization_id}/reports", dependencies=write)
async def share(
    organization_id: UUID,
    data: ShareCreate,
    request: Request,
    user: CurrentUserDep,
    session: SessionDep,
):
    return output(
        await service.create_share(
            session, user.id, organization_id, data.report_id, request_id(request)
        ),
        201,
    )


@router.get("/{organization_id}/reports/{share_id}")
async def read_share(
    organization_id: UUID,
    share_id: UUID,
    request: Request,
    user: CurrentUserDep,
    session: SessionDep,
):
    return output(
        await service.read_share(
            session, user.id, organization_id, share_id, request_id(request)
        )
    )


@router.get("/{organization_id}/reports/{share_id}/export")
async def export_share(
    organization_id: UUID,
    share_id: UUID,
    request: Request,
    user: CurrentUserDep,
    session: SessionDep,
):
    return output(
        await service.read_share(
            session, user.id, organization_id, share_id, request_id(request), True
        ),
        export=True,
    )


@router.delete("/{organization_id}/reports/{share_id}", dependencies=write)
async def revoke_share(
    organization_id: UUID,
    share_id: UUID,
    request: Request,
    user: CurrentUserDep,
    session: SessionDep,
):
    await service.revoke_share(
        session, user.id, organization_id, share_id, request_id(request)
    )
    return output(None)


@router.get("/{organization_id}/audit")
async def audit(organization_id: UUID, user: CurrentUserDep, session: SessionDep):
    return output(await service.events(session, user.id, organization_id))
