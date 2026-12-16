"""grammar-pattern routes (8F)."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.api.common import ERRORS, ApiError, get_ctx
from app.learning import grammar

router = APIRouter(tags=["grammar"])


class GrammarExample(BaseModel):
    mediaId: str
    title: str
    startMs: int
    endMs: int
    text: str


class GrammarPattern(BaseModel):
    id: str
    name: str
    meaning: str
    status: str = "new"
    seen: int = 0
    videos: int = 0
    examples: list[GrammarExample] = []


class GrammarResponse(BaseModel):
    lang: str
    patterns: list[GrammarPattern]


class GrammarStatus(BaseModel):
    status: Literal["new", "learning", "known"]


@router.get("/grammar", response_model=GrammarResponse, responses=ERRORS)
def grammar_overview(lang: str, request: Request) -> GrammarResponse:
    """The language's grammar patterns: your status, how often your videos use each, examples."""
    rows = grammar.overview(get_ctx(request), lang)
    return GrammarResponse(lang=lang, patterns=[GrammarPattern(**r) for r in rows])


@router.put("/grammar/{pattern_id}", response_model=GrammarStatus, responses=ERRORS)
def grammar_set(pattern_id: str, body: GrammarStatus, request: Request) -> GrammarStatus:
    lang = pattern_id.split(".", 1)[0]
    if not any(p.id == pattern_id for p in grammar.patterns(lang)):
        raise ApiError(404, "not_found", f"unknown grammar pattern {pattern_id}")
    grammar.set_status(get_ctx(request), pattern_id, body.status)
    return body
