import asyncio
import os

import pytest
from task_support import harness

pytestmark = pytest.mark.skipif(os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="显式启用真实数据库")


def test_summary_counts_owned_active_documents_without_join_multiplication(tmp_path):
    async def scenario():
        async with harness(tmp_path) as (owner, other, factory, settings, dataset, version):
            assert (await owner.get("/api/v1/knowledge/summary")).json() == {
                "documents_total": 0, "versions_total": 0, "chunks_total": 0,
                "needs_review_versions": 0, "indexed_versions": 0,
            }
            data = {"title": "合成规则", "source_description": "合成规则来源", "business_scope": "合成经营", "valid_from": "2026-01-01T00:00:00Z"}
            response = await owner.post("/api/v1/knowledge/documents", data=data,
                files={"file": ("rule.md", "# 合成规则\n只用于权限与元数据验证，不含真实客户资料。".encode(), "text/markdown")})
            assert response.status_code == 201, response.text
            created = response.json()
            summary = await owner.get("/api/v1/knowledge/summary")
            assert summary.headers["cache-control"] == "no-store"
            assert summary.json() == {"documents_total": 1, "versions_total": 1, "chunks_total": 1, "needs_review_versions": 1, "indexed_versions": 0}
            assert (await other.get("/api/v1/knowledge/summary")).json()["documents_total"] == 0
            assert (await owner.delete("/api/v1/knowledge/documents/" + created["document_id"])).status_code == 204
            assert (await owner.get("/api/v1/knowledge/summary")).json()["versions_total"] == 0
            assert (await owner.post("/api/v1/knowledge/documents/" + created["document_id"] + "/restore")).status_code == 204
            assert (await owner.get("/api/v1/knowledge/summary")).json()["documents_total"] == 1
    asyncio.run(scenario())
