"""Example datasets use real HTTP, isolated PostgreSQL tables and real CSV files."""

import asyncio
import hashlib
import os
from uuid import UUID

import pytest
from sqlalchemy import func, select
from task_support import harness

from app.modules.artifacts.models import Artifact
from app.modules.datasets.models import Dataset, DatasetVersion

pytestmark = pytest.mark.skipif(
    os.environ.get("DATAPILOT_TEST_DATABASE") != "1",
    reason="需要显式启用数据库回滚测试",
)

ENDPOINT = "/api/v1/datasets/examples"


def test_examples_create_four_readable_ready_datasets_and_question_references(tmp_path):
    async def scenario():
        async with harness(tmp_path) as (owner, _, factory, settings, _, _):
            response = await owner.post(ENDPOINT)
            assert response.status_code == 200, response.text
            result = response.json()
            assert len(result["datasets"]) == 4
            references = {
                (item["id"], item["version_id"]) for item in result["datasets"]
            }
            assert len(references) == 4
            assert (
                result["primary_dataset_id"],
                result["primary_version_id"],
            ) in references
            for item in result["datasets"]:
                assert item["status"] == "ready" and item["row_count"] > 0
                assert item["name"] and item["purpose"]
                url = f"/api/v1/datasets/{item['id']}/versions/{item['version_id']}"
                detail = await owner.get(url)
                assert detail.status_code == 200, detail.text
                profile = detail.json()["profile"]
                assert detail.json()["status"] == "ready"
                assert profile["row_count"] == item["row_count"]
                assert profile["columns"] and profile["preview"]
                downloaded = await owner.get(url + "/download")
                assert downloaded.status_code == 200
                assert downloaded.content
                async with factory() as session:
                    version = await session.get(
                        DatasetVersion, UUID(item["version_id"])
                    )
                    artifact = await session.get(Artifact, version.artifact_id)
                    content = (settings.storage_dir / artifact.storage_key).read_bytes()
                    assert content == downloaded.content
                    assert hashlib.sha256(content).hexdigest() == artifact.sha256
                    assert len(content) == artifact.size_bytes
            assert len(result["questions"]) >= 4
            for question in result["questions"]:
                assert question["question"].strip()
                assert (question["dataset_id"], question["version_id"]) in references
                for related in question.get("related_inputs", []):
                    assert (related["dataset_id"], related["version_id"]) in references
            assert (await owner.get("/api/v1/tasks")).json()["total"] == 0
            assert (await owner.get("/api/v1/reports")).json()["total"] == 0

    asyncio.run(scenario())


def test_repeated_and_concurrent_example_requests_reuse_original_versions(tmp_path):
    async def scenario():
        async with harness(tmp_path) as (owner, _, factory, _, dataset, _):
            responses = await asyncio.gather(*(owner.post(ENDPOINT) for _ in range(3)))
            for response in responses:
                assert response.status_code == 200, response.text
            first = responses[0].json()
            identifiers = {
                (item["id"], item["version_id"]) for item in first["datasets"]
            }
            for response in [*responses[1:], await owner.post(ENDPOINT)]:
                assert response.status_code == 200, response.text
                assert {
                    (item["id"], item["version_id"])
                    for item in response.json()["datasets"]
                } == identifiers
            async with factory() as session:
                assert (
                    await session.scalar(
                        select(func.count())
                        .select_from(Dataset)
                        .where(Dataset.owner_id == dataset.owner_id)
                    )
                    == 5
                )
                assert (
                    await session.scalar(
                        select(func.count())
                        .select_from(Artifact)
                        .where(Artifact.owner_id == dataset.owner_id)
                    )
                    == 5
                )
                assert (
                    await session.scalar(
                        select(func.count()).select_from(DatasetVersion)
                    )
                    == 5
                )

    asyncio.run(scenario())


def test_example_resources_are_owner_scoped_and_require_trusted_origin(tmp_path):
    async def scenario():
        async with harness(tmp_path) as (owner, other, _, _, _, _):
            rejected = await owner.post(
                ENDPOINT, headers={"Origin": "https://untrusted.invalid"}
            )
            assert rejected.status_code == 403
            assert (await owner.get("/api/v1/datasets")).json()["total"] == 1
            first = await owner.post(ENDPOINT)
            assert first.status_code == 200
            collision = await other.post(
                "/api/v1/datasets", json={"name": first.json()["datasets"][0]["name"]}
            )
            assert collision.status_code == 201
            collision_id = collision.json()["id"]
            second = await other.post(ENDPOINT)
            assert second.status_code == 200
            assert collision_id not in {
                item["id"] for item in second.json()["datasets"]
            }
            assert (
                await other.get(f"/api/v1/datasets/{collision_id}/versions")
            ).json()["total"] == 0
            left, right = first.json()["datasets"], second.json()["datasets"]
            assert {item["id"] for item in left}.isdisjoint(
                item["id"] for item in right
            )
            assert {item["version_id"] for item in left}.isdisjoint(
                item["version_id"] for item in right
            )
            for item in left:
                url = f"/api/v1/datasets/{item['id']}/versions/{item['version_id']}"
                assert (await other.get(url)).status_code == 404
                assert (await other.get(url + "/download")).status_code == 404
            owner.cookies.clear()
            assert (await owner.post(ENDPOINT)).status_code == 401

    asyncio.run(scenario())


@pytest.mark.parametrize("damage", ["missing", "modified"])
def test_existing_example_file_damage_is_reported_without_duplicate_or_overwrite(
    tmp_path, damage
):
    async def scenario():
        async with harness(tmp_path) as (owner, _, factory, settings, dataset, _):
            response = await owner.post(ENDPOINT)
            assert response.status_code == 200
            item = response.json()["datasets"][0]
            async with factory() as session:
                version = await session.get(DatasetVersion, UUID(item["version_id"]))
                artifact = await session.get(Artifact, version.artifact_id)
                path = settings.storage_dir / artifact.storage_key
            if damage == "missing":
                path.unlink()
            else:
                path.write_bytes(b"modified-by-test")
            rejected = await owner.post(ENDPOINT)
            assert rejected.status_code == 409, rejected.text
            assert rejected.json()["error"]["code"] == "example_file_unavailable"
            if damage == "missing":
                assert not path.exists()
            else:
                assert path.read_bytes() == b"modified-by-test"
            async with factory() as session:
                assert (
                    await session.scalar(
                        select(func.count())
                        .select_from(Dataset)
                        .where(Dataset.owner_id == dataset.owner_id)
                    )
                    == 5
                )
                assert (
                    await session.scalar(
                        select(func.count())
                        .select_from(Artifact)
                        .where(Artifact.owner_id == dataset.owner_id)
                    )
                    == 5
                )

    asyncio.run(scenario())
