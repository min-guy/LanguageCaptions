"""vocab routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from app.api.common import NOT_IMPL, not_implemented
from app.contracts import VocabQuery, VocabResponse

router = APIRouter(tags=["vocab"])


@router.get("/vocab", response_model=VocabResponse, responses=NOT_IMPL)
def list_vocab(query: Annotated[VocabQuery, Query()]) -> JSONResponse:
    return not_implemented()
