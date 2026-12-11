"""真实隔离PG权限与竞争测试；不调用模型或领取队列。"""

import asyncio
import hashlib
import json
import os
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import select
from task_support import PLAN, harness, new_task

from app.modules.organizations.models import Invite
from app.modules.reports.models import Report
from app.modules.tasks.models import AnalysisTask

pytestmark = pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="需要真实隔离PG"
)


async def invite(owner, org, role="member"):
    response = await owner.post(
        f"/api/v1/organizations/{org}/invites", json={"role": role}
    )
    assert response.status_code == 201, response.text
    return response.json()


async def accept(client, token):
    return await client.post(
        "/api/v1/organizations/accept-invite", json={"token": token}
    )


async def third_client(owner):
    client = httpx.AsyncClient(
        transport=owner._transport,
        base_url="http://127.0.0.1:8000",
        headers={"Origin": "http://127.0.0.1:5173"},
    )
    credentials = {
        "email": f"third-{uuid4().hex}@example.com",
        "password": "Rewrite-2026!",
    }
    assert (
        await client.post("/api/v1/auth/register", json=credentials)
    ).status_code == 201
    assert (
        await client.post("/api/v1/auth/login", json=credentials)
    ).status_code == 200
    return client


def test_organization_roles_tokens_and_revocation(tmp_path):
    async def scenario():
        async with harness(tmp_path) as (owner, other, factory, _, dataset, version):
            third = await third_client(owner)
            try:
                created = await owner.post(
                    "/api/v1/organizations", json={"name": "企业协作"}
                )
                assert created.status_code == 201, created.text
                org = created.json()["id"]
                base = f"/api/v1/organizations/{org}"
                owner_id = str(dataset.owner_id)
                other_id = (await other.get("/api/v1/auth/me")).json()["id"]
                assert (await other.get(base)).status_code == 404
                token = await invite(owner, org, "admin")
                async with factory() as session:
                    stored = await session.get(Invite, UUID(token["id"]))
                    assert (
                        stored.token_hash
                        == hashlib.sha256(token["token"].encode()).hexdigest()
                    )
                    assert token["token"] not in json.dumps(
                        stored.__dict__, default=str
                    )
                preview = await other.post(
                    "/api/v1/organizations/preview-invite",
                    json={"token": token["token"]},
                )
                assert set(preview.json()) == {"organization", "role", "expires_at"}
                assert (await accept(other, token["token"])).status_code == 200
                assert (await accept(third, token["token"])).status_code == 409
                assert (
                    await other.post(base + "/invites", json={"role": "admin"})
                ).status_code == 403
                pending = await invite(other, org)
                assert (
                    await other.delete(base + "/members/" + owner_id)
                ).status_code == 409
                assert (
                    await owner.patch(
                        base + "/members/" + other_id, json={"role": "member"}
                    )
                ).status_code == 200
                assert (await accept(third, pending["token"])).status_code == 409
                assert (await other.get(base + "/invites")).status_code == 403
                assert (await other.get(base + "/audit")).status_code == 403
                fresh = await invite(owner, org)
                assert (await accept(owner, fresh["token"])).json()["error"][
                    "code"
                ] == "already_member"
                assert (await accept(third, fresh["token"])).status_code == 200
                revoked = await invite(owner, org)
                assert (
                    await owner.delete(base + "/invites/" + revoked["id"])
                ).status_code == 200
                assert (await accept(other, revoked["token"])).status_code == 409
                audit = await owner.get(base + "/audit")
                assert audit.status_code == 200 and all(
                    row["request_id"] for row in audit.json()
                )
                assert fresh["token"] not in audit.text
                assert (await owner.get(base)).headers["cache-control"] == "no-store"
            finally:
                await third.aclose()

    asyncio.run(scenario())


async def published(factory, owner, dataset, version, analytics=False):
    task = await new_task(owner, dataset, version)
    async with factory() as session, session.begin():
        report = Report(
            owner_id=dataset.owner_id,
            task_id=UUID(task["id"]),
            plan_revision=1,
            title="安全共享汇总",
            content={
                "dataset_id": str(dataset.id),
                "knowledge_version_ids": [],
                "analysis_kind": "analytics" if analytics else "sales",
                "plan": {"operation": "anomalies"} if analytics else PLAN,
                "calculation": {
                    "total": 1,
                    "sample_count": 10,
                    "thresholds": {"lower": 0, "upper": 10},
                    "items": [{"row_number": 7, "value": "ROW-SECRET"}],
                    "dataset_id": "INTERNAL",
                }
                if analytics
                else {
                    "currency": "CNY",
                    "baseline_total": "0",
                    "comparison_total": "10",
                    "delta": "10",
                    "groups": [],
                },
                "analysis": {
                    "claims": [
                        {
                            "kind": "observation",
                            "text": "已验证汇总",
                            "evidence_ids": ["PRIVATE-EVIDENCE"],
                        }
                    ]
                },
                "validation": {"passed": True},
                "verification": {"status": "passed"},
                "question": "PRIVATE-QUESTION",
                "evidence": [{"text": "KNOWLEDGE-SECRET"}],
                "source_query": {"sql": "SELECT PRIVATE-SQL"},
            },
        )
        session.add(report)
        await session.flush()
        record = await session.get(AnalysisTask, UUID(task["id"]))
        record.status, record.review_mode, record.approved_revision = (
            "succeeded",
            "dual",
            1,
        )
        record.result = {"report_id": str(report.id)}
        return report.id


