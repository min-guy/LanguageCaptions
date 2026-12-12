# ruff: noqa: BLE001, S110  (probing/IO boundaries must never raise)
"""hardware routes."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.ai import state
from app.ai.hardware import get_profile
from app.api.common import ERRORS, get_ctx
from app.contracts import HardwareProfile

router = APIRouter(tags=["hardware"])


@router.get("/hardware", response_model=HardwareProfile, response_model_exclude_none=True,
            responses=ERRORS)
def hardware(request: Request, refresh: bool = False) -> HardwareProfile:
    """Cached probe; ``?refresh=true`` re-detects (Settings -> Re-detect) and stores the result in the
    device profile."""
    ctx = get_ctx(request)
    state.bind_engine(ctx)
    hw = get_profile(refresh=refresh)
    try:
        ctx.device.set_hardware(hw.model_dump(mode="json", exclude_none=True))
    except Exception:
        pass
    return hw
