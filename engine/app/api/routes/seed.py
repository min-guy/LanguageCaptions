"""7B: known-word seeding routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.api.common import ERRORS, get_ctx
from app.learning import seed

router = APIRouter(tags=["words"])


class QuizItem(BaseModel):
    word: str
    band: int
    known: bool | None = None


class QuizResponse(BaseModel):
    items: list[QuizItem]


class SeedRequest(BaseModel):
    lang: str
    topN: int | None = None
    answers: list[QuizItem] | None = None


class SeedResponse(BaseModel):
    topN: int
    marked: int


@router.get("/words/seed/quiz", response_model=QuizResponse, responses=ERRORS)
def seed_quiz(lang: str, request: Request) -> QuizResponse:
    return QuizResponse(items=[QuizItem(**x) for x in seed.quiz(get_ctx(request), lang)])


@router.post("/words/seed", response_model=SeedResponse, responses=ERRORS)
def seed_words(body: SeedRequest, request: Request) -> SeedResponse:
    n = body.topN
    if n is None:
        answers: list[dict[str, Any]] = [a.model_dump() for a in body.answers or []]
        n = seed.estimate(answers)
    return SeedResponse(topN=n, marked=seed.seed_top(get_ctx(request), body.lang, n) if n > 0 else 0)
