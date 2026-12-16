"""FastAPI app factory. Route modules in app/api/routes/<feature>.py are auto-included.

Security (PRODUCTION_PLAN §A2): loopback-only Host header (DNS-rebinding guard), Origin allow-list
(chrome-extension://, the desktop app, local dev), CORS for allowed origins, and a bearer token on
every route except /pair, /health and the WebSocket (which authenticates itself).
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api import routes as routes_pkg
from app.api.common import (
    ENGINE_VERSION,
    ApiError,
    EngineConfig,
    EngineContext,
    build_context,
    error_response,
    require_auth,
)

API_PREFIX = "/api/v1"
PUBLIC_ROUTERS = {"pair", "health", "ws"}
WORKER_ROUTERS = {"pair", "health", "worker"}  # all a `--worker` engine serves (8B)  # no REST bearer dependency (ws authenticates itself)

_ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]", "testserver"}
_LOCAL_ORIGIN = re.compile(r"^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$")
_EXT_ORIGIN = re.compile(r"^chrome-extension://([a-p]{32})$")
# Electron desktop app: packaged builds load file:// (Origin "null") or a custom app:// scheme.
_DESKTOP_ORIGINS = {"null", "file://", "app://lla"}

_STATUS_CODES = {
    400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found",
    405: "method_not_allowed", 409: "conflict", 413: "payload_too_large",
    422: "validation_error", 501: "not_implemented",
}


def discover_routers() -> list[tuple[str, APIRouter]]:
    """Find every `app/api/routes/<name>.py` that exposes `router`."""
    import importlib
    import pkgutil

    found: list[tuple[str, APIRouter]] = []
    for info in sorted(pkgutil.iter_modules(routes_pkg.__path__), key=lambda i: i.name):
        if info.name.startswith("_"):
            continue
        mod = importlib.import_module(f"{routes_pkg.__name__}.{info.name}")
        router = getattr(mod, "router", None)
        if isinstance(router, APIRouter):
            found.append((info.name, router))
    return found


class OriginGuard:
    """Pure-ASGI middleware: Host + Origin allow-list, CORS headers, preflight, PNA."""

    def __init__(self, app: ASGIApp, config: EngineConfig) -> None:
        self.app = app
        self.config = config

    def origin_allowed(self, origin: str) -> bool:
        if origin in _DESKTOP_ORIGINS or origin in self.config.extra_origins:
            return True
        if _LOCAL_ORIGIN.match(origin):
            return True
        m = _EXT_ORIGIN.match(origin)
        if m:
            ids = self.config.allowed_extension_ids
            return not ids or m.group(1) in ids
        return False

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        host = headers.get("host", "")
        hostname = host.rsplit(":", 1)[0] if not host.endswith("]") else host
        origin = headers.get("origin")
        problem: tuple[str, str] | None = None
        if hostname not in _ALLOWED_HOSTS and not self.config.worker_mode:  # a worker is reached by its LAN address
            problem = ("bad_host", f"Host {host!r} is not allowed")
        elif origin is not None and not self.origin_allowed(origin):
            problem = ("origin_not_allowed", f"Origin {origin!r} is not allowed")
        if problem:
            if scope["type"] == "websocket":
                await receive()
                return await send({"type": "websocket.close", "code": 1008})
            resp = error_response(403, *problem)
            return await resp(scope, receive, send)
        if origin is None or scope["type"] == "websocket":
            return await self.app(scope, receive, send)
        cors = [
            (b"access-control-allow-origin", origin.encode()),
            (b"vary", b"Origin"),
        ]
        if scope["method"] == "OPTIONS" and "access-control-request-method" in headers:
            cors += [
                (b"access-control-allow-methods", b"GET, POST, PUT, DELETE, OPTIONS"),
                (b"access-control-allow-headers", b"Authorization, Content-Type"),
                (b"access-control-max-age", b"600"),
            ]
            if headers.get("access-control-request-private-network") == "true":
                cors.append((b"access-control-allow-private-network", b"true"))
            return await _preflight(cors)(scope, receive, send)

        async def send_cors(message: Message) -> None:
            if message["type"] == "http.response.start":
                message = {**message, "headers": [*message.get("headers", []), *cors]}
            await send(message)

        await self.app(scope, receive, send_cors)


def _preflight(cors: list[tuple[bytes, bytes]]) -> ASGIApp:
    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 204, "headers": cors})
        await send({"type": "http.response.body", "body": b""})

    return app


def create_app(config: EngineConfig | None = None) -> FastAPI:
    """Build the FastAPI app: context, routers, auth, error handlers, plugins."""
    from app.ai.offline import setup_offline_env

    setup_offline_env(force=False)  # §A13.2 rule 3: no library downloads at runtime
    config = config or EngineConfig.from_env()
    ctx = build_context(config)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        ctx.hub.bind_loop(asyncio.get_running_loop())
        ctx.jobs.start()
        for hook in list(ctx.extras.get("on_start", [])):
            hook()
        try:
            yield
        finally:
            for hook in list(ctx.extras.get("on_stop", [])):
                hook()
            ctx.jobs.stop()

    app = FastAPI(title="Language Learning Engine", version=ENGINE_VERSION, lifespan=lifespan)
    app.state.engine = ctx
    _assemble(app, config)
    return app


def _assemble(app: FastAPI, config: EngineConfig) -> None:
    """Middleware, error handlers and routers (only the worker's for a worker)."""
    app.add_middleware(OriginGuard, config=config)

    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError) -> Any:
        return error_response(exc.status_code, exc.code, exc.message, exc.details, exc.headers)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException) -> Any:
        code = _STATUS_CODES.get(exc.status_code, f"http_{exc.status_code}")
        return error_response(exc.status_code, code, str(exc.detail), headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError) -> Any:
        errors = [
            {"loc": [str(p) for p in e["loc"]], "msg": e["msg"], "type": e["type"]}
            for e in exc.errors()
        ]
        return error_response(422, "validation_error", "Request validation failed",
                              {"errors": errors})

    @app.exception_handler(Exception)
    async def _internal_error(request: Request, exc: Exception) -> Any:
        return error_response(500, "internal", f"{type(exc).__name__}: {exc}")

    api_public = APIRouter(prefix=API_PREFIX)
    api_private = APIRouter(prefix=API_PREFIX, dependencies=[Depends(require_auth)])
    for name, router in discover_routers():
        if config.worker_mode and name not in WORKER_ROUTERS:
            continue
        (api_public if name in PUBLIC_ROUTERS else api_private).include_router(router)
    app.include_router(api_public)
    app.include_router(api_private)


def create_share_app(ctx: EngineContext) -> FastAPI:
    """8B: the app another computer's engine reaches when this one shares its models ("Let other computers use
    this one"): only /worker/*, /pair and /health, with its own pairing code and tokens (`<data>/share/`), so a
    pairing over the network never gives access to this computer's own engine."""
    import dataclasses

    from app.auth import AuthManager

    config = dataclasses.replace(ctx.config, worker_mode=True, dev_token=None)
    share_ctx = dataclasses.replace(ctx, config=config, auth=AuthManager(config.data_dir / "share"))
    app = FastAPI(title="Language Learning Engine (shared)", version=ENGINE_VERSION)
    app.state.engine = share_ctx
    _assemble(app, config)
    return app


__all__ = ["API_PREFIX", "EngineContext", "create_app", "create_share_app", "discover_routers"]
