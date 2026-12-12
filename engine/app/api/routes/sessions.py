"""sessions routes."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request

from app.api.common import ERRORS, ApiError, get_ctx, not_implemented
from app.contracts import (
    AutosyncRequest,
    AutosyncResponse,
    CreateSessionRequest,
    CreateSessionResponse,
    UploadTrackRequest,
    UploadTrackResponse,
)
from app.hub import Session

router = APIRouter(tags=["sessions"])

MAX_TRACK_BYTES = 5 * 1024 * 1024  # §A12.6 C5


def _session(request: Request, session_id: str) -> Session:
    s = get_ctx(request).hub.get(session_id)
    if s is None:
        raise ApiError(404, "unknown_session", f"unknown session {session_id}")
    return s


@router.post("/sessions", response_model=CreateSessionResponse, responses=ERRORS)
def create_session(body: CreateSessionRequest, request: Request) -> CreateSessionResponse:
    ctx = get_ctx(request)
    ctx.media.upsert(body.media)
    session = ctx.hub.create_session(body.media, body.helpLang)
    return CreateSessionResponse(sessionId=session.id, mediaId=body.media.mediaId)


@router.post(
    "/sessions/{id}/tracks",
    response_model=UploadTrackResponse,
    response_model_exclude_none=True,
    responses=ERRORS,
)
def upload_track(id: str, body: UploadTrackRequest, request: Request) -> UploadTrackResponse:
    ctx = get_ctx(request)
    session = _session(request, id)
    if len(body.body.encode("utf-8", "replace")) > MAX_TRACK_BYTES:
        raise ApiError(413, "payload_too_large", "subtitle track exceeds 5 MB")
    track_id = uuid.uuid4().hex
    ctx.media.add_track(
        track_id, session.media.mediaId, body.lang or "und", body.kind, body.label
    )
    session.raw_tracks[track_id] = body
    job_id: str | None = None
    for processor in list(ctx.hub.track_processors):
        job_id = processor(ctx, session, body, track_id) or job_id
    return UploadTrackResponse(trackId=track_id, jobId=job_id)


@router.post(
    "/sessions/{id}/autosync",
    response_model=AutosyncResponse,
    response_model_exclude_none=True,
    responses=ERRORS,
)
def autosync(id: str, body: AutosyncRequest, request: Request) -> AutosyncResponse:
    ctx = get_ctx(request)
    session = _session(request, id)
    if body.trackId not in session.raw_tracks and not any(
        t.get("id") == body.trackId for t in session.tracks
    ):
        raise ApiError(404, "unknown_track", f"unknown track {body.trackId}")
    if ctx.hub.autosync_handler is None:
        return not_implemented()  # type: ignore[return-value]
    try:
        result: AutosyncResponse = ctx.hub.autosync_handler(ctx, session, body)
    except ValueError as e:
        raise ApiError(422, "autosync_failed", str(e)) from e
    return result
