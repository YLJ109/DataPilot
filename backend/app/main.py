import asyncio
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.checkpoint import open_checkpointer
from app.core.config import Settings
from app.core.database import create_db_engine
from app.core.exception_handlers import install_error_handlers
from app.core.request_log import RequestLog
from app.modules.analytics.router import router as analytics_router
from app.modules.artifacts import models as artifact_models  # noqa: F401
from app.modules.artifacts.upload_limits import UploadBodyLimit
from app.modules.dashboards.router import router as dashboards_router
from app.modules.datasets.router import router as datasets_router
from app.modules.evaluations.router import router as evaluations_router
from app.modules.identity.router import router as identity_router
from app.modules.knowledge import models as knowledge_models  # noqa: F401
from app.modules.knowledge.api.router import router as knowledge_router
from app.modules.organizations.router import router as organizations_router
from app.modules.reports.router import router as reports_router
from app.modules.sources.router import router as sources_router
from app.modules.tasks.router import router as tasks_router
from app.modules.tasks.worker import WorkerLoop
from app.modules.workflows.router import router as workflows_router


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings if settings is not None else Settings()
    show_docs = settings.environment != "production"

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine = create_db_engine(settings.database_url.get_secret_value())
        worker: WorkerLoop | None = None
        resources = AsyncExitStack()

        try:
            async with engine.connect() as connection:
                await connection.execute(text("SELECT 1"))

            app.state.db_engine = engine
            app.state.session_factory = async_sessionmaker(
                engine,
                expire_on_commit=False,
            )

            if settings.worker_enabled:
                import sys

                if sys.platform == "win32":
                    raise RuntimeError(
                        "Windows 请设置 WORKER_ENABLED=false，并使用 python -m app.worker 启动独立 worker"
                    )
                # checkpointer 只在跑 worker 时打开：API-only 启动不建它的表
                checkpointer = await resources.enter_async_context(
                    open_checkpointer(settings)
                )
                app.state.checkpointer = checkpointer
                worker = WorkerLoop(app.state.session_factory, settings, checkpointer)
                worker.start()
                app.state.worker = worker

            yield
        finally:
            if worker is not None:
                await worker.stop()
            await resources.aclose()
            await engine.dispose()

    app = FastAPI(
        title=settings.app_name,
        lifespan=lifespan,
        docs_url="/docs" if show_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if show_docs else None,
    )

    app.state.settings = settings
    app.add_middleware(UploadBodyLimit, max_bytes=settings.upload_max_bytes + 65_536)
    app.add_middleware(RequestLog)
    install_error_handlers(app)
    app.include_router(identity_router)
    app.include_router(datasets_router)
    app.include_router(dashboards_router)
    app.include_router(analytics_router)
    app.include_router(knowledge_router)
    app.include_router(tasks_router)
    app.include_router(reports_router)
    app.include_router(evaluations_router)
    app.include_router(sources_router)
    app.include_router(workflows_router)
    app.include_router(organizations_router)

    @app.get("/health", include_in_schema=False)
    async def health():
        return {"status": "ok"}

    @app.get("/ready", include_in_schema=False)
    async def ready(request: Request):
        engine = getattr(request.app.state, "db_engine", None)
        if engine is None:
            return JSONResponse({"status": "unavailable"}, status_code=503)
        try:
            async with asyncio.timeout(2), engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
        except Exception:
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return {"status": "ready"}

    return app
