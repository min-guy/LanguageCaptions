"""Stream downloads for offline study (§A6.5).

Strategies (tried in the order the client chooses, `POST /downloads`):
1. ``url``      — yt-dlp with the page URL (YouTube and any site yt-dlp supports).
2. ``captured`` — the stream URL + request headers captured by the extension, handed to yt-dlp
                  (which drives ffmpeg for HLS/DASH). Disguised segments: 6J (`-extension_picky 0`).
3. ``ingest``   — segments fetched in-frame by the extension and sent over WS (`ingest.segment`);
                  assembled locally, see `app.media.ingest` (6J).

DRM (Widevine/PlayReady) is out of scope: such downloads fail with a clear message.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from app.contracts import MediaRef

DEFAULT_QUALITY = "bestvideo[height<=1080][vcodec!*=hevc]+bestaudio/best[height<=1080]/best"


def url_media_id(url: str) -> str:
    """Stable media id for a URL."""
    return "url-" + hashlib.sha1(url.strip().encode()).hexdigest()[:16]


def downloads_dir(engine: Any) -> Path:
    """Folder for downloaded videos: "Downloads" in the library, so saved videos show up there."""
    from app.media.folders import library_root

    d = library_root() / "Downloads"
    d.mkdir(parents=True, exist_ok=True)
    return d


def start_url_download(
    engine: Any, url: str, *, lang: str | None = None, title: str | None = None,
    quality: str | None = None, link_to: str | None = None,
) -> tuple[str, str]:
    """Queue a yt-dlp download of a page URL (strategy 1)."""
    media_id = url_media_id(url)
    yt = "youtube.com" in url or "youtu.be" in url
    ref = MediaRef(mediaId=media_id, source="youtube_saved" if yt else "local", url=url,
                   title=title or url)
    engine.media.upsert(ref, lang)
    job = engine.jobs.enqueue(
        "download",
        {"strategy": "url", "url": url, "mediaId": media_id, "quality": quality, "linkTo": link_to},
        media_id=media_id,
    )
    return media_id, str(job.id)


def start_download(engine: Any, req: Any) -> tuple[str, str]:
    """Entry point for `POST /downloads` (DownloadRequest)."""
    if req.strategy == "url":
        if not req.pageUrl:
            raise ValueError("strategy 'url' needs pageUrl")
        return start_url_download(engine, req.pageUrl, quality=req.quality, link_to=req.mediaId)
    if req.strategy == "captured":
        if not req.streamUrl:
            raise ValueError("strategy 'captured' needs streamUrl")
        media_id = url_media_id(req.streamUrl if not req.pageUrl else req.pageUrl)
        engine.media.upsert(
            MediaRef(mediaId=media_id, source="local", url=req.pageUrl or req.streamUrl,
                     title=req.pageUrl or req.streamUrl), None)
        job = engine.jobs.enqueue(
            "download",
            {"strategy": "captured", "url": req.streamUrl, "headers": req.headers or {},
             "mediaId": media_id, "quality": req.quality, "linkTo": req.mediaId},
            media_id=media_id,
        )
        return media_id, str(job.id)
    if req.strategy == "ingest":
        from app.media.ingest import start_ingest

        return start_ingest(engine, req)
    raise ValueError(f"unknown strategy {req.strategy!r}")


def _sub_langs(engine: Any, *extra: str | None) -> list[str]:
    """Subtitle languages to save: the video's own language first, then study + help languages."""
    try:
        s = engine.settings.get()
        langs = [*extra, *(s.targetLangs or []), s.helpLang or "en"]
    except Exception:  # noqa: BLE001
        langs = [*extra, "en"]
    out: list[str] = []
    for lang in dict.fromkeys(x for x in langs if x):
        out += [lang, f"{lang}.*", f"{lang}-*"]
    return out


