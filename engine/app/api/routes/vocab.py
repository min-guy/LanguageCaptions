"""vocab routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Request

from app.api.common import ERRORS, get_ctx
from app.contracts import VocabQuery, VocabResponse
from app.learning import vocab

router = APIRouter(tags=["vocab"])


@router.get("/vocab", response_model=VocabResponse, responses=ERRORS)
def list_vocab(query: Annotated[VocabQuery, Query()], request: Request) -> VocabResponse:
    from app.learning.training import rank_lexemes

    ctx = get_ctx(request)
    langs = [query.lang] if query.lang else [r["lang"] for r in ctx.db.query("SELECT DISTINCT lang FROM lexeme")]
    for lang in langs:
        rank_lexemes(ctx, lang)
    return vocab.list_vocab(ctx.db, query)
