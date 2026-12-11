"""实验身份只读冻结；不打开守卫、连接数据库或发送供应商请求。"""

import asyncio
import copy
import json
import subprocess
from argparse import Namespace
from pathlib import Path

import pytest
from pydantic import SecretStr
from sqlalchemy.engine import make_url

from app.core.config import Settings
from scripts import acceptance


def test_real_git_identity_tracks_untracked_deleted_and_same_dirty_edits(tmp_path):
    root = tmp_path / "git-repository"
    root.mkdir()
    hooks = tmp_path / "empty-hooks"
    hooks.mkdir()

    def git(*args):
        subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "-c",
                f"core.hooksPath={hooks}",
                "-c",
                "user.name=Synthetic Test",
                "-c",
                "user.email=synthetic@example.com",
                "-c",
                "commit.gpgsign=false",
                *args,
            ],
            check=True,
            capture_output=True,
        )

    git("init", "--quiet")
    tracked = root / "source.py"
    tracked.write_text("initial\n", encoding="utf-8")
    (root / ".gitignore").write_text(".env\n", encoding="utf-8")
    git("add", "source.py", ".gitignore")
    git("commit", "--quiet", "-m", "synthetic identity fixture")
    clean = acceptance.code_identity(root)
    assert clean["dirty"] is False
    (root / ".env").write_text("PRIVATE_KEY=not-read", encoding="utf-8")
    assert acceptance.code_identity(root) == clean
    tracked.write_text("first dirty\n", encoding="utf-8")
    first = acceptance.code_identity(root)
    tracked.write_text("second dirty\n", encoding="utf-8")
    second = acceptance.code_identity(root)
    assert first["dirty"] and second["dirty"]
    assert first["git_head"] == second["git_head"] == clean["git_head"]
    assert first["working_tree_sha256"] != second["working_tree_sha256"]
    (root / "untracked.py").write_text("new source\n", encoding="utf-8")
    untracked = acceptance.code_identity(root)
    assert untracked["working_tree_sha256"] != second["working_tree_sha256"]
    tracked.unlink()
    deleted = acceptance.code_identity(root)
    assert (
        deleted["dirty"]
        and deleted["working_tree_sha256"] != untracked["working_tree_sha256"]
    )


