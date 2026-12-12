"""pair routes."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api.common import NOT_IMPL, not_implemented
from app.contracts import PairRequest, PairResponse

router = APIRouter(tags=["pair"])


@router.post("/pair", response_model=PairResponse, responses=NOT_IMPL)
def pair(body: PairRequest) -> JSONResponse:
    return not_implemented()
