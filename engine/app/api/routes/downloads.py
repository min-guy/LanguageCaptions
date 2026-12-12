"""downloads routes."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api.common import NOT_IMPL, not_implemented
from app.contracts import DownloadRequest, DownloadResponse

router = APIRouter(tags=["downloads"])


@router.post("/downloads", response_model=DownloadResponse, responses=NOT_IMPL)
def start_download(body: DownloadRequest) -> JSONResponse:
    return not_implemented()
