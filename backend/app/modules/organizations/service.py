"""团队权限与审计在组织行锁下原子处理；分享不扩展原资源权限。"""

import hashlib
import secrets
from datetime import timedelta

from sqlalchemy import func, select, update

from app.core.exception_handlers import ApiError
from app.modules.identity.models import User
from app.modules.organizations.models import (
    AuditEvent,
    Invite,
    Membership,
    Organization,
    ReportShare,
)
from app.modules.reports.service import sanitized_shared_snapshot


def fail(code="organization_forbidden", message="没有权限执行此团队操作", status=403):
    raise ApiError(status, code, message)


def audit(session, organization_id, actor_id, action, target_id, request_id):
    session.add(
        AuditEvent(
            organization_id=organization_id,
            actor_id=actor_id,
            action=action,
            target_id=target_id,
            request_id=request_id,
        )
    )


async def access(session, actor_id, organization_id, manager=False):
    org = await session.scalar(
        select(Organization).where(Organization.id == organization_id).with_for_update()
    )
    member = await session.scalar(
        select(Membership).where(
            Membership.organization_id == organization_id,
            Membership.user_id == actor_id,
        )
    )
    if org is None or member is None:
        fail("organization_not_found", "团队不存在或无权访问", 404)
    if manager and member.role not in {"owner", "admin"}:
        fail()
    return org, member


def org_output(org, role):
    return {"id": org.id, "name": org.name, "role": role, "created_at": org.created_at}


async def listing(session, actor_id):
    rows = (
        await session.execute(
            select(Organization, Membership.role)
            .join(Membership, Membership.organization_id == Organization.id)
            .where(Membership.user_id == actor_id)
            .order_by(Organization.created_at)
        )
    ).all()
    return [org_output(org, role) for org, role in rows]


async def create(session, actor_id, data, request_id):
    async with session.begin():
        # 同一创建者串行限额，不锁全局团队。
        await session.scalar(select(User).where(User.id == actor_id).with_for_update())
        if (
            await session.scalar(
                select(func.count())
                .select_from(Organization)
                .where(Organization.creator_id == actor_id)
            )
            >= 10
        ):
            fail("organization_limit", "每个账户最多创建10个团队", 409)
        org = Organization(creator_id=actor_id, name=data.name)
        session.add(org)
        await session.flush()
        session.add(Membership(organization_id=org.id, user_id=actor_id, role="owner"))
        audit(session, org.id, actor_id, "organization_created", org.id, request_id)
        return org_output(org, "owner")


async def detail(session, actor_id, organization_id):
    async with session.begin():
        org, member = await access(session, actor_id, organization_id)
        rows = (
            await session.execute(
                select(Membership, User.email)
                .join(User, User.id == Membership.user_id)
                .where(Membership.organization_id == org.id)
                .order_by(Membership.created_at)
            )
        ).all()
        return {
            **org_output(org, member.role),
            "members": [
                {
                    "user_id": row.user_id,
                    "email": email,
                    "role": row.role,
                    "created_at": row.created_at,
                }
                for row, email in rows
            ],
        }


def invite_output(invite, now):
    status = (
        "revoked"
        if invite.revoked_at
        else "accepted"
        if invite.consumed_at
        else "expired"
        if invite.expires_at <= now
        else "pending"
    )
    return {
        "id": invite.id,
        "role": invite.role,
        "created_at": invite.created_at,
        "expires_at": invite.expires_at,
        "status": status,
    }


async def create_invite(session, actor_id, organization_id, data, request_id):
    async with session.begin():
        org, member = await access(session, actor_id, organization_id, True)
        if data.role == "admin" and member.role != "owner":
            fail()
        now = await session.scalar(select(func.clock_timestamp()))
        count = await session.scalar(
            select(func.count())
            .select_from(Invite)
            .where(
                Invite.organization_id == org.id,
                Invite.consumed_at.is_(None),
                Invite.revoked_at.is_(None),
                Invite.expires_at > now,
            )
        )
        if count >= 100:
            fail("invite_limit", "每个团队最多100个待接受邀请", 409)
        token = secrets.token_urlsafe(32)
        invite = Invite(
            organization_id=org.id,
            creator_id=actor_id,
            role=data.role,
            token_hash=hashlib.sha256(token.encode()).hexdigest(),
            expires_at=now + timedelta(days=7),
        )
        session.add(invite)
        await session.flush()
        audit(session, org.id, actor_id, "invite_created", invite.id, request_id)
        return {**invite_output(invite, now), "token": token, "can_revoke": True}