@pytest.fixture
def prepared(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    for relative in (
        "backend/uv.lock",
        "backend/tests/fixtures/evaluations/sales_cases.json",
        "backend/tests/fixtures/evaluations/sales.csv",
    ):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("synthetic", encoding="utf-8")
    identity = {
        "git_head": "frozen-head",
        "dirty": True,
        "working_tree_sha256": "frozen-working-tree",
    }
    monkeypatch.setattr(acceptance, "code_identity", lambda root: dict(identity))
    settings = Settings(
        database_url=SecretStr(
            "postgresql+asyncpg://synthetic:private@localhost:5432/base"
        ),
        dashscope_api_key=SecretStr("must-never-appear"),
    )
    path = tmp_path / "state" / "results.json"
    path.parent.mkdir()
    return root, settings, identity, path


def test_manifest_matches_dirty_identity_without_secret_or_rewriting_state(prepared):
    root, settings, identity, path = prepared
    manifest = acceptance.experiment_manifest(settings, "independent_acceptance", root)
    state = acceptance.frozen_state(path, manifest)
    state["run_id"] = "original-run"
    acceptance.write_json(path, state)
    before = path.read_bytes()
    assert (
        acceptance.frozen_state(
            path,
            acceptance.experiment_manifest(settings, "independent_acceptance", root),
        )["run_id"]
        == "original-run"
    )
    assert path.read_bytes() == before
    assert "must-never-appear" not in before.decode()
    assert manifest["code"]["dirty"] is True


@pytest.mark.parametrize(
    "field,value",
    [
        ("host", "different.invalid"),
        ("port", 15432),
        ("username", "different-user"),
        ("drivername", "postgresql+psycopg"),
    ],
)
def test_target_connection_identity_changes_are_rejected(prepared, field, value):
    root, settings, identity, path = prepared
    initial = acceptance.experiment_manifest(settings, "independent_acceptance", root)
    acceptance.frozen_state(path, initial)
    changed = make_url(settings.database_url.get_secret_value()).set(**{field: value})
    settings.database_url = SecretStr(changed.render_as_string(hide_password=False))
    updated = acceptance.experiment_manifest(settings, "independent_acceptance", root)
    with pytest.raises(RuntimeError, match="database_target_sha256"):
        acceptance.frozen_state(path, updated)


def test_database_password_rotation_does_not_change_or_expose_identity(prepared):
    root, settings, identity, path = prepared
    initial = acceptance.experiment_manifest(settings, "independent_acceptance", root)
    acceptance.frozen_state(path, initial)
    changed = make_url(settings.database_url.get_secret_value()).set(
        password="rotated-private-password"
    )
    settings.database_url = SecretStr(changed.render_as_string(hide_password=False))
    updated = acceptance.experiment_manifest(settings, "independent_acceptance", root)
    assert updated == initial
    assert acceptance.frozen_state(path, updated)["manifest"] == initial
    serialized = json.dumps(updated)
    assert "rotated-private-password" not in serialized


@pytest.mark.parametrize(
    "key",
    [
        "dsn",
        "host",
        "port",
        "user",
        "username",
        "database",
        "dbname",
        "password",
        "passfile",
        "service",
        "servicefile",
        "server_settings",
        "private-token",
        "sslmode",
    ],
)
def test_query_target_overrides_credentials_and_unknown_options_are_rejected(
    prepared, key
):
    root, settings, identity, path = prepared
    settings.database_url = SecretStr(
        make_url(settings.database_url.get_secret_value())
        .update_query_dict({key: "must-not-appear"})
        .render_as_string(hide_password=False)
    )
    with pytest.raises(ValueError, match="ACCEPTANCE_DSN_QUERY_REJECTED") as error:
        acceptance.experiment_manifest(settings, "independent_acceptance", root)
    assert "must-not-appear" not in str(error.value)
    assert not path.exists()


def test_tls_query_changes_target_hash_and_refuses_resume(prepared):
    root, settings, identity, path = prepared
    base = make_url(settings.database_url.get_secret_value())
    settings.database_url = SecretStr(
        base.update_query_dict({"ssl": "require"}).render_as_string(hide_password=False)
    )
    acceptance.frozen_state(
        path, acceptance.experiment_manifest(settings, "independent_acceptance", root)
    )
    settings.database_url = SecretStr(
        base.update_query_dict({"ssl": "verify-full"}).render_as_string(
            hide_password=False
        )
    )
    with pytest.raises(RuntimeError, match="database_target_sha256"):
        acceptance.frozen_state(
            path,
            acceptance.experiment_manifest(settings, "independent_acceptance", root),
        )


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+asyncpg://user:private@:5432/base",
        "postgresql+asyncpg://user:private@localhost/base",
        "postgresql+asyncpg://localhost:5432/base",
    ],
)
def test_connection_target_must_not_depend_on_environment(prepared, url):
    root, settings, identity, path = prepared
    settings.database_url = SecretStr(url)
    with pytest.raises(ValueError, match="ACCEPTANCE_DSN_TARGET_REQUIRED"):
        acceptance.experiment_manifest(settings, "independent_acceptance", root)


def test_query_override_main_refuses_before_manifest_guard_or_database(
    tmp_path, monkeypatch
):
    settings = Settings(
        database_url=SecretStr(
            "postgresql+asyncpg://user:private@localhost:5432/base?database=production"
        )
    )
    monkeypatch.setattr(acceptance, "Settings", lambda **kwargs: settings)

    def forbidden(*args, **kwargs):
        pytest.fail("query override must fail before manifest or external resources")

    for name in (
        "experiment_manifest",
        "ProviderGuard",
        "create_db_engine",
        "create_app",
    ):
        monkeypatch.setattr(acceptance, name, forbidden)
    with pytest.raises(ValueError, match="ACCEPTANCE_DSN_QUERY_REJECTED"):
        asyncio.run(
            acceptance.main(
                Namespace(
                    database="new_acceptance",
                    state=tmp_path / "state",
                    prepare_only=True,
                    guard=None,
                )
            )
        )
    assert not (tmp_path / "state").exists()


