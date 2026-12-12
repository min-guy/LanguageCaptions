"""8E: Anki export routes."""

from __future__ import annotations

import time

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.api.common import ERRORS, ApiError, get_ctx

router = APIRouter(tags=["export"])


class AnkiRequest(BaseModel):
    lang: str | None = None
    cardIds: list[str] | None = None
    deckName: str | None = None


class AnkiPushResult(BaseModel):
    added: int
    skipped: int
    deck: str


@router.post("/export/anki.apkg", response_class=FileResponse, responses=ERRORS)
def export_apkg(body: AnkiRequest, request: Request) -> FileResponse:
    from app.export.anki import export_apkg as run

    ctx = get_ctx(request)
    out = ctx.config.data_dir / "exports" / f"lla-{body.lang or 'all'}-{int(time.time())}.apkg"
    res = run(ctx, out, lang=body.lang, card_ids=body.cardIds, deck_name=body.deckName)
    if res["notes"] == 0:
        raise ApiError(404, "no_cards", "no cards to export")
    return FileResponse(out, media_type="application/octet-stream", filename=out.name)


@router.post("/export/ankiconnect", response_model=AnkiPushResult, responses=ERRORS)
def export_ankiconnect(body: AnkiRequest, request: Request) -> AnkiPushResult:
    from app.export.anki import push_ankiconnect

    try:
        return AnkiPushResult(**push_ankiconnect(get_ctx(request), lang=body.lang, card_ids=body.cardIds,
                                                 deck_name=body.deckName))
    except RuntimeError as e:
        raise ApiError(502, "anki_unavailable", str(e)) from e


class ApkgResult(BaseModel):
    path: str
    notes: int
    media: int


@router.post("/export/anki", response_model=ApkgResult, responses=ERRORS)
def export_apkg_to_disk(body: AnkiRequest, request: Request) -> ApkgResult:
    """Write the .apkg into the data folder's `exports/` and return its path (desktop app)."""
    from app.export.anki import export_apkg as run

    ctx = get_ctx(request)
    out = ctx.config.data_dir / "exports" / f"lla-{body.lang or 'all'}-{int(time.time())}.apkg"
    res = run(ctx, out, lang=body.lang, card_ids=body.cardIds, deck_name=body.deckName)
    if res["notes"] == 0:
        raise ApiError(404, "no_cards", "no cards to export")
    return ApkgResult(**res)
