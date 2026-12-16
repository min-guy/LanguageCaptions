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
import logging
import os
import re
from pathlib import Path
from typing import Any

from app.contracts import MediaRef

# Format choice works the same on every site: best video + best audio (or the best single file), with the sort
# order deciding *which* best: up to 1080p, H.264/AAC/MP4 preferred (plays everywhere). HEVC is skipped because
# Chromium (the app's player) can't decode it on most machines.
log = logging.getLogger("lla.downloads")

DEFAULT_QUALITY = "bv*[vcodec!*=hevc][vcodec!*=hvc1]+ba/b[vcodec!*=hevc][vcodec!*=hvc1]/bv*+ba/b"
FORMAT_SORT = ["res:1080", "vcodec:h264", "acodec:aac", "ext:mp4:m4a"]

#: yt-dlp error text -> what to tell the user (checked in order, case-insensitive). No site-specific rules.
FRIENDLY_ERRORS: list[tuple[tuple[str, ...], str]] = [
    (("drm",), "This stream is DRM-protected; downloading it is not supported."),
    (("sign in", "log in", "login", "logged-in", "logged in", "authentication", "cookies", "members-only",
      "member", "subscriber"),
     ("This site needs you to be signed in. Pick your browser under Settings → General → \"Downloads: use my "
      "sign-ins\" and try again.")),
    (("geo", "not available in your country", "your location", "region"),
     "This video isn't available in your region."),
    (("private video", "has been removed", "was deleted", "been deleted", "no longer available",
      "video unavailable", "does not exist", "http error 404"),
     "The video is private, removed or no longer available."),
    (("unsupported url",),
     ("No video found on this page. Open the video's own page, or play it in the browser and use the "
      "extension's download button.")),
    (("http error 403", "forbidden"),
     ("The site refused the download (HTTP 403). Play the video in the browser and use the extension's download "
      "button, which sends the browser's own request.")),
]


def friendly_error(msg: str) -> str | None:
    """A plain-language explanation for a yt-dlp error, or None."""
    low = msg.lower()
    for keys, text in FRIENDLY_ERRORS:
        if any(k in low for k in keys):
            return text
    return None


class DownloadFailed(RuntimeError):
    """A download that can't succeed as is; the message is meant for the user."""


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
            {"strategy": "captured", "url": req.streamUrl, "pageUrl": req.pageUrl, "headers": req.headers or {},
             "mediaId": media_id, "quality": req.quality, "linkTo": req.mediaId},
            media_id=media_id,
        )
        return media_id, str(job.id)
    if req.strategy == "ingest":
        from app.media.ingest import start_ingest

        return start_ingest(engine, req)
    raise ValueError(f"unknown strategy {req.strategy!r}")


_ISO639_B = {"ger": "de", "chi": "zh", "fre": "fr", "dut": "nl", "gre": "el", "per": "fa", "cze": "cs", "rum": "ro",
             "slo": "sk", "alb": "sq", "arm": "hy", "baq": "eu", "bur": "my", "geo": "ka", "ice": "is", "mac": "mk",
             "mao": "mi", "may": "ms", "tib": "bo", "wel": "cy"}


def norm_lang(code: str | None) -> str | None:
    """Two-letter base language of a subtitle/audio label as sites write it: `ja`, `jpn`, `ja-JP`, `en_US`,
    `zh-Hans`, `ger`, `Japanese` → `ja`/…; None for `und`, empty or unknown labels."""
    from yt_dlp.utils import ISO639Utils  # type: ignore[import-untyped]

    from app.media.library import LANG_HINTS

    base = re.split(r"[-_.]", (code or "").strip().lower(), maxsplit=1)[0]
    if not base or base in ("und", "zxx", "mul", "mis"):
        return None
    if base in LANG_HINTS:
        return LANG_HINTS[base]
    if len(base) == 2 and base.isalpha():
        return base
    if len(base) == 3:
        return _ISO639_B.get(base) or ISO639Utils.long2short(base)
    return None


