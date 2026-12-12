"""review routes: FSRS queue and answers."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from app.api.common import ERRORS, get_ctx
from app.contracts import ReviewAnswerRequest, ReviewAnswerResponse, ReviewNextResponse
from app.learning import srs

router = APIRouter(tags=["review"])


@router.get("/review/next", response_model=ReviewNextResponse, responses=ERRORS)
def review_next(request: Request) -> ReviewNextResponse:
    card, due, new = srs.next_card(get_ctx(request))
    return ReviewNextResponse(card=card, dueCount=due, newCount=new)


@router.get("/review/progress", responses=ERRORS)
def review_progress(request: Request) -> dict[str, Any]:
    """Per-language daily progress (not in the frozen contract; local shape)."""
    return {"languages": srs.progress(get_ctx(request))}


@router.post("/review/{cardId}", response_model=ReviewAnswerResponse, responses=ERRORS)
def review_answer(cardId: str, body: ReviewAnswerRequest, request: Request) -> ReviewAnswerResponse:
    ctx = get_ctx(request)
    due_at, _ = srs.answer(ctx, cardId, body.rating, body.durationMs)
    nxt, _, _ = srs.next_card(ctx)
    return ReviewAnswerResponse(cardId=cardId, nextDueAt=due_at.isoformat(), next=nxt)
