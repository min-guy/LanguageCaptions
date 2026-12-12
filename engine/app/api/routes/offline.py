"""offline routes."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.ai import state
from app.ai.offline import build_offline_status
from app.api.common import ERRORS, get_ctx
from app.contracts import OfflineStatus

router = APIRouter(tags=["offline"])


@router.get("/offline/status", response_model=OfflineStatus, response_model_exclude_none=True,
            responses=ERRORS)
def offline_status(request: Request) -> OfflineStatus:
    ctx = get_ctx(request)
    state.bind_engine(ctx)
    if ctx.offline_status_provider is None:  # lets offline.changed carry the real asset state
        ctx.offline_status_provider = build_offline_status
    return build_offline_status()
