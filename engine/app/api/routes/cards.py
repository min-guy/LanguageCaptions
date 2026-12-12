"""cards routes."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api.common import NOT_IMPL, not_implemented
from app.contracts import CreateCardRequest, CreateCardResponse

router = APIRouter(tags=["cards"])


@router.post("/cards", response_model=CreateCardResponse, responses=NOT_IMPL)
def create_card(body: CreateCardRequest) -> JSONResponse:
    return not_implemented()
