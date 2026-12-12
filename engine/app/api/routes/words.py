"""words routes: word state, "mark line known", token overrides (merge/split)."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.api.common import ERRORS, ApiError, get_ctx
from app.contracts import WordStateRequest, WordStateResponse
from app.dictionary.resolve import tokenize_text
from app.learning import vocab

router = APIRouter(tags=["words"])

Lang = Literal["ja", "ko", "zh", "vi", "de", "ru", "en"]


class MarkLineRequest(BaseModel):
    lang: Lang
    cueText: str


class MarkLineResponse(BaseModel):
    lemmaIds: list[int]
    state: Literal["known"] = "known"


class OverrideRequest(BaseModel):
    lang: Lang
    text: str
    pieces: list[str]


class OverrideItem(BaseModel):
    id: int
    lang: Lang
    text: str
    pieces: list[str]


class OverridesResponse(BaseModel):
    overrides: list[OverrideItem]


@router.put("/words/{lemmaId}", response_model=WordStateResponse, responses=ERRORS)
def set_word_state(lemmaId: int, body: WordStateRequest, request: Request) -> WordStateResponse:
    ctx = get_ctx(request)
    if not vocab.lexeme_exists(ctx.db, lemmaId):
        raise ApiError(404, "unknown_lemma", f"lemmaId {lemmaId} not found")
    vocab.set_state(ctx, lemmaId, body.state)
    row = ctx.db.query_one("SELECT updated_at FROM user_word WHERE lexeme_id=?", (lemmaId,))
    return WordStateResponse(
        lemmaId=lemmaId, state=vocab.get_state(ctx.db, lemmaId),  # type: ignore[arg-type]
        updatedAt=row["updated_at"] if row else "",
    )


@router.post("/words/mark-line", response_model=MarkLineResponse, responses=ERRORS)
def mark_line_known(body: MarkLineRequest, request: Request) -> MarkLineResponse:
    ctx = get_ctx(request)
    tokens = tokenize_text(body.lang, body.cueText, vocab.list_overrides(ctx.db, body.lang))
    changed = vocab.mark_line_known(ctx, body.lang, tokens)
    return MarkLineResponse(lemmaIds=list(changed))


@router.get("/words/overrides", response_model=OverridesResponse, responses=ERRORS)
def list_overrides(request: Request, lang: Lang | None = None) -> OverridesResponse:
    return OverridesResponse(overrides=[OverrideItem(**o) for o in vocab.list_overrides(get_ctx(request).db, lang)])


@router.post("/words/overrides", response_model=OverrideItem, responses=ERRORS)
def add_override(body: OverrideRequest, request: Request) -> OverrideItem:
    ctx = get_ctx(request)
    try:
        oid = vocab.add_override(ctx.db, body.lang, body.text, body.pieces)
    except ValueError as e:
        raise ApiError(422, "bad_override", str(e)) from e
    return OverrideItem(id=oid, lang=body.lang, text=body.text, pieces=[p for p in body.pieces if p.strip()])


@router.delete("/words/overrides/{override_id}", status_code=204, responses=ERRORS)
def delete_override(override_id: int, request: Request) -> None:
    if not vocab.delete_override(get_ctx(request).db, override_id):
        raise ApiError(404, "unknown_override", "override not found")
