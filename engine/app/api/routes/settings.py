"""settings routes."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.api.common import ERRORS, get_ctx
from app.contracts import Settings

router = APIRouter(tags=["settings"])


@router.get("/settings", response_model=Settings, response_model_exclude_none=True, responses=ERRORS)
def get_settings(request: Request) -> Settings:
    return get_ctx(request).settings.get()


@router.put("/settings", response_model=Settings, response_model_exclude_none=True, responses=ERRORS)
def put_settings(body: Settings, request: Request) -> Settings:
    """Merge-patch: omitted fields are kept; `user`/`device` keys merge (null deletes a key)."""
    ctx = get_ctx(request)
    result = ctx.settings.update(body)
    if body.offlineMode is not None:
        ctx.net.set_offline(body.offlineMode)  # publishes `offline.changed` on change
    return result
