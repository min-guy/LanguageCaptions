"""8B: "Let other computers use this one", and finding such computers (Settings → Home network)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.api.common import ERRORS, get_ctx

router = APIRouter(tags=["share"])


class ShareStatus(BaseModel):
    on: bool
    wanted: bool
    name: str
    port: int
    addresses: list[str] = []
    code: str | None = None
    paired: int = 0
    models: dict[str, str | None] = {}
    error: str | None = None
    firewall: dict[str, str] | None = None


class ShareBody(BaseModel):
    on: bool


class FoundComputer(BaseModel):
    name: str
    address: str
    port: int
    gpu: str | None = None
    version: str | None = None


class FoundComputers(BaseModel):
    computers: list[FoundComputer]


@router.get("/share", response_model=ShareStatus, responses=ERRORS)
def share_status(request: Request) -> ShareStatus:
    from app.ai import share

    return ShareStatus(**share.status(get_ctx(request)))


@router.put("/share", response_model=ShareStatus, responses=ERRORS)
def share_set(body: ShareBody, request: Request) -> ShareStatus:
    from app.ai import share

    ctx = get_ctx(request)
    share.set_on(ctx, body.on)
    return ShareStatus(**share.status(ctx))


@router.post("/share/forget", response_model=ShareStatus, responses=ERRORS)
def share_forget(request: Request) -> ShareStatus:
    from app.ai import share

    ctx = get_ctx(request)
    share.forget_all(ctx)
    return ShareStatus(**share.status(ctx))


@router.get("/remote-worker/discover", response_model=FoundComputers, responses=ERRORS)
def discover() -> FoundComputers:
    """Computers on the home network that share their models (about 1.5 s)."""
    from app.ai import share

    found: list[dict[str, Any]] = share.discover()
    return FoundComputers(computers=[FoundComputer(**f) for f in found])
