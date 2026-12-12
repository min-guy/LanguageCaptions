"""media routes."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api.common import NOT_IMPL, not_implemented
from app.contracts import (
    ImportMediaRequest,
    ImportMediaResponse,
    MediaDetail,
    MediaLinkRequest,
    MediaLinkResponse,
    MediaListResponse,
)

router = APIRouter(tags=["media"])


@router.get("/media", response_model=MediaListResponse, responses=NOT_IMPL)
def list_media() -> JSONResponse:
    return not_implemented()


@router.post("/media/import", response_model=ImportMediaResponse, responses=NOT_IMPL)
def import_media(body: ImportMediaRequest) -> JSONResponse:
    return not_implemented()


@router.get("/media/{id}", response_model=MediaDetail, responses=NOT_IMPL)
def get_media(id: str) -> JSONResponse:
    return not_implemented()


@router.post("/media/{id}/link", response_model=MediaLinkResponse, responses=NOT_IMPL)
def link_media(id: str, body: MediaLinkRequest) -> JSONResponse:
    return not_implemented()
