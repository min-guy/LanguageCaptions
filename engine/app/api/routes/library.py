"""library routes: the video library as real folders (browse, new folder, move/rename, add by copy, thumbnails)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.api.common import ERRORS, ApiError, get_ctx
from app.media import folders

router = APIRouter(tags=["library"])


def _guard(fn: Any) -> Any:
    try:
        return fn()
    except folders.LibraryError as e:
        raise ApiError(422, "bad_request", str(e)) from e
    except FileNotFoundError as e:
        raise ApiError(404, "not_found", f"no such folder: {e}") from e


@router.get("/library", responses=ERRORS)
def browse(request: Request, path: str = "") -> dict[str, Any]:
    """Folders and videos in one library folder, plus the whole folder tree for the sidebar."""
    ctx = get_ctx(request)
    out: dict[str, Any] = _guard(lambda: folders.listing(ctx, path))
    out["tree"] = folders.tree()
    return out


class FolderBody(BaseModel):
    parent: str = ""
    name: str


@router.post("/library/folders", responses=ERRORS)
def new_folder(body: FolderBody) -> dict[str, str]:
    return {"path": _guard(lambda: folders.make_folder(body.parent, body.name))}


class MoveBody(BaseModel):
    path: str
    toFolder: str | None = None
    newName: str | None = None


@router.post("/library/move", responses=ERRORS)
def move(body: MoveBody, request: Request) -> dict[str, str]:
    """Move (toFolder) and/or rename (newName) a video or folder."""
    ctx = get_ctx(request)
    return {"path": _guard(lambda: folders.move(ctx, body.path, body.toFolder, body.newName))}


class DeleteBody(BaseModel):
    path: str


@router.post("/library/delete", responses=ERRORS)
def delete(body: DeleteBody, request: Request) -> dict[str, int]:
    """Move a video (with its subtitle files) or a folder to the Trash and drop it from the library."""
    ctx = get_ctx(request)
    return {"removed": _guard(lambda: folders.delete(ctx, body.path))}


@router.delete("/media/{id}", responses=ERRORS)
def forget(id: str, request: Request) -> dict[str, bool]:
    """Remove a video that lives outside the library folder from the list (its file is left alone)."""
    ctx = get_ctx(request)
    if ctx.media.get(id) is None:
        raise ApiError(404, "not_found", f"unknown media {id}")
    folders.forget_media(ctx, id)
    return {"ok": True}


class AddBody(BaseModel):
    sources: list[str]
    folder: str = ""
    move: bool = False  # move instead of copy (a file the app just downloaded: no second copy left in Downloads)


@router.post("/library/add", responses=ERRORS)
def add(body: AddBody, request: Request) -> dict[str, list[str]]:
    """Copy (or with `move`, move) files from elsewhere on disk into a library folder (one library_copy job each)."""
    ctx = get_ctx(request)
    _guard(lambda: folders.resolve(body.folder))
    jobs = []
    for s in body.sources:
        if not Path(s).expanduser().is_file():
            raise ApiError(404, "not_found", f"no such file: {s}")
        jobs.append(str(ctx.jobs.enqueue("library_copy", {"source": s, "folder": body.folder, "move": body.move}).id))
    return {"jobIds": jobs}


@router.get("/media/{id}/thumb", responses=ERRORS)
def thumb(id: str, request: Request) -> FileResponse:
    """A WebP frame from ~10% into the video, cached."""
    from app.media.clips import ClipError, extract_frame
    from app.media.library import media_dirs, playable_path

    ctx = get_ctx(request)
    out = media_dirs(ctx)[1] / "thumbs" / f"{id}.webp"
    if not out.is_file() or out.stat().st_size == 0:  # an empty one was cached by older versions
        src = playable_path(ctx, id)
        row = ctx.db.query_one("SELECT duration_ms FROM media WHERE id=?", (id,))
        if src is None:
            raise ApiError(404, "not_found", "no local file for this media")
        out.parent.mkdir(parents=True, exist_ok=True)
        duration = int((row["duration_ms"] if row else 0) or 0)
        # 10% in; with the length not known yet, 5 s in, then the first frame (short videos)
        tries = [duration // 10] if duration else [5000, 0]
        for i, at in enumerate(tries):
            try:
                extract_frame(src, at, out, max_width=480)
                break
            except ClipError as e:
                if i == len(tries) - 1:
                    raise ApiError(404, "not_found", f"no thumbnail: {e}") from e
    return FileResponse(out, media_type="image/webp", headers={"Cache-Control": "max-age=86400"})


class PrepareBody(BaseModel):
    paths: list[str] = []  # library paths: a folder means every video in it
    mediaIds: list[str] = []
    transcribe: bool = True  # make subtitles first for videos that have none
    redo: bool = True  # translate again videos with an older (not line-by-line) translation
    tgt: str | None = None


@router.post("/library/prepare", responses=ERRORS)
def prepare(body: PrepareBody, request: Request) -> dict[str, Any]:
    """Translate ahead: queue videos to be made ready to watch (one prepare job each, run one at a time)."""
    from app.media.prepare import media_for, queue
    from app.subtitles.sessions import help_lang_for

    ctx = get_ctx(request)
    ids = _guard(lambda: media_for(ctx, body.paths, body.mediaIds))
    return queue(ctx, ids, body.tgt or help_lang_for(ctx), transcribe=body.transcribe, redo=body.redo)


@router.get("/library/ready", responses=ERRORS)
def ready(request: Request) -> dict[str, Any]:
    """Per video: translated, older, subtitles, none or busy (for the Library's badges)."""
    from app.media.prepare import states
    from app.subtitles.sessions import help_lang_for

    ctx = get_ctx(request)
    tgt = help_lang_for(ctx)
    return {"tgt": tgt, "states": states(ctx, tgt)}
