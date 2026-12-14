import asyncio
import os

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from app.core.input_validation import InputModel
from app.modules.datasets.models import Dataset
from app.modules.datasets.schemas import DatasetCreate
from app.modules.knowledge.models import KnowledgeDocument
from app.modules.organizations.schemas import OrganizationCreate
from app.modules.workflows.schemas import WorkflowUpdate


@pytest.mark.parametrize(
    ("model", "data"),
    [
        (DatasetCreate, {"name": "坏\x00数据"}),
        (OrganizationCreate, {"name": "坏\x00团队"}),
        (WorkflowUpdate, {"name": "坏\x00流程"}),
        (InputModel, {"nested": [{"key\x00": "value"}]}),
        (InputModel, {"nested": [{"key": "secret\x00value"}]}),
    ],
)
def test_metadata_rejects_nul_at_any_depth_without_exposing_input(model, data):
    with pytest.raises(ValidationError) as rejected:
        model.model_validate(data)
    assert "NUL" in str(rejected.value)
    assert "secret" not in str(rejected.value)


def test_regular_chinese_and_newlines_are_preserved():
    assert DatasetCreate(name="中文\n数据").name == "中文\n数据"


@pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="需要 PostgreSQL"
)
def test_http_metadata_nul_is_422_and_never_creates_records_or_files(tmp_path):
    from task_support import harness

    async def scenario():
        async with harness(tmp_path) as (owner, _, factory, settings, _, _):

            async def counts():
                async with factory() as session:
                    return (
                        await session.scalar(select(func.count()).select_from(Dataset)),
                        await session.scalar(
                            select(func.count()).select_from(KnowledgeDocument)
                        ),
                        set(settings.storage_dir.iterdir()),
                    )

            before = await counts()
            response = await owner.post("/api/v1/datasets", json={"name": "坏\x00数据"})
            assert response.status_code == 422
            assert "坏" not in response.text
            metadata = {
                "title": "正常中文标题",
                "source_description": "业务\n规则",
                "business_scope": "测试范围",
                "valid_from": "2026-01-01T00:00:00Z",
            }
            for field in ("title", "source_description", "business_scope"):
                response = await owner.post(
                    "/api/v1/knowledge/documents",
                    data={**metadata, field: "秘密\x00内容"},
                    files={"file": ("rules.md", "# 规则\n收入是订单金额。".encode())},
                )
                assert response.status_code == 422, response.text
                assert "秘密" not in response.text
            assert await counts() == before
            response = await owner.post("/api/v1/datasets", json={"name": "中文\n数据"})
            assert response.status_code == 201
            assert response.json()["name"] == "中文\n数据"
            response = await owner.post(
                "/api/v1/knowledge/documents",
                data=metadata,
                files={"file": ("rules.md", "# 规则\n收入是订单金额。".encode())},
            )
            assert response.status_code == 201, response.text

    asyncio.run(scenario())
