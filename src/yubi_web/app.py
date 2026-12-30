"""FastAPI application factory (WEBAPP.md sections 1, 4, 5).

create_app() builds the app; the module-level `app` is what `make web` serves
(`uvicorn yubi_web.app:app`).  Middleware: body limits enforced before parsing
and security headers on EVERY response -- security is registered last so it
is the outermost wrapper and also decorates the body-limit middleware's own
413 responses.

W1 mounts no static files: with no static/ directory the catch-all mount is
skipped and unmatched paths get the contract-shaped 404.  When W3 adds
static/index.html, the mount activates here with no other change.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException

from yubi_bond.errors import SolverError, YubiError
from yubi_bond.spec import CLIInputError

from .routes_batch import router as batch_router
from .routes_core import router as core_router
from .routes_corpus import router as corpus_router
from .routes_curves import router as curves_router
from .routes_data import router as data_router
from .routes_pricing import router as pricing_router
from .schemas import MAX_BODY_BYTES

logger = logging.getLogger("yubi_web")

#: Section 5: every response carries these (tests assert exact values).
_SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


def _error_body(type_name: str, message: str) -> dict:
    """The one error shape from section 4: {"error": {"type", "message"}}."""
    return {"error": {"type": type_name, "message": message}}


class BodyLimitMiddleware:
    """Enforce MAX_BODY_BYTES before any parsing (section 5).

    A POST body is read here once, size-checked incrementally, cached in the
    scope ("yubi_body") and replayed to the app; oversized requests get a
    direct 413 without the body ever reaching a route or a parser.  The
    Content-Length pre-check rejects honest oversized clients before reading
    anything; the incremental check covers chunked bodies and lying headers.
    """

    def __init__(self, app, max_bytes: int = MAX_BODY_BYTES) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        size = _as_int(_header_value(scope, b"content-length"))
        if size is not None and size > self.max_bytes:
            await _send_413(scope, receive, send, self.max_bytes)
            return

        if scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return

        body = b""
        while True:
            message = await receive()
            if message["type"] != "http.request":
                break  # client disconnected mid-body: cache what arrived
            body += message.get("body", b"")
            if len(body) > self.max_bytes:
                await _send_413(scope, receive, send, self.max_bytes)
                return
            if not message.get("more_body", False):
                break

        scope["yubi_body"] = body
        delivered = False

        async def replay():
            nonlocal delivered
            if delivered:
                return {"type": "http.disconnect"}
            delivered = True
            return {"type": "http.request", "body": body, "more_body": False}

        await self.app(scope, replay, send)


class SecurityHeadersMiddleware:
    """Add the section-5 security headers to every response that lacks them."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in _SECURITY_HEADERS.items():
                    if name not in headers:
                        headers[name] = value
            await send(message)

        await self.app(scope, receive, send_with_headers)


def _header_value(scope: dict, name: bytes) -> Optional[bytes]:
    for key, value in scope.get("headers", []):
        if key == name:
            return value
    return None


def _as_int(raw: Optional[bytes]) -> Optional[int]:
    if raw is None:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


async def _send_413(scope, receive, send, max_bytes: int) -> None:
    response = JSONResponse(
        status_code=413,
        content=_error_body("BodyTooLargeError", f"request body exceeds {max_bytes} bytes"),
    )
    await response(scope, receive, send)


def _register_error_handlers(app: FastAPI) -> None:
    """Section 4: every error leaves as {"error": {"type", "message"}}.

    The most specific registered class wins (Starlette semantics):
    SolverError -> 409 (valid input, no solution); the rest of the engine's
    YubiError family and CLI input errors -> 422; anything unexpected -> 500
    with the traceback logged server-side only.
    """

    @app.exception_handler(SolverError)
    async def _solver_error(request: Request, exc: SolverError):
        return JSONResponse(status_code=409, content=_error_body("SolverError", str(exc)))

    @app.exception_handler(YubiError)
    async def _yubi_error(request: Request, exc: YubiError):
        return JSONResponse(
            status_code=422, content=_error_body(type(exc).__name__, str(exc))
        )

    @app.exception_handler(CLIInputError)
    async def _cli_input_error(request: Request, exc: CLIInputError):
        return JSONResponse(
            status_code=422, content=_error_body("CLIInputError", str(exc))
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError):
        errors = exc.errors()
        first = errors[0].get("msg", "invalid request") if errors else "invalid request"
        return JSONResponse(
            status_code=422, content=_error_body("RequestValidationError", str(first))
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException):
        # 404/405 etc. keep their status but carry the contract shape.
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_body(type(exc).__name__, str(exc.detail)),
        )

    @app.exception_handler(Exception)
    async def _internal_error(request: Request, exc: Exception):
        # Traceback to the server log only; the client gets a bare 500.
        logger.exception("unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content=_error_body("InternalError", "internal error"))


def create_app() -> FastAPI:
    """Build the application (section 1).  `make web` serves the module-level app."""
    app = FastAPI(
        title="yubi-bond API",
        # No Swagger UI / ReDoc: both load assets from a CDN, and section 1
        # forbids external URLs.  The local OpenAPI schema stays available.
        docs_url=None,
        redoc_url=None,
        openapi_url="/openapi.json",
    )
    _register_error_handlers(app)
    # Security headers are added LAST: they become the outermost wrapper and
    # also decorate the body-limit middleware's own 413 responses.
    app.add_middleware(BodyLimitMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)
    app.include_router(core_router)
    app.include_router(corpus_router)
    app.include_router(pricing_router)
    app.include_router(batch_router)
    app.include_router(curves_router)
    app.include_router(data_router)

    static_dir = Path(__file__).resolve().parent / "static"
    if static_dir.is_dir():  # W3 creates static/; W1 skips the mount entirely
        from starlette.staticfiles import StaticFiles

        app.mount("/", StaticFiles(directory=str(static_dir), html=True), name="static")
    return app


#: `make web` runs: uvicorn yubi_web.app:app
app = create_app()