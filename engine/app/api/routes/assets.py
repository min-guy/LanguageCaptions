"""assets routes."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.ai import state
from app.ai.downloads import enqueue_download
from app.ai.offline import download_all_targets
from app.ai.registry import get_registry
from app.api.common import ERRORS, get_ctx
from app.contracts import AssetsDownloadAllResponse

router = APIRouter(tags=["assets"])


@router.post("/assets/download-all", response_model=AssetsDownloadAllResponse,
             response_model_exclude_none=True, responses=ERRORS)
def download_all(request: Request) -> AssetsDownloadAllResponse:
    """Install every missing asset plus the profile's default models; one job per item."""
    ctx = get_ctx(request)
    state.bind_engine(ctx)
    reg = get_registry()
    ids = download_all_targets(reg)
    jobs = [enqueue_download(i, ctx) for i in ids]
    total = round(sum(reg.items[i].total_gb for i in ids), 2)
    return AssetsDownloadAllResponse(jobIds=jobs, totalSizeGb=total)
