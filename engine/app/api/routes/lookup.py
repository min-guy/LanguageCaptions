"""lookup routes."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api.common import NOT_IMPL, not_implemented
from app.contracts import LookupRequest, LookupResult

router = APIRouter(tags=["lookup"])


@router.post("/lookup", response_model=LookupResult, responses=NOT_IMPL)
def lookup(body: LookupRequest) -> JSONResponse:
    return not_implemented()
