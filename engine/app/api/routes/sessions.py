"""sessions routes."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api.common import NOT_IMPL, not_implemented
from app.contracts import (
    AutosyncRequest,
    AutosyncResponse,
    CreateSessionRequest,
    CreateSessionResponse,
    UploadTrackRequest,
    UploadTrackResponse,
)

router = APIRouter(tags=["sessions"])


@router.post("/sessions", response_model=CreateSessionResponse, responses=NOT_IMPL)
def create_session(body: CreateSessionRequest) -> JSONResponse:
    return not_implemented()


@router.post("/sessions/{id}/tracks", response_model=UploadTrackResponse, responses=NOT_IMPL)
def upload_track(id: str, body: UploadTrackRequest) -> JSONResponse:
    return not_implemented()


@router.post("/sessions/{id}/autosync", response_model=AutosyncResponse, responses=NOT_IMPL)
def autosync(id: str, body: AutosyncRequest) -> JSONResponse:
    return not_implemented()
