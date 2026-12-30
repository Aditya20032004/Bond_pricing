"""FastAPI application: lifespan probe, CORS, error mapping, static mounts."""
from __future__ import annotations

import asyncio
import os
import subprocess
import time
import traceback
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.cors import CORSMiddleware

from yubi_bond.errors import (
    CalendarCoverageError,
    PricingError,
    ScheduleError,
    SolverError,
    YubiError,
)

from . import config
from .adapter import EngineTimeout, FeatureNotImplemented, build_capabilities
from .routes import router

ERROR_STATUS_BY_TYPE: dict[type, int] = {
    ScheduleError: 422,
    CalendarCoverageError: 422,
    PricingError: 422,
    SolverError: 422,
}


def _resolve_git_sha() -> str:
    env_sha = os.environ.get(config.GIT_COMMIT_SHA_ENV)
    if env_sha and env_sha.strip():
        return env_sha.strip()
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=config.REPO_ROOT, capture_output=True, text=True, timeout=5,
        )
        if completed.returncode == 0 and completed.stdout.strip():
            return completed.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return "uncommitted"


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.started_monotonic = time.monotonic()
    app.state.git_commit_sha = _resolve_git_sha()
    app.state.capabilities = build_capabilities()
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title="yubi-challenge API",
        version="1.0.0",
        description="HTTP adapter over the high-precision yubi_bond bond pricing engine",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.cors_origins(),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(router)

    @app.exception_handler(RequestValidationError)
    async def _validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        details = [
            {"loc": [str(part) for part in item.get("loc", ())], "msg": item.get("msg"), "type": item.get("type")}
            for item in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={"error": {"type": "validation_error", "message": "request failed schema validation", "details": details}},
        )

    @app.exception_handler(YubiError)
    async def _engine_error_handler(request: Request, exc: YubiError) -> JSONResponse:
        status = ERROR_STATUS_BY_TYPE.get(type(exc), 400)
        return JSONResponse(
            status_code=status,
            content={"error": {"type": type(exc).__name__, "message": str(exc)}},
        )

    @app.exception_handler(ValueError)
    async def _value_error_handler(request: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"error": {"type": "invalid_input", "message": str(exc)}},
        )

    @app.exception_handler(FeatureNotImplemented)
    async def _not_implemented_handler(request: Request, exc: FeatureNotImplemented) -> JSONResponse:
        return JSONResponse(
            status_code=501,
            content={"error": {"type": "not_implemented", "feature": exc.feature, "explanation": exc.explanation}},
        )

    @app.exception_handler(EngineTimeout)
    async def _engine_timeout_handler(request: Request, exc: EngineTimeout) -> JSONResponse:
        return JSONResponse(status_code=504, content={"error": {"type": "timeout", "message": str(exc)}})

    @app.exception_handler(asyncio.TimeoutError)
    async def _asyncio_timeout_handler(request: Request, exc: asyncio.TimeoutError) -> JSONResponse:
        return JSONResponse(
            status_code=504,
            content={"error": {"type": "timeout", "message": "operation exceeded its time budget"}},
        )

    @app.exception_handler(Exception)
    async def _unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
        traceback.print_exc()
        return JSONResponse(
            status_code=500,
            content={"error": {"type": "internal_error", "message": "unexpected server error; see server logs"}},
        )

    if config.LEGACY_DOCS_DIR.is_dir():
        app.mount("/legacy-docs", StaticFiles(directory=str(config.LEGACY_DOCS_DIR), html=True), name="legacy-docs")

    @app.get("/legacy-report", include_in_schema=False)
    def legacy_report() -> Any:
        if not config.LEGACY_REPORT_PATH.exists():
            return JSONResponse(
                status_code=404,
                content={"error": {"type": "not_found", "message": "out/report.html not present"}},
            )
        return FileResponse(config.LEGACY_REPORT_PATH)

    if config.WEB_DIST_DIR.is_dir():
        index_path = config.WEB_DIST_DIR / "index.html"

        class _SPAStaticFiles(StaticFiles):
            async def get_response(self, path: str, scope: Any) -> Any:
                response = await super().get_response(path, scope)
                if response.status_code == 404 and index_path.exists():
                    reserved = path.startswith("api/") or path.startswith("legacy-") or path.startswith("docs")
                    reserved = reserved or path in ("openapi.json", "docs", "redoc")
                    if not reserved:
                        return FileResponse(index_path)
                return response

        app.mount("/", _SPAStaticFiles(directory=str(config.WEB_DIST_DIR), html=True), name="spa")
    else:
        @app.get("/", include_in_schema=False)
        def root_index() -> dict[str, Any]:
            return {
                "service": "yubi-challenge API adapter over src/yubi_bond",
                "adapter_mode": "direct-import",
                "links": {
                    "openapi_docs": "/docs",
                    "health": "/api/health",
                    "capabilities": "/api/capabilities",
                    "samples": "/api/samples",
                    "legacy_docs": "/legacy-docs" if config.LEGACY_DOCS_DIR.is_dir() else None,
                    "legacy_report": "/legacy-report" if config.LEGACY_REPORT_PATH.exists() else None,
                },
                "note": "src/web/dist not built yet; the React/Three.js frontend mounts here once compiled",
            }

    return app


app = create_app()