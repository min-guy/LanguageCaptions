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
