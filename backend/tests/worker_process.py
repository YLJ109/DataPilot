"""仅供强杀恢复验收的子进程；角色为受控替身，数据库和沙箱是真实服务。"""

import asyncio
import os
import selectors
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.modules.tasks import pipeline  # noqa: E402
from app.modules.tasks.worker import run_once  # noqa: E402


async def main():
    settings = Settings(storage_dir=Path(os.environ["RECOVERY_STORAGE"]), worker_enabled=False)
    schema = os.environ["RECOVERY_SCHEMA"]
    engine = create_async_engine(settings.database_url.get_secret_value(),
        connect_args={"server_settings": {"search_path": schema + ",public"}})
    create_app(settings)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def controlled_role(*args, **kwargs):
        if kwargs["role"] == "analyst":
            if os.environ["RECOVERY_PHASE"] == "crash":
                Path(os.environ["RECOVERY_MARKER"]).touch()
                await asyncio.Event().wait()
            from app.modules.execution import calculator
            result = await kwargs["execute_code"](Path(calculator.__file__).read_text(encoding="utf-8"))
            if result.get("verified") is not True:
                raise RuntimeError("真实沙箱核算失败")
            return {"data": {"title": "强杀恢复合成验收", "claims": [{
                "text": "销售额由{{baseline_total}}变为{{comparison_total}}", "kind": "observation",
                "result_refs": ["baseline_total", "comparison_total"], "evidence_ids": [],
            }]}, "tool_calls": [{"tool": "execute_analysis", "result": result}], "model": "controlled-recovery-fixture"}
        if kwargs["role"] == "verifier":
            return {"data": {"status": "passed", "issues": []}, "model": "controlled-recovery-fixture", "tool_calls": []}
        raise RuntimeError("恢复验收没有授权规划或模型调用")

    pipeline.run_role = controlled_role
    try:
        assert await run_once(factory, settings, "process-recovery-" + os.environ["RECOVERY_PHASE"])
    finally:
        await engine.dispose()


if __name__ == "__main__":
    if sys.platform == "win32":
        with asyncio.Runner(loop_factory=lambda: asyncio.SelectorEventLoop(selectors.SelectSelector())) as runner:
            runner.run(main())
    else:
        asyncio.run(main())