@pytest.mark.parametrize("analytics", [False, True])
def test_shared_projection_never_grants_original_resources_and_revocation_is_immediate(
    tmp_path, analytics
):
    async def scenario():
        async with harness(tmp_path) as (owner, other, factory, _, dataset, version):
            org = (
                await owner.post("/api/v1/organizations", json={"name": "共享报告"})
            ).json()["id"]
            base = f"/api/v1/organizations/{org}"
            token = await invite(owner, org)
            assert (await accept(other, token["token"])).status_code == 200
            report_id = await published(factory, owner, dataset, version, analytics)
            assert (
                await other.post(base + "/reports", json={"report_id": str(report_id)})
            ).status_code == 409
            shared = await owner.post(
                base + "/reports", json={"report_id": str(report_id)}
            )
            assert shared.status_code == 201, shared.text
            share_id = shared.json()["id"]
            assert (await other.get(f"/api/v1/reports/{report_id}")).status_code == 404
            response = await other.get(base + "/reports/" + share_id)
            assert response.status_code == 200, response.text
            assert set(response.json()) == {
                "id",
                "title",
                "created_at",
                "analysis_kind",
                "claims",
                "calculation",
                "summary",
            }
            for secret in (
                "PRIVATE-",
                "ROW-SECRET",
                "INTERNAL",
                "KNOWLEDGE-SECRET",
                "source_query",
                "row_number",
                "evidence_ids",
            ):
                assert secret not in response.text
            export = await other.get(base + "/reports/" + share_id + "/export")
            assert export.status_code == 200 and export.json() == response.json()
            assert export.headers["cache-control"] == "no-store"
            assert (
                await other.delete(base + "/reports/" + share_id)
            ).status_code == 403
            other_id = (await other.get("/api/v1/auth/me")).json()["id"]
            assert (
                await owner.delete(base + "/members/" + other_id)
            ).status_code == 200
            assert (await other.get(base + "/reports/" + share_id)).status_code == 404
            async with factory() as session, session.begin():
                row = await session.get(Report, report_id)
                row.status = "invalidated"
            assert (await owner.get(base + "/reports/" + share_id)).status_code == 404

    asyncio.run(scenario())


def test_invite_acceptance_is_single_use_under_concurrency(tmp_path):
    async def scenario():
        async with harness(tmp_path) as (owner, other, _, _, _, _):
            third = await third_client(owner)
            try:
                org = (
                    await owner.post("/api/v1/organizations", json={"name": "竞争"})
                ).json()["id"]
                token = (await invite(owner, org))["token"]
                results = await asyncio.gather(
                    accept(other, token), accept(third, token)
                )
                assert sorted(response.status_code for response in results) == [
                    200,
                    409,
                ]
                assert (
                    len(
                        (await owner.get(f"/api/v1/organizations/{org}")).json()[
                            "members"
                        ]
                    )
                    == 2
                )
            finally:
                await third.aclose()

    asyncio.run(scenario())


def test_removed_report_owner_revokes_share_and_rejoin_does_not_restore_it(tmp_path):
    async def scenario():
        async with harness(tmp_path) as (owner, other, factory, _, dataset, version):
            org = (
                await other.post("/api/v1/organizations", json={"name": "成员分享"})
            ).json()["id"]
            base = f"/api/v1/organizations/{org}"
            token = await invite(other, org)
            assert (await accept(owner, token["token"])).status_code == 200
            report_id = await published(factory, owner, dataset, version, True)
            shared = await owner.post(
                base + "/reports", json={"report_id": str(report_id)}
            )
            assert shared.status_code == 201
            share_id = shared.json()["id"]
            assert (await other.get(base + "/reports/" + share_id)).status_code == 200
            assert (
                await owner.delete(base + "/members/" + str(dataset.owner_id))
            ).status_code == 200
            assert (await other.get(base + "/reports/" + share_id)).status_code == 404
            token = await invite(other, org)
            assert (await accept(owner, token["token"])).status_code == 200
            assert (await other.get(base + "/reports/" + share_id)).status_code == 404
            # Rejoining never implicitly republishes the old share.
            assert (
                await owner.post(base + "/reports", json={"report_id": str(report_id)})
            ).status_code == 201

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "change", ["single", "unapproved", "wrong_report", "truthy_validation"]
)
def test_share_rechecks_published_task_verification_contract(tmp_path, change):
    async def scenario():
        async with harness(tmp_path) as (owner, _, factory, _, dataset, version):
            org = (
                await owner.post("/api/v1/organizations", json={"name": "发布守卫"})
            ).json()["id"]
            report_id = await published(factory, owner, dataset, version)
            async with factory() as session, session.begin():
                report = await session.get(Report, report_id)
                task = await session.get(AnalysisTask, report.task_id)
                if change == "single":
                    task.review_mode = "single"
                elif change == "unapproved":
                    task.approved_revision = None
                elif change == "wrong_report":
                    task.result = {"report_id": str(uuid4())}
                else:
                    report.content = {**report.content, "validation": {"passed": "yes"}}
            response = await owner.post(
                f"/api/v1/organizations/{org}/reports",
                json={"report_id": str(report_id)},
            )
            assert response.status_code == 409

    asyncio.run(scenario())


