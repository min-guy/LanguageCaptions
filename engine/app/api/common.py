"""Shared helpers for route modules."""

from __future__ import annotations

from typing import Any

from fastapi import status
from fastapi.responses import JSONResponse, StreamingResponse

from app.contracts import ErrorResponse


class EventStreamResponse(StreamingResponse):
    media_type = "text/event-stream"


def not_implemented() -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_501_NOT_IMPLEMENTED, content={"error": "not implemented"}
    )


NOT_IMPL: dict[int | str, dict[str, Any]] = {
    501: {"model": ErrorResponse, "description": "Not implemented yet"}
}
