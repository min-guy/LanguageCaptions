"""jobs routes."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api.common import NOT_IMPL, not_implemented
from app.contracts import JobsResponse

router = APIRouter(tags=["jobs"])


@router.get("/jobs", response_model=JobsResponse, responses=NOT_IMPL)
def list_jobs() -> JSONResponse:
    return not_implemented()
