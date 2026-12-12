"""hardware routes."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api.common import NOT_IMPL, not_implemented
from app.contracts import HardwareProfile

router = APIRouter(tags=["hardware"])


@router.get("/hardware", response_model=HardwareProfile, responses=NOT_IMPL)
def hardware() -> JSONResponse:
    return not_implemented()
