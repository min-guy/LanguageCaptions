"""8B: pair this engine with a `--worker` engine on another computer and choose what it does."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.api.common import ERRORS, ApiError, get_ctx

router = APIRouter(tags=["remote-worker"])


class RemoteWorkerStatus(BaseModel):
    paired: bool
    url: str | None = None
    roles: list[str] = []
    reachable: bool | None = None
    info: dict[str, Any] | None = None  # the worker's GPU and models
    error: str | None = None


class PairWorkerBody(BaseModel):
    url: str
    code: str
    roles: list[str] | None = None


class RolesBody(BaseModel):
    roles: list[str]


def _roles(roles: list[str] | None) -> list[str]:
    from app.ai.remote import ROLES

    picked = [r for r in (roles if roles is not None else ROLES) if r in ROLES]
    return list(dict.fromkeys(picked))


def _status() -> RemoteWorkerStatus:
    from app.ai import remote

    w = remote.current()
    if w is None:
        return RemoteWorkerStatus(paired=False)
    try:
        return RemoteWorkerStatus(paired=True, url=w.url, roles=w.roles, reachable=True, info=w.info())
    except remote.RemoteError as e:
        return RemoteWorkerStatus(paired=True, url=w.url, roles=w.roles, reachable=False, error=str(e))


@router.get("/remote-worker", response_model=RemoteWorkerStatus, responses=ERRORS)
def status() -> RemoteWorkerStatus:
    return _status()


@router.post("/remote-worker/pair", response_model=RemoteWorkerStatus, responses=ERRORS)
def pair(body: PairWorkerBody, request: Request) -> RemoteWorkerStatus:
    from app.ai import remote

    try:
        w = remote.pair(body.url, body.code)
    except ValueError as e:
        raise ApiError(422, "bad_address", str(e)) from e
    except remote.RemoteError as e:
        raise ApiError(502, "pairing_failed", str(e)) from e
    w.roles = _roles(body.roles)
    remote.save(get_ctx(request), w)
    return _status()


@router.put("/remote-worker", response_model=RemoteWorkerStatus, responses=ERRORS)
def set_roles(body: RolesBody, request: Request) -> RemoteWorkerStatus:
    from app.ai import remote

    w = remote.current()
    if w is None:
        raise ApiError(404, "not_found", "no other computer is paired")
    w.roles = _roles(body.roles)
    remote.save(get_ctx(request), w)
    return _status()


@router.delete("/remote-worker", response_model=RemoteWorkerStatus, responses=ERRORS)
def unpair(request: Request) -> RemoteWorkerStatus:
    from app.ai import remote

    remote.save(get_ctx(request), None)
    return RemoteWorkerStatus(paired=False)
