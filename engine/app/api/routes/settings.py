"""settings routes."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api.common import NOT_IMPL, not_implemented
from app.contracts import Settings

router = APIRouter(tags=["settings"])


@router.get("/settings", response_model=Settings, responses=NOT_IMPL)
def get_settings() -> JSONResponse:
    return not_implemented()


@router.put("/settings", response_model=Settings, responses=NOT_IMPL)
def put_settings(body: Settings) -> JSONResponse:
    return not_implemented()