def test_expired_invitation_and_nested_projection_allowlists(tmp_path):
    async def scenario():
        from datetime import timedelta

        from sqlalchemy import func

        async with harness(tmp_path) as (owner, other, factory, _, dataset, version):
            org = (
                await owner.post("/api/v1/organizations", json={"name": "边界"})
            ).json()["id"]
            token = await invite(owner, org)
            async with factory() as session, session.begin():
                row = await session.get(Invite, UUID(token["id"]))
                row.expires_at = await session.scalar(
                    select(func.clock_timestamp())
                ) - timedelta(seconds=1)
            assert (await accept(other, token["token"])).status_code == 409
            assert (await owner.get(f"/api/v1/organizations/{org}/invites")).json()[0][
                "status"
            ] == "expired"
            report_id = await published(factory, owner, dataset, version, True)
            async with factory() as session, session.begin():
                report = await session.get(Report, report_id)
                calculation = {
                    **report.content["calculation"],
                    "thresholds": {"lower": 0, "raw": "NESTED-SECRET"},
                    "excluded": {"missing": 0, "raw": "NESTED-SECRET"},
                }
                report.content = {**report.content, "calculation": calculation}
            shared = await owner.post(
                f"/api/v1/organizations/{org}/reports",
                json={"report_id": str(report_id)},
            )
            result = await owner.get(
                f"/api/v1/organizations/{org}/reports/{shared.json()['id']}"
            )
            assert result.status_code == 200 and "NESTED-SECRET" not in result.text

    asyncio.run(scenario())


def test_organization_limits_and_nul_input(tmp_path):
    async def scenario():
        from datetime import timedelta

        from sqlalchemy import func

        from app.modules.organizations.models import Membership, Organization

        async with harness(tmp_path) as (owner, other, factory, _, dataset, _):
            assert (
                await owner.post(
                    "/api/v1/organizations", json={"name": "bad\u0000name"}
                )
            ).status_code == 422
            org = (
                await owner.post("/api/v1/organizations", json={"name": "配额"})
            ).json()["id"]
            async with factory() as session, session.begin():
                now = await session.scalar(select(func.clock_timestamp()))
                for index in range(100):
                    session.add(
                        Invite(
                            organization_id=UUID(org),
                            creator_id=dataset.owner_id,
                            role="member",
                            token_hash=hashlib.sha256(
                                f"quota-{index}".encode()
                            ).hexdigest(),
                            expires_at=now + timedelta(days=7),
                        )
                    )
                for index in range(9):
                    session.add(
                        Organization(creator_id=dataset.owner_id, name=f"org-{index}")
                    )
            assert (
                await owner.post("/api/v1/organizations", json={"name": "超额"})
            ).status_code == 409
            assert (
                await owner.post(
                    f"/api/v1/organizations/{org}/invites", json={"role": "member"}
                )
            ).status_code == 409
            # Seed the member limit through genuine users/members, not a mocked count.
            from app.modules.identity.models import User

            async with factory() as session, session.begin():
                for index in range(99):
                    user = User(
                        email=f"quota-{uuid4().hex}@example.com", password_hash="unused"
                    )
                    session.add(user)
                    await session.flush()
                    session.add(
                        Membership(
                            organization_id=UUID(org), user_id=user.id, role="member"
                        )
                    )
                pending = await session.scalar(
                    select(Invite).where(Invite.organization_id == UUID(org))
                )
                token = "valid-quota-token-" + "x" * 32
                pending.token_hash = hashlib.sha256(token.encode()).hexdigest()
            response = await accept(other, token)
            assert (
                response.status_code == 409
                and response.json()["error"]["code"] == "member_limit"
            )

    asyncio.run(scenario())
