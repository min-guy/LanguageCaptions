"""assets routes."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api.common import NOT_IMPL, not_implemented
from app.contracts import AssetsDownloadAllResponse

router = APIRouter(tags=["assets"])


@router.post("/assets/download-all", response_model=AssetsDownloadAllResponse, responses=NOT_IMPL)
def download_all() -> JSONResponse:
    return not_implemented()
