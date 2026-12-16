"""media routes: library, import, detail, link, and playback streaming for the desktop player."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel

from app.api.common import ERRORS, ApiError, get_ctx
from app.contracts import (
    ImportMediaRequest,
    ImportMediaResponse,
    MediaDetail,
    MediaLinkRequest,
    MediaLinkResponse,
    MediaListResponse,
    MediaRef,
    MediaSummary,
    SubtitleTrack,
)
from app.media import library

router = APIRouter(tags=["media"])

_MIME = {".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm", ".mkv": "video/x-matroska",
         ".mov": "video/quicktime", ".ogv": "video/ogg", ".mp3": "audio/mpeg", ".m4a": "audio/mp4",
         ".opus": "audio/ogg", ".ogg": "audio/ogg", ".flac": "audio/flac", ".wav": "audio/wav",
         ".aac": "audio/aac"}


def _ref(row: dict[str, Any]) -> MediaRef:
    return MediaRef(
        mediaId=row["id"], source=row["source"], site=row.get("site"), title=row.get("title"),
        episode=row.get("episode"), url=row.get("source_ref"), durationMs=row.get("duration_ms"),
    )


def _summary(ctx: Any, row: dict[str, Any]) -> MediaSummary:
    return MediaSummary(
        media=_ref(row), lang=row.get("lang"), addedAt=row["added_at"],
        lastPositionMs=row.get("last_position_ms"), localPath=row.get("local_path"),
        comprehension=library.cached_comprehension(ctx, row["id"]),
    )


@router.get("/media", response_model=MediaListResponse, response_model_exclude_none=True,
            responses=ERRORS)
def list_media(request: Request, lang: str | None = None, q: str | None = None) -> MediaListResponse:
    ctx = get_ctx(request)
    rows = ctx.media.list(limit=5000)
    if lang:
        rows = [r for r in rows if r.get("lang") == lang]
    if q:
        ql = q.lower()
        rows = [r for r in rows if ql in (r.get("title") or "").lower()]
    items = [_summary(ctx, r) for r in rows]
    return MediaListResponse(items=items, total=len(items))


@router.post("/media/import", response_model=ImportMediaResponse, response_model_exclude_none=True,
             responses=ERRORS)
def import_media(body: ImportMediaRequest, request: Request) -> ImportMediaResponse:
    ctx = get_ctx(request)
    if body.path:
        try:
            done = library.import_path(ctx, Path(body.path), body.lang, body.title)
        except FileNotFoundError as e:
            raise ApiError(404, "not_found", f"no such file or folder: {e}") from e
        if not done:
            p = Path(body.path).expanduser()
            if p.is_file():
                return ImportMediaResponse(mediaId=library.local_media_id(p))
            raise ApiError(422, "no_media", "no new media files found")
        return ImportMediaResponse(mediaId=done[0][0], jobId=done[0][1])
    if body.url:
        from app.media.importer import import_url

        media_id, job_id = import_url(ctx, body.url, body.lang, body.title)
        return ImportMediaResponse(mediaId=media_id, jobId=job_id)
    raise ApiError(422, "bad_request", "give `path` or `url`")


class ImportManyResponse(BaseModel):
    items: list[ImportMediaResponse]


@router.post("/media/import-folder", response_model=ImportManyResponse, responses=ERRORS)
def import_folder(body: ImportMediaRequest, request: Request) -> ImportManyResponse:
    """Import every media file under a folder (one process_media job each)."""
    if not body.path:
        raise ApiError(422, "bad_request", "give `path`")
    try:
        done = library.import_path(get_ctx(request), Path(body.path), body.lang)
    except FileNotFoundError as e:
        raise ApiError(404, "not_found", f"no such folder: {e}") from e
    return ImportManyResponse(items=[ImportMediaResponse(mediaId=m, jobId=j) for m, j in done])


@router.get("/media/{id}", response_model=MediaDetail, response_model_exclude_none=True,
            responses=ERRORS)
def get_media(id: str, request: Request) -> MediaDetail:
    from app.subtitles.sessions import session_tracks

    ctx = get_ctx(request)
    row = ctx.media.get(id)
    if row is None:
        raise ApiError(404, "not_found", f"unknown media {id}")
    aliases = [r["url_pattern"] or r["title_norm"] for r in ctx.db.query(
        "SELECT url_pattern, title_norm FROM media_alias WHERE media_id=?", (id,))]
    comp = library.cached_comprehension(ctx, id) or library.update_comprehension(ctx, id)
    return MediaDetail(
        media=_ref(row), lang=row.get("lang"), addedAt=row["added_at"],
        lastPositionMs=row.get("last_position_ms"), localPath=row.get("local_path"),
        subOffsetMs=row.get("sub_offset_ms"), comprehension=comp,
        tracks=[SubtitleTrack(**t) for t in session_tracks(ctx, id)],
        aliases=[a for a in aliases if a],
    )


@router.post("/media/{id}/link", response_model=MediaLinkResponse, responses=ERRORS)
def link_media(id: str, body: MediaLinkRequest, request: Request) -> MediaLinkResponse:
    from app.media.identity import link

    ctx = get_ctx(request)
    for mid in (id, body.otherMediaId):
        if ctx.media.get(mid) is None:
            raise ApiError(404, "not_found", f"unknown media {mid}")
    link(ctx, id, body.otherMediaId, body.relation or "mirror")
    return MediaLinkResponse(mediaId=id, linkedMediaId=body.otherMediaId)


class PlaybackInfo(BaseModel):
    mediaId: str
    status: str  # "ready" | "processing" | "missing"
    streamPath: str | None = None
    jobId: str | None = None
    subOffsetMs: int = 0
    lastPositionMs: int | None = None
    pageUrl: str | None = None  # the web page a streamed item was watched on (no file here: watch it there)


@router.get("/media/{id}/playback", response_model=PlaybackInfo, responses=ERRORS)
def playback_info(id: str, request: Request) -> PlaybackInfo:
    ctx = get_ctx(request)
    row = ctx.media.get(id)
    if row is None:
        raise ApiError(404, "not_found", f"unknown media {id}")
    running = ctx.db.query_one(
        "SELECT id FROM job WHERE media_id=? AND kind='process_media' AND status IN "
        "('queued','running') ORDER BY created_at DESC LIMIT 1", (id,))
    path = library.playable_path(ctx, id)
    status = "processing" if running else ("ready" if path else "missing")
    if status == "processing" and path is not None and path.suffix.lower() in (".mp4", ".webm"):
        status = "ready"  # the original plays directly while subtitles are still being processed
    return PlaybackInfo(
        mediaId=id, status=status, jobId=running["id"] if running else None,
        streamPath=f"/api/v1/media/{id}/stream" if path else None,
        subOffsetMs=row.get("sub_offset_ms") or 0, lastPositionMs=row.get("last_position_ms"),
        pageUrl=url if (url := row.get("source_ref")) and str(url).startswith(("https://", "http://")) else None,
    )


class OffsetBody(BaseModel):
    offsetMs: int


@router.put("/media/{id}/offset", response_model=OffsetBody, responses=ERRORS)
def set_offset(id: str, body: OffsetBody, request: Request) -> OffsetBody:
    ctx = get_ctx(request)
    if not ctx.db.execute("UPDATE media SET sub_offset_ms=? WHERE id=?", (body.offsetMs, id)):
        raise ApiError(404, "not_found", f"unknown media {id}")
    return body


class LangBody(BaseModel):
    lang: str | None = None


@router.put("/media/{id}/lang", response_model=LangBody, responses=ERRORS)
def set_lang(id: str, body: LangBody, request: Request) -> LangBody:
    """The language spoken in this media (picked in the panel); None = detect automatically."""
    ctx = get_ctx(request)
    if not ctx.db.execute("UPDATE media SET lang=? WHERE id=?", (body.lang, id)):
        raise ApiError(404, "not_found", f"unknown media {id}")
    return body


@router.get("/media/{id}/stream", responses=ERRORS)
def stream(id: str, request: Request) -> Response:
    """Serve the playable file with HTTP Range support (for <video>)."""
    path = library.playable_path(get_ctx(request), id)
    if path is None:
        raise ApiError(404, "not_found", f"media {id} has no playable file")
    size = path.stat().st_size
    mime = _MIME.get(path.suffix.lower(), "application/octet-stream")
    rng = request.headers.get("range")
    start, end = 0, size - 1
    status = 200
    if rng and rng.startswith("bytes="):
        a, _, b = rng[6:].split(",")[0].partition("-")
        try:
            if a:
                start = int(a)
                end = int(b) if b else size - 1
            else:
                start = max(0, size - int(b))
        except ValueError:
            raise ApiError(416, "bad_range", "invalid Range header") from None
        if start >= size or start > end:
            return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
        end = min(end, size - 1)
        status = 206
    length = end - start + 1

    def body() -> Any:
        with open(path, "rb") as f:
            f.seek(start)
            left = length
            while left > 0:
                chunk = f.read(min(1 << 20, left))
                if not chunk:
                    break
                left -= len(chunk)
                yield chunk

    headers = {"Accept-Ranges": "bytes", "Content-Length": str(length), "Cache-Control": "no-store"}
    if status == 206:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    return StreamingResponse(body(), status_code=status, media_type=mime, headers=headers)


