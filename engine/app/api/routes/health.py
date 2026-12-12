"""health routes."""

from __future__ import annotations

import time

from fastapi import APIRouter, Request

from app.api.common import ENGINE_VERSION, get_ctx
from app.contracts import CONTRACT_VERSION, HealthResponse

_STARTED = time.monotonic()

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health(request: Request) -> HealthResponse:
    return HealthResponse(
        status="ok",
        engineVersion=ENGINE_VERSION,
        contractVersion=CONTRACT_VERSION,
        offlineMode=get_ctx(request).net.offline,
        uptimeSec=time.monotonic() - _STARTED,
    )
