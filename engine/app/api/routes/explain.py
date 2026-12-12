"""explain routes (4C): streamed text (text/event-stream of ExplainChunk JSON)."""

from __future__ import annotations

import json
from collections.abc import Iterator

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from app.api.common import ERRORS, ApiError, EventStreamResponse, get_ctx
from app.contracts import ExplainChunk, ExplainRequest

router = APIRouter(tags=["explain"])


def _model_label() -> str:
    from app.ai import runtime

    if "llm" in runtime._overrides:
        return "override"
    try:
        return runtime.model_for("llm").id
    except runtime.ModelUnavailable as e:
        raise ApiError(503, "model_unavailable", str(e)) from e


@router.post(
    "/explain",
    response_class=EventStreamResponse,
    responses={
        200: {
            "description": "Server-sent events; each `data:` line is an ExplainChunk JSON object.",
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
            "model": ExplainChunk,
        },
        **ERRORS,
    },
)
def explain(body: ExplainRequest, request: Request) -> StreamingResponse:
    from app.ai import llm_tasks

    ctx = get_ctx(request)
    llm_tasks.bind_cache(ctx.db)
    model = _model_label()
    help_lang = str(body.helpLang or ctx.settings.get().helpLang or "en")
    if body.mode == "ask" and not (body.question or "").strip():
        raise ApiError(422, "missing_question", "Ask mode needs a question")

    def gen() -> Iterator[str]:
        try:
            for piece in llm_tasks.stream_explain(str(body.lang), body.cueText, help_lang,
                                                  mode=body.mode or "explain", question=body.question):
                yield f"data: {json.dumps({'text': piece}, ensure_ascii=False)}\n\n"
        except Exception as e:  # noqa: BLE001  (stream already started: report inline)
            yield f"data: {json.dumps({'text': f'[error: {e}]'})}\n\n"
        yield f"data: {json.dumps({'done': True, 'model': model})}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