def pick_subtitles(info: dict[str, Any], wanted: list[str]) -> list[str]:
    """The exact subtitle keys to save from a video, the same rule for every site:

    * tracks the site provides (`subtitles`) in a wanted language, however the site spells it (`ja`, `jpn`,
      `ja-JP`), plus tracks with no usable language label (they can't be judged, and there are rarely many);
    * automatic captions (`automatic_captions`, e.g. YouTube's) only in a wanted language and only originals:
      `en`, `en-orig`, regional/script variants (`pt-BR`, `zh-Hans`); never machine translations (`ja-en`).
    """
    want = {w for w in (norm_lang(x) for x in wanted) if w}
    keys: list[str] = []
    for key in info.get("subtitles") or {}:
        if key == "live_chat":
            continue
        lang = norm_lang(key)
        if lang is None or lang in want:
            keys.append(key)
    for key in info.get("automatic_captions") or {}:
        base, _, rest = key.partition("-")
        if norm_lang(base) in want and (not rest or rest == "orig" or rest[:1].isupper()) and key not in keys:
            keys.append(key)
    first = norm_lang(wanted[0]) if wanted else None
    return sorted(keys, key=lambda k: norm_lang(k.partition("-")[0]) != first)  # the video's own language first


def _wanted_langs(engine: Any, *extra: str | None) -> list[str]:
    """Subtitle languages to keep: the video's own language first, then the study and help languages (every
    language the app supports while no study language is set yet)."""
    from app.subtitles.langdetect import SUPPORTED

    try:
        s = engine.settings.get()
        langs = [*extra, *(s.targetLangs or SUPPORTED), s.helpLang or "en"]
    except Exception:  # noqa: BLE001
        langs = [*extra, *SUPPORTED]
    return list(dict.fromkeys(x for x in langs if x))


def js_runtimes() -> dict[str, dict[str, str]]:
    """JavaScript runtimes yt-dlp may use (YouTube needs one to read its player). The desktop app passes its own
    Electron binary as Node (`LLA_NODE`, run with ELECTRON_RUN_AS_NODE=1), so the installed app always has one."""
    import shutil

    found: dict[str, dict[str, str]] = {}
    for name, exe in (("deno", "deno"), ("node", "node"), ("bun", "bun"), ("quickjs", "qjs")):
        path = os.environ.get("LLA_NODE") if name == "node" and os.environ.get("LLA_NODE") else shutil.which(exe)
        if path:
            found[name] = {"path": path}
    return found or {"deno": {}}


def _cookies_browser(engine: Any) -> str | None:
    try:
        user = engine.settings.get().user or {}
    except Exception:  # noqa: BLE001
        return None
    b = (user.get("downloads") or {}).get("cookiesFrom")
    return str(b) if b else None


def ytdlp_options(engine: Any, payload: dict[str, Any], out_dir: Path, hook: Any = None) -> dict[str, Any]:
    """yt-dlp options shared by every site (no per-site settings)."""
    opts: dict[str, Any] = {
        "outtmpl": str(out_dir / f"{payload['mediaId']}.%(ext)s"),
        "format": payload.get("quality") or DEFAULT_QUALITY,
        "format_sort": FORMAT_SORT,
        "merge_output_format": "mp4",
        "writesubtitles": True,
        "writeautomaticsub": True,
        "subtitlesformat": "vtt/srt/best",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "progress_hooks": [hook] if hook else [],
        "continuedl": True,
        "retries": 5,
        "fragment_retries": 10,
        "extractor_retries": 3,
        "socket_timeout": 30,
        "concurrent_fragment_downloads": 4,
        "allow_unplayable_formats": False,
        "js_runtimes": js_runtimes(),
        "ignore_no_formats_error": False,
    }
    if payload.get("headers"):
        opts["http_headers"] = {k: v for k, v in dict(payload["headers"]).items()
                                if k.lower() not in ("range", "content-length", "host")}
    if browser := _cookies_browser(engine):
        opts["cookiesfrombrowser"] = (browser,)
    return opts


