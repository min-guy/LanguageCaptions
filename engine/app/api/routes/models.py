"""models routes."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.ai import state
from app.ai.availability import ROLES, base_availability
from app.ai.downloads import enqueue_download
from app.ai.hardware import get_profile
from app.ai.registry import get_registry
from app.ai.service import build_models_response
from app.api.common import ERRORS, ApiError, get_ctx
from app.contracts import JobRef, ModelSelectRequest, ModelSelectResponse, ModelsResponse

router = APIRouter(tags=["models"])


@router.get("/models", response_model=ModelsResponse, response_model_exclude_none=True,
            responses=ERRORS)
def list_models(request: Request) -> ModelsResponse:
    ctx = get_ctx(request)
    state.bind_engine(ctx)
    return build_models_response(ctx=ctx)


@router.post("/models/{id}/download", response_model=JobRef, responses=ERRORS)
def download_model(id: str, request: Request) -> JobRef:
    ctx = get_ctx(request)
    state.bind_engine(ctx)
    item = get_registry().get(id)
    if item is None:
        raise ApiError(404, "not_found", f"unknown model {id!r}")
    if not item.files:
        raise ApiError(409, "not_downloadable", f"{id} has nothing to download")
    av = base_availability(item.entry, get_profile(), installed=item.is_installed())
    if av.status == "unavailable":
        raise ApiError(409, "unavailable", av.reason or "model unavailable on this device")
    return JobRef(jobId=enqueue_download(id, ctx))


@router.post("/models/{id}/select", response_model=ModelSelectResponse, responses=ERRORS)
def select_model(id: str, body: ModelSelectRequest, request: Request) -> ModelSelectResponse:
    ctx = get_ctx(request)
    state.bind_engine(ctx)
    item = get_registry().get(id)
    if item is None:
        raise ApiError(404, "not_found", f"unknown model {id!r}")
    role = body.role or item.entry.kind
    if role not in ROLES:
        raise ApiError(400, "bad_role", f"{id} cannot be selected for role {role!r}")
    if role != item.entry.kind and not (role == "mt" and item.entry.kind == "llm"):
        raise ApiError(400, "bad_role", f"{id} is a {item.entry.kind} model, not {role}")
    av = base_availability(item.entry, get_profile(), installed=item.is_installed())
    if av.status == "unavailable":
        raise ApiError(409, "unavailable", av.reason or "model unavailable on this device")
    return ModelSelectResponse(selected=state.select_model(role, id))
