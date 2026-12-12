"""5E: PCM audio from the browser's tab capture → `app.hub.audio_in`."""

from __future__ import annotations

import base64
import binascii

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app.api.common import ERRORS, ApiError, get_ctx
from app.hub import audio_in

router = APIRouter(tags=["audio"])

MAX_CHUNK_BYTES = 16000 * 2 * 10  # 10 s


class AudioChunk(BaseModel):
    pcm16kB64: str
    startWallMs: float


class AudioAck(BaseModel):
    bufferedSeconds: float


@router.post("/sessions/{id}/audio", response_model=AudioAck, responses=ERRORS)
def push_audio(id: str, body: AudioChunk, request: Request) -> AudioAck:
    ctx = get_ctx(request)
    if ctx.hub.get(id) is None:
        raise ApiError(404, "not_found", "unknown session")
    try:
        pcm = base64.b64decode(body.pcm16kB64, validate=True)
    except (binascii.Error, ValueError) as e:
        raise ApiError(422, "bad_audio", "pcm16kB64 is not base64") from e
    if len(pcm) > MAX_CHUNK_BYTES or len(pcm) % 2:
        raise ApiError(422, "bad_audio", "chunk too large or not 16-bit PCM")
    s = audio_in.stream(id)
    s.push(audio_in.Chunk(body.startWallMs, pcm))
    return AudioAck(bufferedSeconds=round(s.seconds(), 3))


class LiveBody(BaseModel):
    on: bool = True
    lang: str | None = None


class LiveStatus(BaseModel):
    running: bool
    cues: int


@router.post("/sessions/{id}/live", response_model=LiveStatus, responses=ERRORS)
def live(id: str, body: LiveBody, request: Request) -> LiveStatus:
    """6F: start/stop live Whisper subtitles from the tab audio stream."""
    from app.ai import live_asr, runtime
    from app.subtitles.sessions import target_langs

    ctx = get_ctx(request)
    session = ctx.hub.get(id)
    if session is None:
        raise ApiError(404, "not_found", "unknown session")
    if not body.on:
        n = live_asr.stop(id)
        return LiveStatus(running=False, cues=n)
    if "asr" not in runtime._overrides:
        try:
            runtime.model_for("asr")
        except runtime.ModelUnavailable as e:
            raise ApiError(503, "model_unavailable", str(e)) from e
    lang = body.lang or next(iter(target_langs(ctx)), None)
    live_asr.start(ctx, session, lang)
    return LiveStatus(**live_asr.status(id))
