"""lookup routes."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.api.common import ERRORS, ApiError, get_ctx
from app.contracts import ErrorResponse, LookupRequest, LookupResult
from app.dictionary import resolve

router = APIRouter(tags=["lookup"])


@router.post("/lookup", response_model=LookupResult, responses={**ERRORS, 422: {"model": ErrorResponse}})
def lookup(body: LookupRequest, request: Request) -> LookupResult:
    result = resolve.lookup(get_ctx(request), body)
    if result is None:
        raise ApiError(422, "bad_token_index", "tokenIndex is outside the tokenized cue text")
    return result
