from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.knowledge.errors import KnowledgeReviewRejected
from app.modules.knowledge.models import KnowledgeReview
from app.modules.knowledge.repository import (
    find_owned_version,
    insert_knowledge_review,
)
from app.modules.knowledge.schemas import KnowledgeReviewInput, KnowledgeReviewOutput


async def review_knowledge_version(
    session: AsyncSession, owner_id: UUID, version_id: UUID, data: KnowledgeReviewInput
) -> KnowledgeReviewOutput | None:
    async with session.begin():
        version = await find_owned_version(
            session, owner_id, version_id, for_update=True
        )
        if version is None:
            return None

        await session.refresh(version)

        # 权威资料需要独立的授权流程，本接口不处理
        if version.trust_level not in {"unreviewed", "reference"}:
            raise KnowledgeReviewRejected("当前资料级别不能通过此接口修改")

        target = "reference" if data.action == "confirm_reference" else "unreviewed"

        # 已处于目标状态，不重复写审核记录
        if version.trust_level == target:
            return KnowledgeReviewOutput(
                version_id=version.id, trust_level=target, changed=False
            )

        if target == "reference":
            if not version.source_description or not version.source_description.strip():
                raise KnowledgeReviewRejected("请先补齐来源说明")
            if (
                not version.business_scope
                or not version.business_scope.strip()
                or version.valid_from is None
            ):
                raise KnowledgeReviewRejected("请先补齐业务范围和生效时间")

        review = KnowledgeReview(
            version_id=version.id,
            reviewer_id=owner_id,
            previous_level=version.trust_level,
            new_level=target,
            note=data.note,
        )

        version.trust_level = target
        await insert_knowledge_review(session, review)

        result = KnowledgeReviewOutput(
            version_id=version.id, trust_level=target, changed=True
        )

    return result
