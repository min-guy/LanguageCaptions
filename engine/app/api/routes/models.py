"""models routes."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api.common import NOT_IMPL, not_implemented
from app.contracts import JobRef, ModelSelectRequest, ModelSelectResponse, ModelsResponse

router = APIRouter(tags=["models"])


@router.get("/models", response_model=ModelsResponse, responses=NOT_IMPL)
def list_models() -> JSONResponse:
    return not_implemented()


@router.post("/models/{id}/download", response_model=JobRef, responses=NOT_IMPL)
def download_model(id: str) -> JSONResponse:
    return not_implemented()


@router.post("/models/{id}/select", response_model=ModelSelectResponse, responses=NOT_IMPL)
def select_model(id: str, body: ModelSelectRequest) -> JSONResponse:
    return not_implemented()
