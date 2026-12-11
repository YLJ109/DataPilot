import asyncio
import copy
import os

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from task_support import harness

from app.modules.datasets.cleaning import transform
from app.modules.datasets.models import DatasetVersion
from app.modules.datasets.schemas import CleaningPreviewRequest


def operations(items):
    return [
        op.model_dump() for op in CleaningPreviewRequest(operations=items).operations
    ]


def test_ordered_cleaning_keeps_zero_preserves_source_and_deduplicates_selected_columns():
    original = [
        {"id": " A ", "amount": "0", "day": "2026/04/01"},
        {"id": "A", "amount": "  ", "day": "2026/04/02"},
        {"id": "B", "amount": "", "day": ""},
    ]
    snapshot = copy.deepcopy(original)
    rows, stats = transform(
        original,
        list(original[0]),
        operations(
            [
                {"kind": "trim", "columns": ["id"]},
                {"kind": "fill_empty", "columns": ["amount"], "value": 0},
                {
                    "kind": "normalize_date",
                    "columns": ["day"],
                    "input_format": "%Y/%m/%d",
                },
                {"kind": "deduplicate", "subset": ["id"]},
            ]
        ),
    )
    assert original == snapshot
    assert rows == [
        {"id": "A", "amount": "0", "day": "2026-04-01"},
        {"id": "B", "amount": "0", "day": ""},
    ]
    assert stats["changed_cells"] == 5 and stats["removed_rows"] == 1
    assert stats["operation_counts"][1]["affected"] == 2
    assert (
        len(
            transform(
                original, list(original[0]), operations([{"kind": "deduplicate"}])
            )[0]
        )
        == 3
    )


@pytest.mark.parametrize(
    "item",
    [
        {"kind": "trim", "columns": ["a", "a"]},
        {"kind": "deduplicate", "subset": []},
        {"kind": "normalize_date", "columns": ["a"], "input_format": "%c"},
        {"kind": "execute_sql", "sql": "anything"},
    ],
)
def test_cleaning_whitelist_rejects_invalid_operations(item):
    with pytest.raises(ValidationError):
        operations([item])


def test_unknown_columns_bad_dates_and_duplicate_headers_are_rejected():
    with pytest.raises(ValueError, match="未知列"):
        transform([{"a": "1"}], ["a"], operations([{"kind": "trim", "columns": ["b"]}]))
    with pytest.raises(ValueError, match="日期格式"):
        transform(
            [{"a": "2026/02/30"}],
            ["a"],
            operations(
                [
                    {
                        "kind": "normalize_date",
                        "columns": ["a"],
                        "input_format": "%Y/%m/%d",
                    }
                ]
            ),
        )
    with pytest.raises(ValueError, match="列名重复"):
        transform([{"a": "1"}], ["a", "a"], operations([{"kind": "deduplicate"}]))


def test_cleaning_respects_existing_hundred_thousand_row_limit():
    with pytest.raises(ValueError, match="行数限制"):
        transform([{"a": "1"}] * 100_001, ["a"], operations([{"kind": "deduplicate"}]))


@pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1",
    reason="需要真实PostgreSQL隔离回滚测试",
)
def test_cleaning_preview_confirm_idempotency_ownership_and_failed_quota(
    tmp_path, monkeypatch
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
            endpoint = f"/api/v1/datasets/{dataset.id}/versions/{version.id}"
            body = {"operations": [{"kind": "deduplicate", "subset": ["区域"]}]}
            original = (await owner.get(endpoint)).json()
            files_before = {p.name for p in tmp_path.iterdir()}
            preview = await owner.post(endpoint + "/cleaning/preview", json=body)
            assert preview.status_code == 200, preview.text
            assert (
                preview.json()["input_rows"] == 4 and preview.json()["output_rows"] == 2
            )
            assert {p.name for p in tmp_path.iterdir()} == files_before
            async with factory() as session:
                assert (
                    await session.scalar(
                        select(func.count()).select_from(DatasetVersion)
                    )
                    == 1
                )
            assert (
                await other.post(endpoint + "/cleaning/preview", json=body)
            ).status_code == 404
            assert (
                await owner.post(
                    endpoint + "/cleaning/preview",
                    json=body,
                    headers={"Origin": "https://wrong.invalid"},
                )
            ).status_code == 403
            request = {**body, "preview_token": preview.json()["preview_token"]}
            confirmed = await owner.post(
                endpoint + "/cleaning/apply",
                json=request,
                headers={"Idempotency-Key": "clean-once"},
            )
            assert confirmed.status_code == 201, confirmed.text
            result = confirmed.json()
            assert result["version_no"] == 2 and result["status"] == "ready"
            assert result["profile"]["row_count"] == 2
            assert result["profile"]["cleaning"]["source_version_id"] == str(version.id)
            assert result["profile"]["cleaning"]["operations"] == body["operations"]
            replay = await owner.post(
                endpoint + "/cleaning/apply",
                json=request,
                headers={"Idempotency-Key": "clean-once"},
            )
            assert replay.status_code == 201 and replay.json()["id"] == result["id"]
            assert (await owner.get(endpoint)).json() == original
            assert (
                await other.post(
                    endpoint + "/cleaning/apply",
                    json=request,
                    headers={"Idempotency-Key": "other-owner"},
                )
            ).status_code == 404
            assert (
                await owner.post(
                    endpoint + "/cleaning/apply",
                    json={**request, "preview_token": "0" * 64},
                    headers={"Idempotency-Key": "changed-preview"},
                )
            ).status_code == 409
            different = {"operations": [{"kind": "trim", "columns": ["区域"]}]}
            different_preview = (
                await owner.post(endpoint + "/cleaning/preview", json=different)
            ).json()
            assert (
                await owner.post(
                    endpoint + "/cleaning/apply",
                    json={
                        **different,
                        "preview_token": different_preview["preview_token"],
                    },
                    headers={"Idempotency-Key": "clean-once"},
                )
            ).status_code == 409
            from app.modules.artifacts.errors import UploadRejected

            async def quota(*args):
                raise UploadRejected(409, "storage_quota_exceeded", "测试配额")

            monkeypatch.setattr("app.modules.datasets.cleaning.register_file", quota)
            stored_before = {p.name for p in tmp_path.iterdir()}
            rejected = await owner.post(
                endpoint + "/cleaning/apply",
                json=request,
                headers={"Idempotency-Key": "over-quota"},
            )
            assert (
                rejected.status_code == 409
                and rejected.json()["error"]["code"] == "storage_quota_exceeded"
            )
            assert {p.name for p in tmp_path.iterdir()} == stored_before
            async with factory() as session:
                assert (
                    await session.scalar(
                        select(func.count()).select_from(DatasetVersion)
                    )
                    == 2
                )

    asyncio.run(scenario())
