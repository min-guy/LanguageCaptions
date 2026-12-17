"""AI job routes (4A/4B): generate subtitles (Whisper) and translate tracks for a media item."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.api.common import ERRORS, ApiError, get_ctx

router = APIRouter(tags=["ai"])


class TranscribeBody(BaseModel):
    lang: str | None = None


class TranslateBody(BaseModel):
    tgt: str | None = None
    force: bool = False


class GenerateSubsBody(BaseModel):
    lang: Literal["ja", "ko", "zh", "vi", "de", "ru", "en"]
    script: Literal["simplified", "traditional"] | None = None
    # track ids to make them from: main first, then an optional second language (default: chosen by the engine)
    sources: list[str] | None = Field(default=None, min_length=1, max_length=2)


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


@router.post("/media/{id}/subtitles/generate", response_model=JobRef, responses=ERRORS)
def generate_subtitles(id: str, body: GenerateSubsBody, request: Request) -> JobRef:
    """Make subtitles in a language the video has none in, from two of the languages it has (see
    app/subtitles/generate.py). Chinese in the other script is converted instead."""
    ctx = get_ctx(request)
    _check_media(ctx, id)
    if body.sources:
        from app.subtitles.generate import GenerateError, chosen_sources, track_id
        from app.subtitles.sessions import group_tracks

        own = track_id(id, body.lang, body.script)
        try:
            chosen_sources([t for t in group_tracks(ctx, id) if t.id != own], body.lang, body.sources)
        except GenerateError as e:
            raise ApiError(400, "bad_sources", str(e)) from e
    running = ctx.db.query_one(
        "SELECT id FROM job WHERE kind='generate_subs' AND media_id=? AND status IN ('queued','running') "
        "AND payload_json LIKE ?", (id, f'%"lang": "{body.lang}"%'))
    if running:
        return JobRef(jobId=str(running["id"]))
    job = ctx.jobs.enqueue("generate_subs", {"mediaId": id, "lang": body.lang, "script": body.script,
                                             "sources": body.sources}, media_id=id)
    return JobRef(jobId=job.id)
