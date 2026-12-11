"""显式付费验收：独立数据库、合成资料、累计授权计数，不读取开发任务队列。

在 backend 运行 python -m scripts.acceptance --state <库外结果目录> --guard <授权计数文件>。
数据库须预先迁移，名称必须包含 acceptance，凭据沿用当前环境，不落入结果文件。
"""

import argparse
import asyncio
import json
import selectors
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlparse
from uuid import UUID

import httpx
import httpx2
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.checkpoint import open_checkpointer
from app.core.config import Settings
from app.core.database import create_db_engine
from app.main import create_app
from app.modules.datasets.worker import run_batch
from app.modules.evaluations.scoring import INFRASTRUCTURE_ERRORS
from app.modules.knowledge.services.indexing import build_index
from app.modules.tasks.models import AnalysisTask
from app.modules.tasks.repository import ClaimedTask
from app.modules.tasks.worker import _execute


def write_json(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    temporary.replace(path)


def is_infrastructure_failure(error_code):
    return error_code in INFRASTRUCTURE_ERRORS


async def run_jobs(coroutines):
    running_jobs = [asyncio.create_task(job) for job in coroutines]
    try:
        await asyncio.gather(*running_jobs)
    finally:
        # gather首个异常不会自动等待其余任务；放锁前必须结束所有发送者。
        for running_job in running_jobs:
            if not running_job.done():
                running_job.cancel()
        await asyncio.gather(*running_jobs, return_exceptions=True)


class ProviderGuard:
    def __init__(self, path, host):
        self.path, self.host = path.resolve(strict=True), host
        self._lock_file = self.path.with_name(self.path.name + ".lock").open("a+b")
        self._locked = False
        try:
            self._lock_file.seek(0, 2)
            if not self._lock_file.tell():
                self._lock_file.write(b"\0")
                self._lock_file.flush()
            self._lock_file.seek(0)
            if sys.platform == "win32":
                import msvcrt
                msvcrt.locking(self._lock_file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._locked = True
        except OSError:
            self._lock_file.close()
            raise RuntimeError("ACCEPTANCE_GUARD_IN_USE: 同一授权文件已有验收进程，禁止并发") from None
        try:
            self.state = json.loads(self.path.read_text(encoding="utf-8"))
        except BaseException:
            self.close()
            raise
        self.lock = asyncio.Lock()

    def close(self):
        handle = getattr(self, "_lock_file", None)
        if handle is None or handle.closed:
            return
        try:
            if self._locked:
                handle.seek(0)
                if sys.platform == "win32":
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            self._locked = False
            handle.close()

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass

    def wrap(self, original):
        async def send(client, request, *args, **kwargs):
            if request.url.host != self.host:
                return await original(client, request, *args, **kwargs)
            if not self._locked:
                raise RuntimeError("ACCEPTANCE_GUARD_CLOSED")
            if request.url.path.endswith("/embeddings"):
                kind = "embedding"
            elif request.url.path.endswith("/chat/completions"):
                kind = "chat"
            else:
                raise RuntimeError("验收不允许未登记的供应商接口")
            async with self.lock:
                limit = self.state["authorization"][f"cumulative_{kind}_limit"]
                if self.state["calls"][kind] >= limit:
                    raise RuntimeError("AUTHORIZED_CALL_LIMIT_REACHED")
                self.state["calls"][kind] += 1
                entry = {"kind": kind, "number": self.state["calls"][kind],
                         "started": datetime.now(UTC).isoformat()}
                self.state["requests"].append(entry)
                write_json(self.path, self.state)
            try:
                response = await original(client, request, *args, **kwargs)
                entry["status"] = response.status_code
                await response.aread()
                if response.is_success:
                    entry["usage"] = response.json().get("usage")
                return response
            except BaseException as error:
                entry["error_type"] = type(error).__name__
                raise
            finally:
                # close后锁可能已由另一进程取得；预留计数已持久，不回写旧快照。
                if self._locked:
                    write_json(self.path, self.state)
        return send


async def main(args):
    base = Settings(worker_enabled=False)
    url = make_url(base.database_url.get_secret_value()).set(database=args.database)
    if "acceptance" not in args.database or not args.database.replace("_", "").isalnum():
        raise ValueError("仅允许独立 acceptance 数据库")
    args.state.mkdir(parents=True, exist_ok=True)
    result_path = args.state / "results.json"
    state = json.loads(result_path.read_text(encoding="utf-8")) if result_path.exists() else {}
    settings = base.model_copy(update={"database_url": url.render_as_string(hide_password=False),
                                       "storage_dir": args.state / "storage"})
    # model_copy 不重新解析 SecretStr；显式构造以保持凭据类型。
    from pydantic import SecretStr
    settings.database_url = SecretStr(url.render_as_string(hide_password=False))
    engine = create_db_engine(settings.database_url.get_secret_value())
    factory = async_sessionmaker(engine, expire_on_commit=False)
    app = create_app(settings)
    app.state.session_factory = factory
    try:
        guard = ProviderGuard(args.guard, urlparse(settings.bailian_base_url).hostname)
    except BaseException:
        await engine.dispose()
        raise

    async def request(client, method, path, **kwargs):
        response = await client.request(method, "/api/v1" + path, **kwargs)
        if response.status_code >= 400:
            raise RuntimeError(f"验收接口失败 {method} {path}: {response.status_code} {response.text[:400]}")
        return response.json()

    async def execute_target(identifier, saver):
        async with factory() as session, session.begin():
            task = await session.scalar(select(AnalysisTask).where(
                AnalysisTask.id == UUID(identifier)).with_for_update())
            if str(task.owner_id) != state["owner_id"]:
                raise RuntimeError("验收任务归属不符")
            recoverable = (task.status == "running" and task.lease_expires_at is not None
                           and task.lease_expires_at < datetime.now(UTC))
            if task.status != "pending" and not recoverable:
                return task.status
            task.status = "running"
            task.fencing_token += 1
            task.attempt_count += 1
            task.lease_owner = "acceptance-only"
            task.lease_expires_at = datetime.now(UTC) + timedelta(seconds=settings.worker_lease_seconds)
            task.started_at = task.started_at or datetime.now(UTC)
            claim = ClaimedTask(task.id, task.owner_id, task.dataset_id, task.question,
                                task.fencing_token, task.attempt_count)
        await _execute(factory, settings, claim, saver)
        async with factory() as session:
            return (await session.get(AnalysisTask, claim.id)).status

    try:
        with patch.object(httpx2.AsyncClient, "send", guard.wrap(httpx2.AsyncClient.send)):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                    base_url="http://127.0.0.1:8000", headers={"Origin": "http://127.0.0.1:5173"}) as client:
                identity = {"email": "complete-acceptance@example.com", "password": "Synthetic-2026!"}
                if "owner_id" not in state:
                    user = await request(client, "POST", "/auth/register", json=identity)
                    state["owner_id"] = str(user["id"])
                    write_json(result_path, state)
                await request(client, "POST", "/auth/login", json=identity)
                if "version_id" not in state:
                    dataset = await request(client, "POST", "/datasets", json={"name": "完整验收合成销售"})
                    version = await request(client, "POST", f"/datasets/{dataset['id']}/versions",
                        files={"file": ("sales.csv", Path("tests/fixtures/evaluations/sales.csv").read_bytes(), "text/csv")})
                    state.update(dataset_id=dataset["id"], version_id=version["id"])
                    write_json(result_path, state)
                await run_batch(engine, settings.storage_dir, UUID(state["version_id"]))
                if "knowledge_id" not in state:
                    content = ("# 合成销售口径\n币种人民币CNY。订单日期为日期列，金额是销售额。"
                        "净额=金额-退款-优惠，订单按订单标识去重，客单价=净额/订单数，退款金额率=退款/销售额。"
                        "零分母不适用。第二季度2026-04-01至2026-06-30，第三季度2026-07-01至2026-09-30。"
                        "按明确过滤条件筛选，未指定状态则包含所有状态。可以按区域和产品分组。"
                        "不推断因果，不得归因为营销或市场。合成资料仅供验收，不代表真实业务。")
                    knowledge = await request(client, "POST", "/knowledge/documents", data={
                        "title": "完整验收口径", "source_description": "合成财务规则",
                        "business_scope": "合成销售", "valid_from": "2026-01-01T00:00:00Z",
                        "dataset_id": state["dataset_id"]},
                        files={"file": ("rules.md", content.encode(), "text/markdown")})
                    state["knowledge_id"] = knowledge["version_id"]
                    write_json(result_path, state)
                    await request(client, "POST", f"/knowledge/versions/{state['knowledge_id']}/review",
                                  json={"action": "confirm_reference", "confirmed": True, "note": "合成验收资料"})
                if not state.get("index_ready"):
                    async with factory() as session:
                        await build_index(session, UUID(state["owner_id"]), UUID(state["knowledge_id"]), settings)
                    state["index_ready"] = True
                    write_json(result_path, state)
                async with open_checkpointer(settings) as saver:
                    if "e2e_id" not in state:
                        task = await request(client, "POST", "/tasks", json={
                            "question": "比较2026年第二季度(4月1日至6月30日)与第三季度(7月1日至9月30日)人民币销售额，金额列直接求和，不扣退款和优惠，不过滤状态，按区域分组；引用所选口径，不推断原因。",
                            "dataset_id": state["dataset_id"], "dataset_version_id": state["version_id"],
                            "knowledge_version_ids": [state["knowledge_id"]]}, headers={"Idempotency-Key": "complete-e2e-20261210"})
                        state["e2e_id"] = task["id"]
                        write_json(result_path, state)
                    await execute_target(state["e2e_id"], saver)
                    task = await request(client, "GET", "/tasks/" + state["e2e_id"])
                    if task["status"] == "awaiting_approval":
                        plan = task["plan"]
                        if (plan["metric_kind"] != "sales" or plan["filters"] or
                                plan["baseline"] != {"start": "2026-04-01", "end": "2026-06-30"} or
                                plan["comparison"] != {"start": "2026-07-01", "end": "2026-09-30"}):
                            raise RuntimeError("模型计划不符合明确需求，拒绝自动确认")
                        await request(client, "POST", f"/tasks/{task['id']}/approve", json={"revision": task["plan_revision"]})
                        await execute_target(task["id"], saver)
                    task = await request(client, "GET", "/tasks/" + state["e2e_id"])
                    state["e2e"] = {"status": task["status"], "error": task["error_code"], "usage": task["usage"]}
                    if task["status"] != "succeeded":
                        state["e2e"]["steps"] = task["steps"]
                        write_json(result_path, state)
                        raise RuntimeError("新任务整链路未通过，先修复再运行题集")
                    report = await request(client, "GET", "/reports/" + task["result"]["report_id"])
                    calculation = report["content"]["calculation"]
                    assert calculation["baseline_total"] == "300.00" and calculation["comparison_total"] == "200.00"
                    write_json(result_path, state)
                    if args.e2e_only:
                        return
                    if "suite_id" not in state:
                        fixture = json.loads(Path("tests/fixtures/evaluations/sales_cases.json").read_text(encoding="utf-8"))
                        async with factory() as session:
                            from app.modules.knowledge.repository import list_chunks
                            chunks, _ = await list_chunks(session, UUID(state["knowledge_id"]), 1, 100)
                            evidence_ids = [str(item.id) for item in chunks]
                        cases = []
                        for raw in fixture["cases"]:
                            case = dict(raw)
                            expected_error = case.pop("expected_error", None)
                            if expected_error:
                                case.update(expected_error_code="calculation_failed", expected_error_message=expected_error)
                            case.update(dataset_id=state["dataset_id"], dataset_version_id=state["version_id"],
                                        knowledge_version_ids=[state["knowledge_id"]], compare_rag=True)
                            case["plan"]["evidence_ids"] = evidence_ids
                            cases.append(case)
                        suite = await request(client, "POST", "/evaluations", json={"name": fixture["name"] + "真实对照", "cases": cases})
                        state["suite_id"] = suite["id"]
                        write_json(result_path, state)
                    run = await request(client, "POST", f"/evaluations/{state['suite_id']}/runs", headers={"Idempotency-Key": "complete-matrix-20261210"})
                    state["run_id"] = run["id"]
                    write_json(result_path, state)
                    semaphore = asyncio.Semaphore(2)

                    async def job(item):
                        async with semaphore:
                            if (args.state / "STOP").exists():
                                return
                            current = await request(client, "GET", "/tasks/" + item["task_id"])
                            infrastructure_failure = is_infrastructure_failure(current["error_code"])
                            retry = args.retry_failed or (args.retry_infrastructure and infrastructure_failure)
                            if current["status"] == "failed" and retry and current["model_call_count"] < settings.task_max_model_calls:
                                await request(client, "POST", f"/tasks/{item['task_id']}/retry")
                            elif current["status"] not in {"pending", "running"}:
                                return
                            status = await execute_target(item["task_id"], saver)
                            if status == "failed":
                                current = await request(client, "GET", "/tasks/" + item["task_id"])
                                if current["error_code"] in INFRASTRUCTURE_ERRORS | {"analysis_not_executed", "model_input_limit",
                                        "pricing_unavailable", "structured_response_missing"}:
                                    (args.state / "STOP").write_text(current["error_code"], encoding="utf-8")
                            print(json.dumps({**item, "status": status, "calls": guard.state["calls"]}), flush=True)
                    selected_jobs = run["jobs"][:args.max_jobs] if args.max_jobs else run["jobs"]
                    if args.task_id:
                        if not set(args.task_id) <= {item["task_id"] for item in run["jobs"]}:
                            raise ValueError("仅允许选择当前验收题集内的任务")
                        selected_jobs = [item for item in selected_jobs if item["task_id"] in args.task_id]
                    await run_jobs(job(item) for item in selected_jobs)
                    state["matrix"] = await request(client, "GET", "/evaluations/runs/" + run["id"])
                    write_json(result_path, state)
    finally:
        try:
            state["calls"] = guard.state["calls"]
            write_json(result_path, state)
            await engine.dispose()
            print(json.dumps({"calls": state["calls"], "e2e": state.get("e2e", {}).get("status"),
                              "run_id": state.get("run_id")}), flush=True)
        finally:
            guard.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", default="datapilot_acceptance_20261210")
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--guard", type=Path, required=True)
    parser.add_argument("--e2e-only", action="store_true")
    parser.add_argument("--retry-failed", action="store_true")
    parser.add_argument("--retry-infrastructure", action="store_true",
                        help="仅重试连接/服务故障，不重试数值、结论或正确拒绝结果")
    parser.add_argument("--max-jobs", type=int, default=0)
    parser.add_argument("--task-id", action="append", default=[], help="仅执行当前题集内指定任务，可重复设置")
    args = parser.parse_args()
    if sys.platform == "win32":
        with asyncio.Runner(loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector())) as runner:
            runner.run(main(args))
    else:
        asyncio.run(main(args))
