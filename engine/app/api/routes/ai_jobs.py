"""AI job routes (4A/4B): generate subtitles (Whisper) and translate tracks for a media item."""

from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.api.common import ERRORS, ApiError, get_ctx

router = APIRouter(tags=["ai"])


class TranscribeBody(BaseModel):
    lang: str | None = None


class TranslateBody(BaseModel):
    tgt: str | None = None
    force: bool = False


class JobRef(BaseModel):
    jobId: str


def _check_media(ctx: object, media_id: str) -> None:
    if ctx.db.query_one("SELECT id FROM media WHERE id=?", (media_id,)) is None:  # type: ignore[attr-defined]
        raise ApiError(404, "not_found", "unknown media")


@router.post("/media/{id}/transcribe", response_model=JobRef, responses=ERRORS)
def transcribe(id: str, body: TranscribeBody, request: Request) -> JobRef:
    ctx = get_ctx(request)
    _check_media(ctx, id)
    job = ctx.jobs.enqueue("transcribe", {"mediaId": id, "lang": body.lang}, media_id=id)
    return JobRef(jobId=job.id)


@router.post("/media/{id}/translate", response_model=JobRef, responses=ERRORS)
def translate(id: str, body: TranslateBody, request: Request) -> JobRef:
    ctx = get_ctx(request)
    _check_media(ctx, id)
    from app.subtitles.sessions import help_lang_for

    job = ctx.jobs.enqueue("translate", {"mediaId": id, "tgt": body.tgt or help_lang_for(ctx),
                                         "force": body.force}, media_id=id)
    return JobRef(jobId=job.id)
