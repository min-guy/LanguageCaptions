"""8B: what a `--worker` engine serves to another computer's engine on the LAN (token from /pair required).

Speech recognition, translation and the LLM run here with this computer's models; nothing of this computer's
library, cards or settings is reachable (a worker mounts only these, /pair and /health).
"""

from __future__ import annotations

import contextlib
import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.api.common import ENGINE_VERSION, ERRORS, ApiError

router = APIRouter(tags=["worker"])

ROLES = ("asr", "mt", "llm")
MAX_AUDIO = 1024 * 1024 * 1024


class WorkerInfo(BaseModel):
    engineVersion: str
    gpu: str | None = None
    vramGb: float | None = None
    models: dict[str, str] = {}  # role → model id installed and usable here


def _models() -> dict[str, str]:
    from app.ai import runtime

    out = {}
    for role in ROLES:
        with contextlib.suppress(runtime.ModelUnavailable):  # a role without a model is simply not offered
            out[role] = runtime.model_for(role).id
    return out


@router.get("/worker/info", response_model=WorkerInfo, responses=ERRORS)
def info() -> WorkerInfo:
    from app.ai.hardware import get_profile

    hw = get_profile()
    gpu = hw.gpu
    return WorkerInfo(engineVersion=ENGINE_VERSION, gpu=gpu.name if gpu else None,
                      vramGb=gpu.vramTotalGb if gpu else None, models=_models())


def _model_error(e: Exception) -> ApiError:
    return ApiError(503, "model_unavailable", str(e))


class TranslateBody(BaseModel):
    texts: list[str]
    src: str
    tgt: str


class TranslateResult(BaseModel):
    texts: list[str]


@router.post("/worker/translate", response_model=TranslateResult, responses=ERRORS)
def translate(body: TranslateBody) -> TranslateResult:
    from app.ai import remote, runtime

    with remote.local_only():
        try:
            return TranslateResult(texts=runtime.translate(body.texts, body.src, body.tgt))
        except runtime.ModelUnavailable as e:
            raise _model_error(e) from e


@router.post("/worker/transcribe", responses=ERRORS)
async def transcribe(request: Request, lang: str | None = None, wordTimestamps: bool = True) -> dict[str, Any]:
    """Body: the audio file (any format ffmpeg reads)."""
    import asyncio

    from app.ai import remote, runtime

    data = await request.body()
    if not data or len(data) > MAX_AUDIO:
        raise ApiError(422, "bad_audio", "no audio or too large")
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "audio"
        path.write_bytes(data)

        def run() -> dict[str, Any]:
            with remote.local_only():
                return runtime.transcribe(str(path), lang or None, word_timestamps=wordTimestamps)

        try:
            return await asyncio.to_thread(run)
        except runtime.ModelUnavailable as e:
            raise _model_error(e) from e


class ChatBody(BaseModel):
    messages: list[dict[str, str]]
    maxTokens: int = 512
    temperature: float = 0.3


@router.post("/worker/chat", responses=ERRORS)
def chat(body: ChatBody) -> StreamingResponse:
    """The LLM's answer streamed as plain text."""
    from app.ai import runtime

    try:
        if not runtime.has_override("llm"):
            runtime.model_for("llm")  # fail now with a status, not halfway through a stream
    except runtime.ModelUnavailable as e:
        raise _model_error(e) from e

    # streamed from a thread pool: the "here" flag, not the local_only() context, keeps it on this computer
    pieces = runtime.chat_stream(body.messages, max_tokens=body.maxTokens, temperature=body.temperature, here=True)
    return StreamingResponse(pieces, media_type="text/plain; charset=utf-8")
