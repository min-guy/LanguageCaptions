"""6J strategy 3 routes: begin / segment / end of an in-frame segment download."""

from __future__ import annotations

import base64
import binascii
from typing import Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel

from app.api.common import ERRORS, ApiError, get_ctx
from app.contracts import DownloadResponse

router = APIRouter(tags=["downloads"])


class IngestBegin(BaseModel):
    segments: int
    hasInit: bool = False
    pageUrl: str | None = None
    mediaId: str | None = None
    title: str | None = None
    capture: bool = False  # chunks captured from the page's player (MSE), count unknown up front
    key: str | None = None  # capture: identifies the stream (a resumed capture must be the same one)
    duration: float | None = None  # capture: the video's length in seconds
    tracks: list[dict[str, Any]] = []  # separate audio ("a") / subtitle ("s0".."s99") playlists
    player: bool = False  # playlists read from the page's player (hls.js): resumed through the player again
    sampleAes: dict[str, Any] | None = None  # local m3u8 + base64 keys for SAMPLE-AES video track
    webm: bool = False  # capture: MediaRecorder WebM chunks (e.g. captureStream fallback on EME/DRM)


class IngestBegun(BaseModel):
    ingestId: str
    resumed: bool = False
    received: dict[str, list[int]] = {}  # segments already stored per track (a resumed download skips them)
    tracks: dict[str, str] = {}  # requested track id → the id to upload it under (differs after a resume)
    covered: list[list[float]] = []  # capture: times (stream clock, seconds) already saved in video and audio


class IngestUnfinished(BaseModel):
    ingestId: str
    pageUrl: str | None = None
    title: str | None = None
    mediaId: str
    done: int
    total: int
    capture: bool = False  # saved from the player: done/total are seconds
    player: bool = False  # segments listed by the page's player: continued through the player, not the stream URL


class IngestUnfinishedList(BaseModel):
    ingests: list[IngestUnfinished]


class IngestSegment(BaseModel):
    dataB64: str


class IngestEnd(BaseModel):
    ok: bool = True


class IngestPut(BaseModel):
    bytes: int


def _call(fn, *a):  # type: ignore[no-untyped-def]
    try:
        return fn(*a)
    except KeyError as e:
        raise ApiError(404, "not_found", "unknown ingest") from e
    except ValueError as e:
        raise ApiError(422, "bad_request", str(e)) from e


@router.post("/downloads/ingest", response_model=IngestBegun, responses=ERRORS)
def ingest_begin(body: IngestBegin, request: Request) -> IngestBegun:
    from app.media import ingest

    ctx = get_ctx(request)
    iid, _, ids = _call(lambda: ingest.begin(ctx, page_url=body.pageUrl, link_to=body.mediaId,
                                        title=body.title, segments=body.segments, has_init=body.hasInit,
                                        tracks=body.tracks, capture=body.capture, key=body.key,
                                        duration=body.duration, player=body.player, sample_aes=body.sampleAes,
                                        webm=body.webm))
    have = ingest.received(ctx, iid)
    return IngestBegun(ingestId=iid, resumed=bool(have), received=have, tracks=ids,
                       covered=ingest.covered(ctx, iid) if body.capture and have else [])


@router.get("/downloads/ingest", response_model=IngestUnfinishedList, responses=ERRORS)
def ingest_unfinished(request: Request) -> IngestUnfinishedList:
    """In-page downloads that stopped half way (tab closed…); opening their page again resumes them."""
    from app.media import ingest

    return IngestUnfinishedList(ingests=[IngestUnfinished(**u) for u in ingest.unfinished(get_ctx(request))])


@router.post("/downloads/ingest/{ingest_id}/segments/{index}", response_model=IngestPut, responses=ERRORS)
def ingest_segment(ingest_id: str, index: int, body: IngestSegment, request: Request,
                   track: str = Query("v", description="v (video), a (audio) or sN (subtitles)")) -> IngestPut:
    from app.media import ingest

    try:
        data = base64.b64decode(body.dataB64, validate=True)
    except (binascii.Error, ValueError) as e:
        raise ApiError(422, "bad_request", "dataB64 is not base64") from e
    return IngestPut(bytes=_call(ingest.put, get_ctx(request), ingest_id, index, data, track))


@router.post("/downloads/ingest/{ingest_id}/end", response_model=DownloadResponse, response_model_exclude_none=True,
             responses=ERRORS)
def ingest_end(ingest_id: str, body: IngestEnd, request: Request) -> DownloadResponse:
    from app.media import ingest

    ctx = get_ctx(request)
    if not body.ok:
        _call(ingest.abort, ctx, ingest_id)
        raise ApiError(409, "aborted", "ingest aborted")
    media_id, job_id = _call(ingest.finish, ctx, ingest_id)
    return DownloadResponse(jobId=job_id, mediaId=media_id)
