"""jobs routes."""

from __future__ import annotations

from fastapi import APIRouter, Query, Request

from app.api.common import ERRORS, ApiError, get_ctx
from app.contracts import Job, JobsResponse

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


@router.post("/jobs/{id}/cancel", response_model=Job, response_model_exclude_none=True, responses=ERRORS)
def cancel_job(id: str, request: Request) -> Job:
    """Cancel a queued or running job (a running one stops at its next check)."""
    job = get_ctx(request).jobs.cancel(id)
    if job is None:
        raise ApiError(404, "not_found", f"unknown job {id}")
    return job