def run_ytdlp(engine: Any, payload: dict[str, Any], progress: Any) -> Path:
    """Download with yt-dlp; returns the media file path. Raises NetworkUnavailable offline."""
    import yt_dlp  # type: ignore[import-untyped]

    engine.net.guard("download")
    media_id = payload["mediaId"]
    out_dir = downloads_dir(engine)

    def hook(d: dict[str, Any]) -> None:
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            if total:
                progress(min(0.95, 0.9 * d.get("downloaded_bytes", 0) / total), "Downloading")
        if engine.net.offline:
            from app.net import OfflineError

            raise OfflineError("Offline mode switched on during download")

    opts: dict[str, Any] = {
        "outtmpl": str(out_dir / f"{media_id}.%(ext)s"),
        "format": payload.get("quality") or DEFAULT_QUALITY,
        "merge_output_format": "mp4",
        "writesubtitles": True,
        "writeautomaticsub": True,
        "subtitleslangs": _sub_langs(engine, (engine.media.get(media_id) or {}).get("lang")),
        "subtitlesformat": "vtt/srt/best",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "progress_hooks": [hook],
        "continuedl": True,
        "retries": 5,
        "fragment_retries": 10,
        "concurrent_fragment_downloads": 4,
        "allow_unplayable_formats": False,
    }
    if payload.get("headers"):
        opts["http_headers"] = dict(payload["headers"])
    with yt_dlp.YoutubeDL(opts) as ydl:
        try:
            # look first, so the subtitles in the video's original language are saved too
            info = ydl.extract_info(payload["url"], download=False)
            orig = info.get("language") if isinstance(info, dict) else None
            if orig:
                ydl.params["subtitleslangs"] = _sub_langs(engine, orig, str(orig).split("-")[0],
                                                          (engine.media.get(media_id) or {}).get("lang"))
            info = ydl.process_ie_result(info, download=True)
        except yt_dlp.utils.DownloadError as e:
            msg = str(e)
            if "DRM" in msg:
                raise RuntimeError("This stream is DRM-protected; downloading it is not supported") from e
            from app.net import is_network_error

            if is_network_error(e.exc_info[1] if e.exc_info else e):
                from app.net import NetworkUnavailable

                raise NetworkUnavailable(msg) from e
            raise
        path = Path(ydl.prepare_filename(info))
    if not path.exists():
        mp4 = path.with_suffix(".mp4")
        path = mp4 if mp4.exists() else path
    if title := info.get("title"):
        engine.db.execute("UPDATE media SET title=? WHERE id=?", (title, media_id))
    return path


def run_ffmpeg_capture(engine: Any, payload: dict[str, Any], progress: Any) -> Path:
    """Strategy 2 fallback: ffmpeg with the captured request headers, stream-copied into MP4."""
    import subprocess

    from app.media.transcode import ffmpeg_bin

    engine.net.guard()
    out = downloads_dir(engine) / f"{payload['mediaId']}.mp4"
    headers = "".join(f"{k}: {v}\r\n" for k, v in (payload.get("headers") or {}).items()
                      if k.lower() not in ("range", "content-length", "host"))
    args = [ffmpeg_bin(), "-hide_banner", "-nostdin", "-y", "-loglevel", "error",
            "-protocol_whitelist", "file,http,https,tcp,tls,crypto,data"]
    if headers:
        args += ["-headers", headers]
    args += ["-i", payload["url"], "-map", "0:v:0?", "-map", "0:a:0?", "-c", "copy",
             "-bsf:a", "aac_adtstoasc", "-movflags", "+faststart", str(out)]
    progress(0.1, "Downloading stream (ffmpeg)")
    r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=6 * 3600, check=False)
    if r.returncode != 0 or not out.exists() or out.stat().st_size < 1024:
        out.unlink(missing_ok=True)
        raise RuntimeError(f"stream download failed: {r.stderr[-300:]}")
    return out


def _named(engine: Any, media_id: str, path: Path) -> Path:
    """Rename `<mediaId>.mp4` to the video's title (it sits in the user's Library/Downloads folder)."""
    import re

    from app.media.folders import unique_dest

    row = engine.media.get(media_id)
    title = (row or {}).get("title") or ""
    if row and row.get("episode") and row["episode"] not in title:
        title = f"{title} {row['episode']}"
    safe = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", title); safe = re.sub(r"\s+", " ", safe).strip(" .")[:120]
    if not safe:
        return path
    dest = unique_dest(path.parent, safe + path.suffix)
    try:
        path.rename(dest)
    except OSError:
        return path
    # subtitles yt-dlp saved next to it (<mediaId>.ja.vtt …) follow the new name
    from app.media.library import SUB_EXTS

    for f in list(path.parent.glob(f"{path.stem}.*")):
        if f.suffix.lower() in SUB_EXTS and f.is_file():
            try:
                f.rename(f.with_name(dest.stem + f.name[len(path.stem):]))
            except OSError:
                pass
    return dest


def download_job(engine: Any, payload: dict[str, Any], progress: Any) -> dict[str, Any]:
    """Download job: yt-dlp, falling back to ffmpeg with captured headers; then import."""
    from app.media.identity import link
    from app.media.library import process_media

    try:
        path = run_ytdlp(engine, payload, progress)
    except Exception as e:
        from app.net import NetworkUnavailable

        if payload.get("strategy") != "captured" or isinstance(e, NetworkUnavailable) or "DRM" in str(e):
            raise
        path = run_ffmpeg_capture(engine, payload, progress)  # 6J fallback (403/410, odd players)
    media_id = payload["mediaId"]
    path = _named(engine, media_id, path)
    engine.db.execute("UPDATE media SET local_path=? WHERE id=?", (str(path), media_id))
    if payload.get("linkTo") and engine.media.get(payload["linkTo"]):
        link(engine, media_id, payload["linkTo"], "offline_copy")
    result = process_media(engine, media_id, path,
                           progress=lambda f, m: progress(0.95 + 0.05 * f, m))
    return {"path": str(path), **result}
