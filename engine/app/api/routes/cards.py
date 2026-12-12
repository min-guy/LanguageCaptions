"""cards routes: mining (POST /cards) and authenticated media serving."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse

from app.api.common import ERRORS, ApiError, get_ctx
from app.contracts import CreateCardRequest, CreateCardResponse
from app.learning import cards as cards_logic

router = APIRouter(tags=["cards"])

_MIME = {".opus": "audio/ogg", ".ogg": "audio/ogg", ".webm": "audio/webm", ".mp3": "audio/mpeg",
         ".m4a": "audio/mp4", ".wav": "audio/wav", ".webp": "image/webp", ".png": "image/png",
         ".jpg": "image/jpeg"}


@router.post("/cards", response_model=CreateCardResponse, responses=ERRORS)
def create_card(body: CreateCardRequest, request: Request) -> CreateCardResponse:
    return CreateCardResponse(card=cards_logic.create_card(get_ctx(request), body))


def _file(request: Request, card_id: str, column: str) -> FileResponse:
    ctx = get_ctx(request)
    row = cards_logic.get_card_row(ctx, card_id)
    raw = row[column]
    if not raw or not Path(raw).is_file():
        raise ApiError(404, "not_found", f"card {card_id} has no {column.split('_')[0]}")
    path = Path(raw)
    return FileResponse(path, media_type=_MIME.get(path.suffix.lower(), "application/octet-stream"))


@router.get("/cards/{card_id}/audio", response_class=FileResponse, responses=ERRORS)
def card_audio(card_id: str, request: Request) -> FileResponse:
    return _file(request, card_id, "audio_path")


@router.get("/cards/{card_id}/image", response_class=FileResponse, responses=ERRORS)
def card_image(card_id: str, request: Request) -> FileResponse:
    return _file(request, card_id, "image_path")