def pick_video(info: dict[str, Any]) -> dict[str, Any]:
    """The one video to download from what a page returned. A page with an embedded player often comes back as a
    "playlist" (every <video> on it, or a series): take the entry that has the most to watch (longest; else the
    first). Raises DownloadFailed for live streams and empty pages."""
    seen = 0
    while info.get("_type") in ("playlist", "multi_video") and seen < 5:
        entries = [e for e in (info.get("entries") or []) if isinstance(e, dict)]
        if not entries:
            raise DownloadFailed("No video found on this page.")
        info = max(entries, key=lambda e: float(e.get("duration") or 0)) if any(
            e.get("duration") for e in entries) else entries[0]
        seen += 1
    if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
        raise DownloadFailed("This is a live stream. Download it after it ends, if the site keeps a recording.")
    return info


def run_ytdlp(engine: Any, payload: dict[str, Any], progress: Any) -> Path:
    """Download with yt-dlp; returns the media file path. Raises NetworkUnavailable offline."""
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

    opts = ytdlp_options(engine, payload, out_dir, hook)
    try:
        info = _ytdlp_fetch(engine, payload["url"], opts, media_id)
    except DownloadFailed:
        raise
    except Exception as e:
        from app.net import NetworkUnavailable, is_network_error

        info_exc = getattr(e, "exc_info", None)  # yt-dlp DownloadError wraps the cause
        exc = info_exc[1] if info_exc else e
        if isinstance(e, NetworkUnavailable) or is_network_error(exc):
            raise NetworkUnavailable(str(e)) from e
        msg = str(e)
        if "403" in msg or "forbidden" in msg.lower():  # e.g. bot protection: retry looking like a browser
            try:
                info = _ytdlp_fetch(engine, payload["url"], {**opts, "impersonate": _chrome()}, media_id)
            except Exception as e2:
                raise DownloadFailed(friendly_error(str(e2)) or str(e2)) from e2
        else:
            raise DownloadFailed(f"{friendly_error(msg) or 'Download failed.'} ({_short(msg)})") from e
    path = _output_path(info)
    if title := info.get("title"):
        engine.db.execute("UPDATE media SET title=? WHERE id=?", (title, media_id))
    return path


def _chrome() -> Any:
    from yt_dlp.networking.impersonate import ImpersonateTarget  # type: ignore[import-untyped]

    return ImpersonateTarget.from_str("chrome")


def _short(msg: str) -> str:
    msg = msg.replace("ERROR: ", "").strip()
    return msg if len(msg) <= 160 else msg[:157] + "..."


def _ytdlp_fetch(engine: Any, url: str, opts: dict[str, Any], media_id: str) -> dict[str, Any]:
    """Look at the page, pick the video, download it, then (best effort) its subtitles.

    Subtitles are a second pass with errors ignored: a site refusing one caption track (rate limits, a broken
    translation) must never fail the video download itself.
    """
    import copy

    import yt_dlp  # type: ignore[import-untyped]

    video_opts = {**opts, "writesubtitles": False, "writeautomaticsub": False}
    with yt_dlp.YoutubeDL(video_opts) as ydl:
        info = ydl.extract_info(url, download=False, process=False)
        if not isinstance(info, dict):
            raise DownloadFailed("No video found on this page.")
        if info.get("_type") in ("url", "url_transparent"):  # resolve redirects to another extractor first
            info = ydl.extract_info(info["url"], download=False, process=False, ie_key=info.get("ie_key"))
        if info.get("_type") in ("playlist", "multi_video"):
            info = ydl.process_ie_result(info, download=False)  # resolve entries to compare them
        info = pick_video(info)
        picked = copy.deepcopy(info)
        result = ydl.process_ie_result(info, download=True)
    done = result if isinstance(result, dict) else info
    if opts.get("writesubtitles") or opts.get("writeautomaticsub"):
        orig = picked.get("language") or done.get("language")
        wanted = _wanted_langs(engine, orig, (engine.media.get(media_id) or {}).get("lang"))
        keys = pick_subtitles(done, wanted)
        if not keys:
            return done
        # exact keys (yt-dlp treats these as case-insensitive prefix regexes, hence the escaping and anchoring)
        sub_opts = {**opts, "subtitleslangs": [re.escape(k) + "$" for k in keys], "skip_download": True,
                    "ignoreerrors": True, "progress_hooks": []}
        try:
            with yt_dlp.YoutubeDL(sub_opts) as ydl:
                ydl.process_ie_result(picked, download=True)
        except Exception as e:  # noqa: BLE001
            log.warning("subtitles for %s not saved: %s", media_id, e)
    return done


