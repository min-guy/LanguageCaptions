"""pair routes."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.api.common import ENGINE_VERSION, ApiError, get_ctx
from app.auth import PairingError
from app.contracts import CONTRACT_VERSION, ErrorResponse, PairRequest, PairResponse

router = APIRouter(tags=["pair"])


@router.post(
    "/pair",
    response_model=PairResponse,
    responses={403: {"model": ErrorResponse}, 429: {"model": ErrorResponse}},
)
def pair(body: PairRequest, request: Request) -> PairResponse:
    ctx = get_ctx(request)
    try:
        token = ctx.auth.pair(body.code, body.clientName, body.clientKind)
    except PairingError as exc:
        status = 429 if exc.code == "pairing_locked" else 403
        raise ApiError(status, exc.code, exc.message) from exc
    return PairResponse(token=token, contractVersion=CONTRACT_VERSION, engineVersion=ENGINE_VERSION)
