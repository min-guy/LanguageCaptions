"""tools routes: status of the external programs (ffmpeg, llama-server, Java)."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.common import ERRORS
from app.contracts import ExternalToolsResponse
from app.tools import status

router = APIRouter(tags=["tools"])


@router.get("/tools", response_model=ExternalToolsResponse, response_model_exclude_none=True, responses=ERRORS)
def tools() -> ExternalToolsResponse:
    return ExternalToolsResponse(tools=status())
