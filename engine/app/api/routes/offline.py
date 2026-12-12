"""offline routes."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api.common import NOT_IMPL, not_implemented
from app.contracts import OfflineStatus

router = APIRouter(tags=["offline"])


@router.get("/offline/status", response_model=OfflineStatus, responses=NOT_IMPL)
def offline_status() -> JSONResponse:
    return not_implemented()