@pytest.mark.parametrize(
    "change",
    [
        "head",
        "dirty",
        "working_tree",
        "lock",
        "cases",
        "csv",
        "model",
        "database",
        "endpoint",
        "protocol",
    ],
)
def test_changed_identity_refuses_existing_state_without_overwriting(
    prepared, change, monkeypatch
):
    root, settings, identity, path = prepared
    manifest = acceptance.experiment_manifest(settings, "independent_acceptance", root)
    acceptance.frozen_state(path, manifest)
    before = path.read_bytes()
    if change in {"head", "dirty", "working_tree"}:
        identity[
            {
                "head": "git_head",
                "dirty": "dirty",
                "working_tree": "working_tree_sha256",
            }[change]
        ] = False if change == "dirty" else "changed"
    if change in {"lock", "cases", "csv"}:
        relative = {
            "lock": "backend/uv.lock",
            "cases": "backend/tests/fixtures/evaluations/sales_cases.json",
            "csv": "backend/tests/fixtures/evaluations/sales.csv",
        }[change]
        (root / relative).write_text("changed", encoding="utf-8")
    if change == "model":
        settings.bailian_chat_model = "different-model"
    if change == "endpoint":
        settings.bailian_base_url += "/different"
    if change == "protocol":
        monkeypatch.setattr(acceptance, "PROTOCOL_VERSION", "changed")
    updated = acceptance.experiment_manifest(
        settings,
        "different_acceptance" if change == "database" else "independent_acceptance",
        root,
    )
    with pytest.raises(RuntimeError, match="ACCEPTANCE_MANIFEST_MISMATCH"):
        acceptance.frozen_state(path, updated)
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "serialized,code",
    [
        ('{"run_id":"old-160-task-run"}', "ACCEPTANCE_LEGACY_STATE"),
        ("invalid-json", "ACCEPTANCE_STATE_INVALID"),
        ('{"manifest":[]}', "ACCEPTANCE_MANIFEST_INVALID"),
    ],
)
def test_legacy_state_is_preserved_and_rejected(prepared, serialized, code):
    root, settings, identity, path = prepared
    path.write_text(serialized, encoding="utf-8")
    before = path.read_bytes()
    with pytest.raises(RuntimeError, match=code):
        acceptance.frozen_state(
            path,
            acceptance.experiment_manifest(settings, "independent_acceptance", root),
        )
    assert path.read_bytes() == before


def test_prepare_only_does_not_open_guard_database_or_application(
    tmp_path, monkeypatch
):
    def forbidden(*args, **kwargs):
        pytest.fail("prepare-only must not create external resources")

    manifest = {"protocol_version": "test", "database": "new_acceptance"}
    monkeypatch.setattr(
        acceptance, "experiment_manifest", lambda *args: copy.deepcopy(manifest)
    )
    for name in ("ProviderGuard", "create_db_engine", "create_app"):
        monkeypatch.setattr(acceptance, name, forbidden)
    args = Namespace(
        database="new_acceptance",
        state=tmp_path / "prepared",
        prepare_only=True,
        guard=None,
    )
    asyncio.run(acceptance.main(args))
    asyncio.run(acceptance.main(args))
    assert json.loads((args.state / "results.json").read_text(encoding="utf-8")) == {
        "manifest": manifest
    }


def test_legacy_main_refuses_before_guard_or_database(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("legacy identity must fail before external resources")

    monkeypatch.setattr(
        acceptance, "experiment_manifest", lambda *args: {"protocol_version": "test"}
    )
    for name in ("ProviderGuard", "create_db_engine", "create_app"):
        monkeypatch.setattr(acceptance, name, forbidden)
    state = tmp_path / "legacy"
    state.mkdir()
    (state / "results.json").write_text("{}", encoding="utf-8")
    with pytest.raises(RuntimeError, match="ACCEPTANCE_LEGACY_STATE"):
        asyncio.run(
            acceptance.main(
                Namespace(
                    database="new_acceptance",
                    state=state,
                    prepare_only=False,
                    guard=Path("never-open"),
                )
            )
        )
