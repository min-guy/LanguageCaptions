"""explain routes: streamed text (text/event-stream of ExplainChunk JSON)."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.api.common import NOT_IMPL, EventStreamResponse, not_implemented
from app.contracts import ExplainChunk, ExplainRequest

router = APIRouter(tags=["explain"])


@router.post(
    "/explain",
    response_class=EventStreamResponse,
    responses={
        200: {
            "description": "Server-sent events; each `data:` line is an ExplainChunk JSON object.",
            "content": {
                "text/event-stream": {"schema": {"type": "string"}},
            },
            "model": ExplainChunk,
        },
        **NOT_IMPL,
    },
)
def explain(body: ExplainRequest) -> JSONResponse:
    return not_implemented()
