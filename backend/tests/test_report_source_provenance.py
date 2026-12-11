import asyncio
import json
import os
from uuid import UUID

import pytest
from task_support import PLAN, harness, new_task

from app.modules.reports.rendering import render_export
from app.modules.reports.service import effective_status, publish_report
from app.modules.sources.models import DataSource, QuerySnapshot
from app.modules.sources.query import snapshot_for_version


@pytest.mark.parametrize("analytics", [False, True])
def test_source_sql_is_preserved_in_json_and_escaped_in_html(analytics):
    snapshot = {"source_id": None, "snapshot_id": "snapshot-1", "created_at": "2026-12-11T00:00:00Z",
                "sql": "SELECT '<script>alert(1)</script>' AS \"<column>\" FROM public.orders",
                "tables": [{"schema_name": "<schema>", "table_name": "orders&detail"}]}
    content = {"analysis_kind": "analytics" if analytics else "sales", "plan": {"operation": "describe"} if analytics else PLAN,
               "calculation": {"sample_count": 0} if analytics else {"currency": "CNY", "baseline_total": "0", "comparison_total": "0", "delta": "0", "groups": []},
               "analysis": {"claims": []}, "validation": {"passed": True}, "source_query": snapshot,
               "evidence": [], "dataset_version_id": "version", "source_sha256": "digest"}
    body, media = render_export("冻结报告", content, "html")
    assert media == "text/html" and "冻结来源查询" in body and "snapshot-1" in body
    assert "<script>" not in body and "<column>" not in body and "<schema>" not in body
    assert "&lt;script&gt;" in body and "orders&amp;detail" in body
    raw, media = render_export("冻结报告", content, "json")
    assert media == "application/json" and json.loads(raw)["source_query"] == snapshot


@pytest.mark.skipif(os.environ.get("DATAPILOT_TEST_DATABASE") != "1", reason="需要真实PG隔离事务")
def test_publication_reads_owned_snapshot_and_keeps_frozen_sql_after_source_delete(tmp_path):
    async def scenario():
        async with harness(tmp_path) as (owner, other, factory, settings, dataset, version):
            task = await new_task(owner, dataset, version)
            other_id = UUID((await other.get("/api/v1/auth/me")).json()["id"])
            async with factory() as session, session.begin():
                source = DataSource(owner_id=dataset.owner_id, name="来源", host="private-host", port=5432,
                    database="private-database", username="private-user", encrypted_password="private-password",
                    ssl_mode="require", allowed_tables=[])
                session.add(source)
                await session.flush()
                snapshot = QuerySnapshot(owner_id=dataset.owner_id, source_id=source.id, dataset_id=dataset.id,
                    version_id=version.id, idempotency_key="provenance-test", request_hash="a" * 64,
                    sql="SELECT amount FROM public.orders", tables=[{"schema_name": "public", "table_name": "orders"}])
                session.add(snapshot)
                await session.flush()
                assert await snapshot_for_version(session, other_id, version.id) is None
                report = await publish_report(session, owner_id=dataset.owner_id, task_id=UUID(task["id"]), revision=1,
                    content={"dataset_id": str(dataset.id), "dataset_version_id": str(version.id), "knowledge_version_ids": [],
                        "analysis": {"title": "来源报告"}, "validation": {"passed": True}, "verification": {"status": "passed"},
                        "source_query": {"sql": "forged untrusted provenance"}})
                frozen = report.content["source_query"]
                assert frozen["snapshot_id"] == str(snapshot.id) and frozen["sql"] == snapshot.sql
                assert set(frozen) == {"source_id", "snapshot_id", "sql", "tables", "created_at"}
                assert "private-" not in json.dumps(frozen)
                await session.delete(source)
                await session.flush()
                session.expire(snapshot, ["source_id"])
                historical = await snapshot_for_version(session, dataset.owner_id, version.id)
                assert historical["source_id"] is None and historical["sql"] == frozen["sql"]
                assert report.content["source_query"] == frozen
                assert await effective_status(session, report) == "published"
            response = await owner.get("/api/v1/reports/" + str(report.id))
            assert response.status_code == 200 and response.json()["content"]["source_query"]["sql"] == frozen["sql"]
            assert (await other.get("/api/v1/reports/" + str(report.id))).status_code == 404

    asyncio.run(scenario())
