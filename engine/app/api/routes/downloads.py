"""downloads routes: start a stream download (`POST /downloads`)."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.api.common import ERRORS, ApiError, get_ctx
from app.contracts import DownloadRequest, DownloadResponse

router = APIRouter(tags=["downloads"])


@router.post("/downloads", response_model=DownloadResponse, response_model_exclude_none=True,
             responses=ERRORS)
def start_download(body: DownloadRequest, request: Request) -> DownloadResponse:
    from app.media.downloads import start_download as start

    try:
        media_id, job_id = start(get_ctx(request), body)
    except ValueError as e:
        raise ApiError(422, "bad_request", str(e)) from e
    return DownloadResponse(jobId=job_id, mediaId=media_id)