def _output_path(info: dict[str, Any]) -> Path:
    """Where yt-dlp wrote the (merged) file."""
    for d in info.get("requested_downloads") or []:
        if d.get("filepath") and Path(d["filepath"]).exists():
            return Path(d["filepath"])
    p = Path(info.get("filepath") or info.get("_filename") or "")
    for cand in (p, p.with_suffix(".mp4")):
        if str(cand) and cand.exists():
            return cand
    raise DownloadFailed("The download finished but no video file was written.")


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
        raise DownloadFailed(_explain_stream_failure(payload["url"], payload.get("headers") or {}, r.stderr))
    return out


BLOCKED = ("This site won't hand the video to the app: it sent a web page (or refused) instead of the video. "
           "Use the extension's \"In-browser\" save, which saves it inside the page you're watching.")


def _explain_stream_failure(url: str, headers: dict[str, str], stderr: str) -> str:
    """Why ffmpeg couldn't read a captured stream, in plain words: one short request for the start of the URL
    tells a refused request or a web page (sign-in, error or bot-check page) apart from a broken stream."""
    import urllib.error
    import urllib.request

    last = (stderr.strip().splitlines() or ["no details"])[-1][:200]
    keep = {k: v for k, v in headers.items() if k.lower() not in ("range", "content-length", "host")}
    if not url.lower().startswith(("http://", "https://")):
        return f"The video stream couldn't be read ({last})."
    try:
        req = urllib.request.Request(url, headers={**keep, "Range": "bytes=0-4095"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            ctype = resp.headers.get("Content-Type", "").lower()
            head = resp.read(4096).lstrip()[:64].lower()
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 429, 503):
            return f"{BLOCKED} (HTTP {e.code})"
        return f"The video stream couldn't be fetched (HTTP {e.code})."
    except (OSError, ValueError):
        return f"The video stream couldn't be read ({last})."
    if "html" in ctype or head.startswith((b"<!doctype", b"<html", b"<head")):
        return BLOCKED
    return f"The video stream couldn't be read ({last})."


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
    from app.net import NetworkUnavailable

    path: Path | None = None
    if payload.get("strategy") == "captured" and payload.get("pageUrl") and payload["pageUrl"] != payload["url"]:
        # Same order for every site: the page first (title, subtitles, best quality when yt-dlp understands the
        # site), then the stream the browser played, then ffmpeg with the browser's headers.
        try:
            # only the browser's User-Agent: the captured Cookie/Authorization belong to the stream's host
            ua = {k: v for k, v in (payload.get("headers") or {}).items() if k.lower() == "user-agent"}
            path = run_ytdlp(engine, {**payload, "url": payload["pageUrl"], "headers": ua}, progress)
        except NetworkUnavailable:
            raise
        except Exception as e:
            if "DRM" in str(e) or "live stream" in str(e):
                raise
            log.info("page %s: %s; using the captured stream", payload["pageUrl"], e)
    if path is None:
        try:
            path = run_ytdlp(engine, payload, progress)
        except Exception as e:
            if payload.get("strategy") != "captured" or isinstance(e, NetworkUnavailable) or "DRM" in str(e) \
                    or "live stream" in str(e):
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