async def invites(session, actor_id, organization_id):
    async with session.begin():
        _, member = await access(session, actor_id, organization_id, True)
        now = await session.scalar(select(func.clock_timestamp()))
        rows = await session.scalars(
            select(Invite)
            .where(Invite.organization_id == organization_id)
            .order_by(Invite.created_at.desc())
            .limit(100)
        )
        return [
            {
                **invite_output(row, now),
                "can_revoke": member.role == "owner" or row.role == "member",
            }
            for row in rows
        ]


async def revoke_invite(session, actor_id, organization_id, invite_id, request_id):
    async with session.begin():
        _, member = await access(session, actor_id, organization_id, True)
        invite = await session.scalar(
            select(Invite).where(
                Invite.id == invite_id, Invite.organization_id == organization_id
            )
        )
        if invite is None:
            fail("invite_not_found", "邀请不存在", 404)
        if invite.role == "admin" and member.role != "owner":
            fail()
        invite.revoked_at = await session.scalar(select(func.clock_timestamp()))
        audit(
            session, organization_id, actor_id, "invite_revoked", invite.id, request_id
        )


async def token_invite(session, token):
    invite = await session.scalar(
        select(Invite).where(
            Invite.token_hash == hashlib.sha256(token.encode()).hexdigest()
        )
    )
    if invite is None:
        fail("invite_invalid", "邀请无效或已失效", 404)
    org = await session.scalar(
        select(Organization)
        .where(Organization.id == invite.organization_id)
        .with_for_update()
    )
    await session.refresh(invite)
    now = await session.scalar(select(func.clock_timestamp()))
    if (
        org is None
        or invite.revoked_at
        or invite.consumed_at
        or invite.expires_at <= now
    ):
        fail("invite_invalid", "邀请无效或已失效", 409)
    # 邀请人已被降级/移除时，旧邀请不能继续授予其已失去的权限。
    creator = await session.scalar(
        select(Membership).where(
            Membership.organization_id == org.id,
            Membership.user_id == invite.creator_id,
        )
    )
    if (
        creator is None
        or creator.role not in {"owner", "admin"}
        or (invite.role == "admin" and creator.role != "owner")
    ):
        fail("invite_invalid", "邀请已失效，请重新邀请", 409)
    return org, invite, now


async def preview_invite(session, token):
    async with session.begin():
        org, invite, _ = await token_invite(session, token)
        return {
            "organization": {"id": org.id, "name": org.name},
            "role": invite.role,
            "expires_at": invite.expires_at,
        }


async def accept_invite(session, actor_id, token, request_id):
    async with session.begin():
        org, invite, now = await token_invite(session, token)
        if await session.scalar(
            select(Membership.id).where(
                Membership.organization_id == org.id, Membership.user_id == actor_id
            )
        ):
            fail("already_member", "你已加入该团队", 409)
        if (
            await session.scalar(
                select(func.count())
                .select_from(Membership)
                .where(Membership.organization_id == org.id)
            )
            >= 100
        ):
            fail("member_limit", "团队成员最多100人", 409)
        session.add(
            Membership(organization_id=org.id, user_id=actor_id, role=invite.role)
        )
        invite.consumed_at = now
        audit(session, org.id, actor_id, "invite_accepted", invite.id, request_id)
        return org_output(org, invite.role)


