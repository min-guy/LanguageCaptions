"""Shared helpers for route modules: error shape, engine context, auth dependencies."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import status
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.requests import HTTPConnection

from app.contracts import CONTRACT_VERSION, ErrorResponse
from app.net import NetGateway
from app.net import gateway as default_gateway

if TYPE_CHECKING:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.auth import AuthManager
    from app.hub import SessionHub
    from app.jobs.core import JobQueue
    from app.store.db import Database
    from app.store.repos import DeviceProfileRepo, JobRepo, MediaRepo, SettingsRepo
    from app.store.settings_service import SettingsService

ENGINE_VERSION = "0.0.0"
DEFAULT_TEST_TOKEN = "test-token"


class EventStreamResponse(StreamingResponse):
    """Server-sent events response (text/event-stream)."""
    media_type = "text/event-stream"


class ApiError(Exception):
    """Raise from a route to return an ErrorResponse-shaped JSON body."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details
        self.headers = headers


def error_response(
    status_code: int,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    """JSON error body in the API's ErrorResponse shape."""
    body = ErrorResponse(code=code, message=message, details=details)
    return JSONResponse(
        status_code=status_code, content=body.model_dump(exclude_none=True), headers=headers
    )


def not_implemented() -> JSONResponse:
    return error_response(status.HTTP_501_NOT_IMPLEMENTED, "not_implemented", "not implemented")


NOT_IMPL: dict[int | str, dict[str, Any]] = {
    501: {"model": ErrorResponse, "description": "Not implemented yet"}
}
ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"model": ErrorResponse, "description": "Missing or invalid bearer token"},
    404: {"model": ErrorResponse, "description": "Not found"},
}


@dataclass
class EngineConfig:
    """Engine start-up options (port, data dir, runtime dir…)."""
    data_dir: Path
    dev_token: str | None = None  # always-valid token (tests / dev); env LLA_DEV_TOKEN
    workers: int = 2
    job_retry_interval: float = 15.0
    allowed_extension_ids: frozenset[str] = frozenset()  # empty = any chrome-extension://
    extra_origins: frozenset[str] = frozenset()
    port: int = 0  # filled in by main for Host-header checks (0 = any)
    worker_mode: bool = False  # 8B: serves only compute (ASR/MT/LLM) to another computer's engine on the LAN

    @classmethod
    def from_env(cls, data_dir: Path | None = None) -> EngineConfig:
        from app.store.paths import data_dir as default_data_dir

        ids = os.environ.get("LLA_ALLOWED_EXTENSION_IDS", "")
        extra = os.environ.get("LLA_EXTRA_ORIGINS", "")
        return cls(
            data_dir=data_dir or default_data_dir(),
            dev_token=os.environ.get("LLA_DEV_TOKEN") or None,
            allowed_extension_ids=frozenset(i for i in ids.replace(",", " ").split() if i),
            extra_origins=frozenset(o for o in extra.replace(",", " ").split() if o),
        )


@dataclass
class EngineContext:
    """Everything routes, WS handlers and other workstreams need; lives on `app.state.engine`."""

    config: EngineConfig
    db: Database
    auth: AuthManager
    net: NetGateway
    hub: SessionHub
    jobs: JobQueue
    media: MediaRepo
    job_repo: JobRepo
    prefs: SettingsRepo
    device: DeviceProfileRepo
    settings: SettingsService
    # 3H can plug in the real /offline/status builder; used for the `offline.changed` event.
    offline_status_provider: Any = None
    extras: dict[str, Any] = field(default_factory=dict)  # free slot for other workstreams


def build_context(config: EngineConfig, gateway: NetGateway | None = None) -> EngineContext:
    """Create the EngineContext: database, settings, hub, jobs, media repo."""
    from app.auth import AuthManager
    from app.hub import SessionHub
    from app.jobs.core import JobQueue
    from app.store.db import Database
    from app.store.repos import DeviceProfileRepo, JobRepo, MediaRepo, SettingsRepo
    from app.store.settings_service import SettingsService, machine_id

    gw = gateway or default_gateway
    db = Database(config.data_dir / "app.db")
    prefs = SettingsRepo(db)
    device = DeviceProfileRepo(db, machine_id(config.data_dir))
    settings = SettingsService(prefs, device, config.data_dir)
    gw.set_offline(settings.offline_mode())
    hub = SessionHub()
    job_repo = JobRepo(db)
    jobs = JobQueue(
        job_repo,
        gw,
        on_event=lambda job: hub.publish({"type": "job.progress", "payload": _dump(job)}),
        workers=config.workers,
        retry_interval=config.job_retry_interval,
    )
    ctx = EngineContext(
        config=config,
        db=db,
        auth=AuthManager(config.data_dir, config.dev_token),
        net=gw,
        hub=hub,
        jobs=jobs,
        media=MediaRepo(db),
        job_repo=job_repo,
        prefs=prefs,
        device=device,
        settings=settings,
    )
    jobs.engine = ctx  # job handlers get it as JobContext.engine
    gw.add_listener(lambda flag: publish_offline_changed(ctx, flag))
    from app.plugins import setup_plugins

    setup_plugins(ctx)
    return ctx


def _dump(model: Any) -> dict[str, Any]:
    return dict(model.model_dump(mode="json", exclude_none=True))


def publish_offline_changed(ctx: EngineContext, flag: bool) -> None:
    from app.contracts import OfflineStatus

    if ctx.offline_status_provider is not None:
        status_ = ctx.offline_status_provider()
        payload = status_.model_copy(update={"offlineMode": flag})
    else:
        payload = OfflineStatus(offlineMode=flag, assets=[], features=[])
    ctx.hub.publish({"type": "offline.changed", "payload": _dump(payload)})


def get_ctx(conn: HTTPConnection) -> EngineContext:
    """The EngineContext of the running app."""
    ctx: EngineContext = conn.app.state.engine
    return ctx


def require_auth(conn: HTTPConnection) -> None:
    """Reject requests without a valid bearer token (401; clients pair first)."""
    from app.auth import extract_token

    if not get_ctx(conn).auth.verify(extract_token(conn)):
        raise ApiError(
            status.HTTP_401_UNAUTHORIZED,
            "unauthorized",
            "Missing or invalid bearer token; pair first via POST /api/v1/pair",
            headers={"WWW-Authenticate": "Bearer"},
        )


def make_test_client(
    data_dir: Path | None = None, token: str = DEFAULT_TEST_TOKEN, **config: Any
) -> tuple[TestClient, FastAPI]:
    """Test helper: an isolated engine app plus a TestClient that sends a valid bearer token.
    Use as `client, app = make_test_client(tmp_path)`; wrap in `with client:` to run lifespan
    (job workers)."""
    import tempfile

    from fastapi.testclient import TestClient

    from app.api.app import create_app

    cfg = EngineConfig(
        data_dir=data_dir or Path(tempfile.mkdtemp(prefix="lla-test-")),
        dev_token=token,
        job_retry_interval=config.pop("job_retry_interval", 0.05),
        **config,
    )
    app = create_app(cfg)
    return TestClient(app, headers={"Authorization": f"Bearer {token}"}), app


__all__ = [
    "CONTRACT_VERSION",
    "ENGINE_VERSION",
    "ERRORS",
    "NOT_IMPL",
    "ApiError",
    "EngineConfig",
    "EngineContext",
    "EventStreamResponse",
    "build_context",
    "error_response",
    "get_ctx",
    "make_test_client",
    "not_implemented",
    "require_auth",
]
