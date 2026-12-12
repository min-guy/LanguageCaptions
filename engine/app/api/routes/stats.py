"""stats routes."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api.common import NOT_IMPL, not_implemented
from app.contracts import StatsResponse

router = APIRouter(tags=["stats"])


@router.get("/stats", response_model=StatsResponse, responses=NOT_IMPL)
def stats() -> JSONResponse:
    return not_implemented()
