import asyncio
import os
from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest
from task_support import PLAN, harness

from app.modules.evaluations.models import EvaluationRun
from app.modules.knowledge.models import KnowledgeDocument, KnowledgeVersion


@pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1",
    reason="需要显式启用数据库回滚测试",
)
@pytest.mark.parametrize("compare_rag", [False, True])
def test_frozen_answers_are_not_sent_to_tasks_and_run_creation_is_idempotent(
    tmp_path, compare_rag
):
    async def scenario():
        async with harness(tmp_path) as (
            owner,
            other,
            factory,
            settings,
            dataset,
            version,
        ):
            knowledge_ids = []
            if compare_rag:
                async with factory() as session, session.begin():
                    document = KnowledgeDocument(
                        owner_id=dataset.owner_id, title="测试口径"
                    )
                    session.add(document)
                    await session.flush()
                    knowledge = KnowledgeVersion(
                        document_id=document.id,
                        artifact_id=version.artifact_id,
                        version_no=1,
                        trust_level="reference",
                        valid_from=datetime(2026, 1, 1, tzinfo=timezone.utc),
                    )
                    session.add(knowledge)
                    await session.flush()
                    knowledge_ids = [str(knowledge.id)]
            response = await owner.post(
                "/api/v1/evaluations",
                json={
                    "name": "冻结销售比较",
                    "cases": [
                        {
                            "question": "比较两个季度销售额",
                            "dataset_id": str(dataset.id),
                            "dataset_version_id": str(version.id),
                            "plan": PLAN,
                            "compare_rag": compare_rag,
                            "knowledge_version_ids": knowledge_ids,
                            "expected_baseline": "123.45",
                            "expected_comparison": "678.90",
                        }
                    ],
                },
            )
            assert response.status_code == 201, response.text
            suite_id = response.json()["id"]
            deletion = await owner.delete(f"/api/v1/datasets/{dataset.id}")
            assert deletion.status_code == 409, deletion.text
            key = uuid4().hex
            first = await owner.post(
                f"/api/v1/evaluations/{suite_id}/runs", headers={"Idempotency-Key": key}
            )
            assert first.status_code == 200, first.text
            replay = await owner.post(
                f"/api/v1/evaluations/{suite_id}/runs", headers={"Idempotency-Key": key}
            )
            assert replay.json() == first.json()
            assert len(first.json()["jobs"]) == (4 if compare_rag else 2)
            for job in first.json()["jobs"]:
                task = await owner.get("/api/v1/tasks/" + job["task_id"])
                assert task.json()["knowledge_version_ids"] == (
                    knowledge_ids if job["rag"] else []
                )
                assert task.json()["approved_revision"] == 1
                assert "123.45" not in task.text and "678.90" not in task.text
                assert task.json()["review_mode"] == job["mode"]
            result_id = first.json()["id"]
            assert (
                await other.get("/api/v1/evaluations/runs/" + result_id)
            ).status_code == 404
            result = (await owner.get("/api/v1/evaluations/runs/" + result_id)).json()
            assert result["summary"]["single"]["total"] == (2 if compare_rag else 1)
            assert all(row["correct"] is None for row in result["scores"])
            # 模拟创建过程只保存了部分任务；冻结题目仍必须进入配对分母。
            async with factory() as session, session.begin():
                record = await session.get(EvaluationRun, UUID(result_id))
                record.jobs = []
            incomplete = (await owner.get("/api/v1/evaluations/runs/" + result_id)).json()
            paired = incomplete["collaboration"]["paired_quality"]
            assert paired["total_pairs"] == (2 if compare_rag else 1)
            assert paired["unpaired_cases"] == paired["total_pairs"]
            assert paired["completed_pairs"] == 0 and paired["pair_coverage"] == 0

    asyncio.run(scenario())
