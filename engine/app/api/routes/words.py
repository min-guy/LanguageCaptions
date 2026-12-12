"""words routes."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api.common import NOT_IMPL, not_implemented
from app.contracts import WordStateRequest, WordStateResponse

router = APIRouter(tags=["words"])


@router.put("/words/{lemmaId}", response_model=WordStateResponse, responses=NOT_IMPL)
def set_word_state(lemmaId: int, body: WordStateRequest) -> JSONResponse:
    return not_implemented()
