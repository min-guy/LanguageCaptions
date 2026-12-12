"""health routes."""

from __future__ import annotations

import time

from fastapi import APIRouter

from app.contracts import CONTRACT_VERSION, HealthResponse

ENGINE_VERSION = "0.0.0"
_STARTED = time.monotonic()

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(
        status="ok",
        engineVersion=ENGINE_VERSION,
        contractVersion=CONTRACT_VERSION,
        offlineMode=False,
        uptimeSec=time.monotonic() - _STARTED,
    )
