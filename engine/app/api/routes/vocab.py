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
    return vocab.list_vocab(get_ctx(request).db, query)
