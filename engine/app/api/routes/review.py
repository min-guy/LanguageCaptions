"""review routes."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api.common import NOT_IMPL, not_implemented
from app.contracts import ReviewAnswerRequest, ReviewAnswerResponse, ReviewNextResponse

router = APIRouter(tags=["review"])


@router.get("/review/next", response_model=ReviewNextResponse, responses=NOT_IMPL)
def review_next() -> JSONResponse:
    return not_implemented()


@router.post("/review/{cardId}", response_model=ReviewAnswerResponse, responses=NOT_IMPL)
def review_answer(cardId: str, body: ReviewAnswerRequest) -> JSONResponse:
    return not_implemented()
