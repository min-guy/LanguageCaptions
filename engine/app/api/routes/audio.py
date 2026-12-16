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
    from app.media import fingerprint

    fingerprint.maybe_check(ctx, ctx.hub.get(id))  # 6D: confirm a title-based mirror link by its audio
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
    from app.subtitles.sessions import spoken_lang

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
    live_asr.start(ctx, session, spoken_lang(ctx, session.media.mediaId, body.lang))  # None: Whisper detects it
    return LiveStatus(**live_asr.status(id))


class OcrFrame(BaseModel):
    imageB64: str
    wallMs: float | None = None
    mediaMs: float | None = None
    lang: str | None = None


class OcrRegion(BaseModel):
    y: float  # top of the subtitle band, fraction of the frame height
    h: float


class OcrFrameResult(BaseModel):
    text: str = ""
    skipped: str | None = None
    region: OcrRegion | None = None  # where the subtitles were found (6G), once known


@router.post("/sessions/{id}/ocr-frame", response_model=OcrFrameResult, responses=ERRORS)
def ocr_frame(id: str, body: OcrFrame, request: Request) -> OcrFrameResult:
    """6G: one video frame with burned-in subtitles (the whole video; the engine finds the subtitle band)."""
    from app.ai import runtime
    from app.subtitles import ocr_track
    from app.subtitles.sessions import spoken_lang, target_langs

    ctx = get_ctx(request)
    session = ctx.hub.get(id)
    if session is None:
        raise ApiError(404, "not_found", "unknown session")
    try:
        image = base64.b64decode(body.imageB64, validate=True)
    except (binascii.Error, ValueError) as e:
        raise ApiError(422, "bad_image", "imageB64 is not base64") from e
    if len(image) > 4_000_000:
        raise ApiError(422, "bad_image", "frame too large")
    try:
        lang = spoken_lang(ctx, session.media.mediaId, body.lang) or next(iter(target_langs(ctx)), "en")
        r = ocr_track.frame(ctx, session, image, body.wallMs, body.mediaMs, lang)
    except runtime.ModelUnavailable as e:
        raise ApiError(503, "model_unavailable", str(e)) from e
    region = r.get("region")
    return OcrFrameResult(text=str(r.get("text", "")), skipped=r.get("skipped"),
                          region=OcrRegion(**region) if region else None)


@router.post("/sessions/{id}/ocr-stop", response_model=LiveStatus, responses=ERRORS)
def ocr_stop(id: str, request: Request) -> LiveStatus:
    from app.subtitles import ocr_track

    return LiveStatus(running=False, cues=ocr_track.stop(id))
