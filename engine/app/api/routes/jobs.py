"""jobs routes."""

from __future__ import annotations

from fastapi import APIRouter, Query, Request

from app.api.common import ERRORS, get_ctx
from app.contracts import JobsResponse

router = APIRouter(tags=["jobs"])


@router.get(
    "/jobs", response_model=JobsResponse, response_model_exclude_none=True, responses=ERRORS
)
def list_jobs(
    request: Request,
    status: str | None = Query(None, description="comma-separated JobStatus filter"),
    limit: int = Query(200, ge=1, le=1000),
) -> JobsResponse:
    statuses = tuple(s for s in (status or "").split(",") if s) or None
    return JobsResponse(jobs=get_ctx(request).job_repo.list(statuses, limit))
