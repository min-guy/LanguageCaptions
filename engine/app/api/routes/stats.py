"""stats routes (7D)."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.api.common import ERRORS, get_ctx
from app.contracts import StatsResponse
from app.learning.activity import stats as compute

router = APIRouter(tags=["stats"])


@router.get("/stats", response_model=StatsResponse, responses=ERRORS)
def stats(request: Request, days: int = 90) -> StatsResponse:
    return compute(get_ctx(request).db, max(1, min(days, 730)))