async def change_member(session, actor_id, organization_id, user_id, role, request_id):
    async with session.begin():
        _, actor = await access(session, actor_id, organization_id)
        target = await session.scalar(
            select(Membership).where(
                Membership.organization_id == organization_id,
                Membership.user_id == user_id,
            )
        )
        if target is None:
            fail("member_not_found", "成员不存在", 404)
        if target.role == "owner":
            fail("owner_protected", "团队所有者不能退出、移除或降级", 409)
        leaving = role is None and actor_id == user_id
        if not leaving and (
            actor.role not in {"owner", "admin"}
            or (actor.role != "owner" and (target.role != "member" or role == "admin"))
        ):
            fail()
        if role is None:
            await session.delete(target)
            now = await session.scalar(select(func.clock_timestamp()))
            await session.execute(
                update(ReportShare)
                .where(
                    ReportShare.organization_id == organization_id,
                    ReportShare.owner_id == user_id,
                    ReportShare.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
        else:
            target.role = role
        now = await session.scalar(select(func.clock_timestamp()))
        await session.execute(
            update(Invite)
            .where(
                Invite.organization_id == organization_id,
                Invite.creator_id == user_id,
                Invite.consumed_at.is_(None),
                Invite.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        audit(
            session,
            organization_id,
            actor_id,
            "member_removed" if role is None else "member_role_changed",
            user_id,
            request_id,
        )


async def create_share(session, actor_id, organization_id, report_id, request_id):
    async with session.begin():
        await access(session, actor_id, organization_id)
        snapshot = await sanitized_shared_snapshot(session, actor_id, report_id)
        if snapshot is None:
            fail(
                "report_not_shareable",
                "只能共享本人当前有效且已通过双重复核的报告",
                409,
            )
        share = await session.scalar(
            select(ReportShare).where(
                ReportShare.organization_id == organization_id,
                ReportShare.report_id == report_id,
            )
        )
        if share is None:
            share = ReportShare(
                organization_id=organization_id, report_id=report_id, owner_id=actor_id
            )
            session.add(share)
            await session.flush()
        else:
            share.revoked_at = None
        audit(session, organization_id, actor_id, "report_shared", share.id, request_id)
        return {
            "id": share.id,
            "title": snapshot["title"],
            "created_at": share.created_at,
            "status": "ready",
            "can_revoke": True,
        }


async def resolve_share(session, share):
    if share.revoked_at or not await session.scalar(
        select(Membership.id).where(
            Membership.organization_id == share.organization_id,
            Membership.user_id == share.owner_id,
        )
    ):
        return None
    return await sanitized_shared_snapshot(session, share.owner_id, share.report_id)


async def shares(session, actor_id, organization_id):
    async with session.begin():
        _, member = await access(session, actor_id, organization_id)
        rows = await session.scalars(
            select(ReportShare)
            .where(
                ReportShare.organization_id == organization_id,
                ReportShare.revoked_at.is_(None),
            )
            .order_by(ReportShare.created_at.desc())
            .limit(100)
        )
        result = []
        for share in rows:
            snapshot = await resolve_share(session, share)
            result.append(
                {
                    "id": share.id,
                    "title": snapshot["title"] if snapshot else "报告已失效",
                    "created_at": share.created_at,
                    "status": "ready" if snapshot else "unavailable",
                    "can_revoke": share.owner_id == actor_id
                    or member.role in {"owner", "admin"},
                }
            )
        return result


async def read_share(
    session, actor_id, organization_id, share_id, request_id, export=False
):
    async with session.begin():
        await access(session, actor_id, organization_id)
        share = await session.scalar(
            select(ReportShare).where(
                ReportShare.id == share_id,
                ReportShare.organization_id == organization_id,
            )
        )
        snapshot = await resolve_share(session, share) if share else None
        if snapshot is None:
            fail("shared_report_unavailable", "共享报告不存在或已失效", 404)
        audit(
            session,
            organization_id,
            actor_id,
            "report_exported" if export else "report_read",
            share.id,
            request_id,
        )
        return {"id": share.id, **snapshot}


async def revoke_share(session, actor_id, organization_id, share_id, request_id):
    async with session.begin():
        _, member = await access(session, actor_id, organization_id)
        share = await session.scalar(
            select(ReportShare).where(
                ReportShare.id == share_id,
                ReportShare.organization_id == organization_id,
            )
        )
        if share is None:
            fail("shared_report_unavailable", "共享报告不存在", 404)
        if share.owner_id != actor_id and member.role not in {"owner", "admin"}:
            fail()
        share.revoked_at = await session.scalar(select(func.clock_timestamp()))
        audit(
            session,
            organization_id,
            actor_id,
            "report_share_revoked",
            share.id,
            request_id,
        )


async def events(session, actor_id, organization_id):
    async with session.begin():
        await access(session, actor_id, organization_id, True)
        rows = await session.scalars(
            select(AuditEvent)
            .where(AuditEvent.organization_id == organization_id)
            .order_by(AuditEvent.created_at.desc(), AuditEvent.id)
            .limit(100)
        )
        return [
            {
                key: getattr(row, key)
                for key in (
                    "id",
                    "actor_id",
                    "action",
                    "target_id",
                    "created_at",
                    "request_id",
                )
            }
            for row in rows
        ]
