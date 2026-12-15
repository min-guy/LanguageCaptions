"""training routes: daily goal, subtitle search, a word's lines and their audio, almost-understood sentences,
dictation drills and saved phrases (local shapes, not in the frozen contract)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app.api.common import ERRORS, ApiError, get_ctx
from app.learning import activity, training
from app.media.clips import ClipError

router = APIRouter(tags=["training"])


class GoalUpdate(BaseModel):
    target: int = Field(ge=1, le=10_000)


class PracticeResult(BaseModel):
    kind: str
    correct: bool


class PhraseCreate(BaseModel):
    lang: str = Field(min_length=2, max_length=8)
    text: str = Field(min_length=1, max_length=400)


def _lang(request: Request, lang: str | None) -> str:
    if lang:
        return lang
    targets = get_ctx(request).settings.get().targetLangs or []
    if not targets:
        raise ApiError(422, "no_language", "pick a language (no study language is set)")
    return str(targets[0])


@router.get("/goal", responses=ERRORS)
def get_goal(request: Request) -> dict[str, Any]:
    ctx = get_ctx(request)
    return activity.goal(ctx.db, ctx.settings)


@router.put("/goal", responses=ERRORS)
def put_goal(body: GoalUpdate, request: Request) -> dict[str, Any]:
    from app.contracts import Settings

    ctx = get_ctx(request)
    ctx.settings.update(Settings(user={"dailyGoal": body.target}))
    return activity.goal(ctx.db, ctx.settings)


@router.get("/lines/search", responses=ERRORS)
def search(request: Request, q: str, lang: str | None = None, limit: int = 50, offset: int = 0) -> dict[str, Any]:
    return training.search_lines(get_ctx(request), q, lang, limit, offset)


@router.get("/lines/word/{lemmaId}", responses=ERRORS)
def word_lines(lemmaId: int, request: Request, limit: int = 20) -> dict[str, Any]:
    return training.lines_with_word(get_ctx(request), lemmaId, limit)


@router.get("/lines/almost-understood", responses=ERRORS)
def almost(request: Request, lang: str | None = None, limit: int = 50) -> dict[str, Any]:
    return training.almost_understood(get_ctx(request), _lang(request, lang), limit)


@router.get("/practice/dictation", responses=ERRORS)
def dictation(request: Request, lang: str | None = None, limit: int = 10) -> dict[str, Any]:
    return training.dictation(get_ctx(request), _lang(request, lang), max(1, min(limit, 50)))


@router.post("/practice/result", status_code=204, responses=ERRORS)
def practice_result(body: PracticeResult, request: Request) -> None:
    try:
        training.record_practice(get_ctx(request), body.kind, body.correct)
    except ValueError as e:
        raise ApiError(422, "bad_kind", str(e)) from e


@router.get("/clips/{mediaId}/audio", response_class=FileResponse, responses=ERRORS)
def clip_audio(mediaId: str, startMs: int, endMs: int, request: Request) -> FileResponse:
    try:
        path = training.clip_file(get_ctx(request), mediaId, startMs, endMs)
    except ValueError as e:
        raise ApiError(422, "bad_range", str(e)) from e
    except FileNotFoundError as e:
        raise ApiError(404, "not_found", str(e)) from e
    except ClipError as e:
        raise ApiError(422, "clip_failed", str(e)) from e
    return FileResponse(path, media_type="audio/ogg")


@router.get("/phrases", responses=ERRORS)
def phrases(request: Request, lang: str | None = None) -> dict[str, Any]:
    return {"items": training.list_phrases(get_ctx(request), lang)}


@router.post("/phrases", responses=ERRORS)
def add_phrase(body: PhraseCreate, request: Request) -> dict[str, Any]:
    try:
        return training.save_phrase(get_ctx(request), body.lang, body.text)
    except ValueError as e:
        raise ApiError(422, "bad_phrase", str(e)) from e


@router.delete("/phrases/{lemmaId}", status_code=204, responses=ERRORS)
def delete_phrase(lemmaId: int, request: Request) -> None:
    if not training.delete_phrase(get_ctx(request), lemmaId):
        raise ApiError(404, "not_found", f"phrase {lemmaId} not found")
