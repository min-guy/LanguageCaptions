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
import time
from pathlib import Path
from typing import Any

from app.contracts import MediaRef
from app.media import hosts, pagesubs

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
    """Work folder for downloads in progress: hidden inside the library (same disk), so the finished video is
    moved, not copied, into the library's top folder under its title (`_named`)."""
    from app.media.folders import library_root

    root = library_root()
    d = root / ".downloading"
    d.mkdir(parents=True, exist_ok=True)
    _move_old_work(root, d)
    return d


def _move_old_work(root: Path, d: Path) -> None:
    """Unfinished in-page saves used to live in <library>/Downloads/.ingest: move them here (so they still
    continue), and drop that folder when nothing else is in it."""
    old = root / "Downloads" / ".ingest"
    if not old.is_dir():
        return
    new = d / ".ingest"
    new.mkdir(exist_ok=True)
    for item in old.iterdir():
        if not (new / item.name).exists():
            try:
                item.rename(new / item.name)
            except OSError as e:
                log.warning("could not move %s: %s", item, e)
    for empty in (old, old.parent):
        try:
            empty.rmdir()  # only when empty: the user's own files stay where they are
        except OSError:
            break


def start_url_download(
    engine: Any, url: str, *, lang: str | None = None, title: str | None = None,
    quality: str | None = None, link_to: str | None = None, subtitles: list[dict[str, Any]] | None = None,
) -> tuple[str, str]:
    """Queue a yt-dlp download of a page URL (strategy 1)."""
    media_id = url_media_id(url)
    yt = "youtube.com" in url or "youtu.be" in url
    ref = MediaRef(mediaId=media_id, source="youtube_saved" if yt else "local", url=url,
                   title=title or url)
    engine.media.upsert(ref, lang)
    job = engine.jobs.enqueue(
        "download",
        {"strategy": "url", "url": url, "mediaId": media_id, "quality": quality, "linkTo": link_to,
         **({"subtitles": subtitles, "pageUrl": url} if subtitles else {})},
        media_id=media_id,
    )
    return media_id, str(job.id)


_INNER_KEYS = ("url", "u", "src", "link", "file", "target", "stream")
_REF_KEYS = ("ref", "referer", "referrer", "origin")


def unwrap_proxy(url: str) -> tuple[str, dict[str, str]] | None:
    """A site's own stream proxy (`https://site/api/hls?url=<real address>&ref=<referer>`) → the real address and
    the headers the proxy adds. Some of these proxies are far slower than the video host (85 s instead of 0.5 s per
    piece was seen), and the host only checks the referrer, which the engine can send. None when `url` is not one."""
    from urllib.parse import parse_qs, urlsplit

    try:
        parts = urlsplit(url)
        q = {k.lower(): v[0] for k, v in parse_qs(parts.query).items() if v}
    except ValueError:
        return None
    inner = next((q[k] for k in _INNER_KEYS if re.match(r"^https?://[^/?#]+\.[^/?#]+", q.get(k, ""))), None)
    if not inner or urlsplit(inner).hostname == parts.hostname:
        return None
    headers: dict[str, str] = {}
    ref = next((q[k] for k in _REF_KEYS if re.match(r"^https?://", q.get(k, ""))), None)
    if ref:
        headers["Referer"] = ref
        headers["Origin"] = "{0.scheme}://{0.netloc}".format(urlsplit(ref))
    return inner, headers


def start_download(engine: Any, req: Any) -> tuple[str, str]:
    """Entry point for `POST /downloads` (DownloadRequest)."""
    if req.strategy == "url":
        if not req.pageUrl:
            raise ValueError("strategy 'url' needs pageUrl")
        return start_url_download(engine, req.pageUrl, quality=req.quality, link_to=req.mediaId,
                                  title=(getattr(req, "title", None) or "").strip()[:300] or None,
                                  subtitles=[t.model_dump(exclude_none=True) for t in (getattr(req, "subtitles", None) or [])])
    if req.strategy == "captured":
        if not req.streamUrl:
            raise ValueError("strategy 'captured' needs streamUrl")
        media_id = url_media_id(req.streamUrl if not req.pageUrl else req.pageUrl)
        engine.media.upsert(
            MediaRef(mediaId=media_id, source="local", url=req.pageUrl or req.streamUrl,
                     title=(getattr(req, "title", None) or "").strip()[:300] or req.pageUrl or req.streamUrl), None)
        job = engine.jobs.enqueue(
            "download",
            {"strategy": "captured", "url": req.streamUrl, "pageUrl": req.pageUrl, "headers": req.headers or {},
             "mediaId": media_id, "quality": req.quality, "linkTo": req.mediaId,
             "subtitles": [t.model_dump(exclude_none=True) for t in (getattr(req, "subtitles", None) or [])]},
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


# Language names as sites spell them in subtitle labels (the app's own languages are in library.LANG_HINTS).
_LANG_NAMES = {
    "arabic": "ar", "bengali": "bn", "bulgarian": "bg", "catalan": "ca", "croatian": "hr", "czech": "cs",
    "danish": "da", "dutch": "nl", "estonian": "et", "filipino": "tl", "fil": "tl", "tagalog": "tl", "finnish": "fi",
    "french": "fr", "greek": "el", "hebrew": "he", "hindi": "hi", "hungarian": "hu", "indonesian": "id",
    "italian": "it", "latvian": "lv", "lithuanian": "lt", "malay": "ms", "norwegian": "no", "bokmal": "nb",
    "bokmål": "nb", "persian": "fa", "farsi": "fa", "polish": "pl", "portuguese": "pt", "brazilian": "pt",
    "romanian": "ro", "serbian": "sr", "slovak": "sk", "slovenian": "sl", "spanish": "es", "castilian": "es",
    "swedish": "sv", "tamil": "ta", "telugu": "te", "thai": "th", "turkish": "tr", "ukrainian": "uk", "urdu": "ur",
    "mandarin": "zh", "cantonese": "zh", "hangul": "ko",
}


def norm_lang(code: str | None) -> str | None:
    """Two-letter base language of a subtitle/audio label as sites write it: `ja`, `jpn`, `ja-JP`, `en_US`,
    `zh-Hans`, `ger`, `Japanese`, `Japanese (SDH)`, `chinese (simplified)`, `Simplified Chinese`,
    `Portuguese (Brazil)`, `English [CC]` → `ja`/`zh`/`pt`/…; None for `und`, empty or unknown labels."""
    from yt_dlp.utils import ISO639Utils  # type: ignore[import-untyped]

    from app.media.library import LANG_HINTS

    text = (code or "").strip().lower()
    base = re.split(r"[-_.\s(\[,/]", text, maxsplit=1)[0]
    if not base or base in ("und", "zxx", "mul", "mis"):
        return None
    names = {**_LANG_NAMES, **LANG_HINTS}
    if base in names:
        return names[base]
    if len(base) == 2 and base.isalpha():
        return base
    if len(base) == 3 and base.isalpha() and base == text:  # a bare ISO 639-2 code (`ger`, `nob`)
        return _ISO639_B.get(base) or ISO639Utils.long2short(base)
    # a name anywhere in a longer label ("Simplified Chinese", "Brazilian Portuguese"); never a short word
    # guessed as a code ("sdh" is a language code too)
    for word in re.split(r"[^a-zà-ÿ]+", text):
        if len(word) >= 4 and word in names:
            return names[word]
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


def _height(quality: str | None) -> int | None:
    m = re.fullmatch(r"(\d{3,4})p?", (quality or "").strip().lower())
    return int(m.group(1)) if m else None


def format_for(quality: str | None) -> str:
    """yt-dlp format for the panel's quality choice: "720" (or "720p") = the best video up to 720 lines plus the
    best audio, the best there is when nothing is that small; "best", empty or None = the best video and audio.
    (Passed through as is, "720" is a format id no site has, and "best" the best single file with sound, which on
    YouTube is 360p.) Anything else is taken as a yt-dlp format string."""
    q = (quality or "").strip().lower()
    if q in ("", "best"):
        return DEFAULT_QUALITY
    h = _height(q)
    if h is None:
        return quality or DEFAULT_QUALITY
    no_hevc = "[vcodec!*=hevc][vcodec!*=hvc1]"
    return f"bv*[height<={h}]{no_hevc}+ba/b[height<={h}]{no_hevc}/bv*[height<={h}]+ba/b[height<={h}]/{DEFAULT_QUALITY}"


def format_sort_for(quality: str | None) -> list[str]:
    """Preferences after the format filter: the chosen height (1080 by default), then H.264/AAC in MP4."""
    h = _height(quality)
    return [f"res:{h}", *FORMAT_SORT[1:]] if h else FORMAT_SORT


CONNECTIONS = (8, 4, 2, 1)
"""Connections to one host, most first: each time the host refuses (429, pieces failing after their retries) the
download resumes where it stopped with the next, fewer."""


def backoff(n: int) -> float:
    """Seconds to wait before retry n (0-based): 1, 2, 4 … at most 60."""
    return float(min(60, 2 ** n))


def host_refusing(msg: str) -> bool:
    """A failure that fewer connections may cure: the host refusing too many requests, or pieces of a stream that
    kept failing (connection reset or timed out, server errors)."""
    return bool(_REFUSING.search(msg))


_REFUSING = re.compile(r"http error (429|50[0234])\b|too many requests|rate.?limit|fragment|timed? ?out|"
                       r"connection (reset|aborted|refused)|remote end closed|incompleteread", re.IGNORECASE)


def ytdlp_options(engine: Any, payload: dict[str, Any], out_dir: Path, hook: Any = None) -> dict[str, Any]:
    """yt-dlp options shared by every site (no per-site settings)."""
    opts: dict[str, Any] = {
        "outtmpl": str(out_dir / f"{payload['mediaId']}.%(ext)s"),
        "format": format_for(payload.get("quality")),
        "format_sort": format_sort_for(payload.get("quality")),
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
        # pieces of a stream fetched at once: some hosts limit each connection (tsukuyomi.tv's proxy: ~50 KB/s);
        # run_ytdlp uses fewer when the host starts refusing
        "concurrent_fragment_downloads": CONNECTIONS[0],
        # a refused or failed request waits longer each time (1, 2, 4 … 60 s) instead of asking again at once
        "retry_sleep_functions": {"http": backoff, "fragment": backoff},
        # a piece that still fails stops the download (it resumes with fewer connections) instead of being
        # left out, which would leave a gap in the video
        "skip_unavailable_fragments": False,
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


def progress_message(d: dict[str, Any]) -> str:
    """"Downloading · 230 KB/s · about 45 min left": a slow host (2026-12-16: tsukuyomi.tv's proxy sends ~50 KB/s
    per connection, an hour per episode) otherwise looks stuck."""
    parts = ["Downloading"]
    speed = d.get("speed")
    if isinstance(speed, (int, float)) and speed > 0:
        parts.append(f"{speed / 1e6:.1f} MB/s" if speed >= 1e6 else f"{speed / 1e3:.0f} KB/s")
    eta = d.get("eta")
    if isinstance(eta, (int, float)) and eta > 0:
        eta = int(eta)
        if eta < 60:
            parts.append("less than a minute left")
        elif eta < 3600:
            parts.append(f"about {round(eta / 60)} min left")
        else:
            parts.append(f"about {eta // 3600} h {round(eta % 3600 / 60)} min left")
    return " · ".join(parts)


def run_ytdlp(engine: Any, payload: dict[str, Any], progress: Any) -> Path:
    """Download with yt-dlp; returns the media file path. Raises NetworkUnavailable offline."""
    engine.net.guard("download")
    media_id = payload["mediaId"]
    out_dir = downloads_dir(engine)

    done = [0.0]

    def hook(d: dict[str, Any]) -> None:
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            if total:
                done[0] = min(0.95, 0.9 * d.get("downloaded_bytes", 0) / total)
                progress(done[0], progress_message(d))
        if engine.net.offline:
            from app.net import OfflineError

            raise OfflineError("Offline mode switched on during download")

    opts = ytdlp_options(engine, payload, out_dir, hook)
    try:
        info = _fetch_slowing_down(engine, payload["url"], opts, media_id, lambda m: progress(done[0], m))
    except DownloadFailed:
        raise
    except Exception as e:
        from app.net import NetworkUnavailable, is_network_error

        info_exc = getattr(e, "exc_info", None)  # yt-dlp DownloadError wraps the cause
        exc = info_exc[1] if info_exc else e
        if isinstance(e, NetworkUnavailable) or is_network_error(exc):
            raise NetworkUnavailable(str(e)) from e
        msg = str(e)
        if _refuses_plain_client(msg):  # e.g. bot protection: retry looking like a browser
            try:
                info = _ytdlp_fetch(engine, payload["url"], {**opts, "impersonate": _chrome()}, media_id)
            except Exception as e2:
                raise DownloadFailed(friendly_error(str(e2)) or str(e2)) from e2
        else:
            raise DownloadFailed(f"{friendly_error(msg) or 'Download failed.'} ({_short(msg)})") from e
    path = _output_path(info)
    if (title := info.get("title")) and not _file_name_title(info, payload["url"]):
        engine.db.execute("UPDATE media SET title=? WHERE id=?", (title, media_id))
    return path


def _fetch_slowing_down(engine: Any, url: str, opts: dict[str, Any], media_id: str, say: Any) -> dict[str, Any]:
    """Download; when the host refuses, resume where it stopped (yt-dlp keeps the pieces it has) with fewer
    connections, down to one. Other failures are raised at once."""
    from app.net import NetworkUnavailable

    for i, n in enumerate(CONNECTIONS):
        try:
            return _ytdlp_fetch(engine, url, {**opts, "concurrent_fragment_downloads": n}, media_id)
        except (DownloadFailed, NetworkUnavailable):
            raise
        except Exception as e:
            if engine.net.offline or i == len(CONNECTIONS) - 1 or not host_refusing(str(e)):
                raise
            fewer = CONNECTIONS[i + 1]
            log.info("download %s: host refusing with %d connections, resuming with %d: %s", media_id, n, fewer, _short(str(e)))
            say(f"The site is refusing requests: slowing down to {fewer} connection{'s' if fewer > 1 else ''}")
            time.sleep(backoff(i + 2))
    raise AssertionError("unreachable")


def _file_name_title(info: dict[str, Any], url: str) -> bool:
    """A bare stream address has no title: yt-dlp gives its file name ("index-f1-v1-a1"), which is no name for it."""
    from urllib.parse import urlsplit

    if (info.get("extractor_key") or info.get("extractor") or "").lower() != "generic":
        return False
    return str(info.get("title") or "") == Path(urlsplit(url).path).stem


def _refuses_plain_client(msg: str) -> bool:
    """Errors a host gives a client that doesn't look like a browser: 403, or a refused TLS handshake (seen:
    "[SSL: WRONG_VERSION_NUMBER]" from a video host that served curl and Chrome fine)."""
    m = msg.lower()
    return "403" in m or "forbidden" in m or "ssl" in m or "tls" in m or "handshake" in m


def _chrome() -> Any:
    from yt_dlp.networking.impersonate import ImpersonateTarget  # type: ignore[import-untyped]

    return ImpersonateTarget.from_str("chrome")


def _short(msg: str) -> str:
    msg = msg.replace("ERROR: ", "").strip()
    return msg if len(msg) <= 160 else msg[:157] + "..."


def _ytdlp_fetch(engine: Any, url: str, opts: dict[str, Any], media_id: str) -> dict[str, Any]:
    """`_ytdlp_fetch_unlocked`, never while yt-dlp is being upgraded."""
    from app.media import ytdlp_lock

    with ytdlp_lock.using():
        return _ytdlp_fetch_unlocked(engine, url, opts, media_id)


def _ytdlp_fetch_unlocked(engine: Any, url: str, opts: dict[str, Any], media_id: str) -> dict[str, Any]:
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
    # written under another name and renamed when complete: a half-written file under the final name was taken for
    # a finished download (2026-12-16: after an engine restart yt-dlp found it and "resumed" nothing)
    work = out.with_suffix(".capture.mp4")
    work.unlink(missing_ok=True)
    headers = "".join(f"{k}: {v}\r\n" for k, v in (payload.get("headers") or {}).items()
                      if k.lower() not in ("range", "content-length", "host"))
    web = str(payload["url"]).lower().startswith(("http://", "https://"))
    # a stream from the web never reads local files (a playlist could name one)
    protocols = "http,https,tcp,tls,crypto,data" if web else "file,http,https,tcp,tls,crypto,data"
    args = [ffmpeg_bin(), "-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-protocol_whitelist", protocols]
    if headers:
        args += ["-headers", headers]
    if web and hls_unpicky_supported():
        # Some hosts name their HLS segments .jpg/.png/.html (2026-12-16: tsukuyomi.tv's proxy, `seg-1-f1-v1-a1.jpg`);
        # ffmpeg 7.1+ skips segments without a video extension and then writes nothing ("Output file does not
        # contain any stream" → "Error opening output files: Invalid argument"). The content decides, not the name.
        args += ["-extension_picky", "0"]
    args += ["-i", payload["url"], "-map", "0:v:0?", "-map", "0:a:0?", "-c", "copy",
             "-bsf:a", "aac_adtstoasc", "-movflags", "+faststart", str(work)]
    progress(0.1, "Downloading stream (ffmpeg)")
    from app.ai.llama_server import spawn_tied

    # tied to the engine: an ffmpeg left behind by an engine that was stopped kept writing the file for an hour
    proc = spawn_tied(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        _, err = proc.communicate(timeout=6 * 3600)
    except BaseException:
        proc.kill()
        proc.wait()
        work.unlink(missing_ok=True)
        raise
    stderr = err.decode("utf-8", "replace")
    if proc.returncode != 0 or not work.exists() or work.stat().st_size < 1024:
        work.unlink(missing_ok=True)
        raise DownloadFailed(_explain_stream_failure(payload["url"], payload.get("headers") or {}, stderr))
    work.replace(out)
    return out


_UNPICKY: bool | None = None


def hls_unpicky_supported() -> bool:
    """Whether this ffmpeg's HLS reader has `extension_picky` (7.1+; older ones don't check names at all)."""
    global _UNPICKY
    if _UNPICKY is None:
        import subprocess

        from app.media.transcode import ffmpeg_bin

        try:
            r = subprocess.run([ffmpeg_bin(), "-hide_banner", "-h", "demuxer=hls"], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=20, check=False)
            _UNPICKY = "extension_picky" in r.stdout
        except (OSError, subprocess.SubprocessError):
            _UNPICKY = False
    return _UNPICKY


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


def file_title(row: dict[str, Any] | None) -> str:
    """A file name (no extension) from a video's title and episode: the site's name after " | " is dropped
    ("Show - Episode 1 | Some Site" -> "Show - Episode 1"), and characters no file system takes are removed."""
    import re
    from urllib.parse import urlsplit

    title = (row or {}).get("title") or ""
    title = re.sub(r"\s+[|–—]\s+[^|–—]{1,40}$", "", title).strip() or title  # " | Site" at the end
    # " - Site" at the end, only when it is the page's own site ("… - Amasian TV" on amasian.tv): a hyphen is also
    # how titles separate a show from its episode, so nothing else is cut there
    host = re.sub(r"^www\.", "", urlsplit(str((row or {}).get("url") or "")).hostname or "")
    m = re.search(r"\s+-\s+([^-]{2,40})$", title)
    if m and host and re.sub(r"[^a-z0-9]", "", m.group(1).lower()) in (
            re.sub(r"[^a-z0-9]", "", host.lower()), re.sub(r"[^a-z0-9]", "", host.rsplit(".", 1)[0].lower())):
        title = title[:m.start()].strip()
    title = re.sub(r"^(watch|stream)\s+(?=\S)", "", title, flags=re.IGNORECASE)  # "Watch <film> (2003)"
    if row and row.get("episode") and row["episode"] not in title:
        title = f"{title} {row['episode']}"
    if re.match(r"^(https?|file)://", title):  # a bare URL is no name
        return ""
    safe = re.sub(r'\s*:\s*', " - ", title)  # "MASHLE: MAGIC" -> "MASHLE - MAGIC"
    safe = re.sub(r'[\\/*?"<>|\x00-\x1f]+', " ", safe)
    return re.sub(r"\s+", " ", safe).strip(" .-")[:120]


def _named(engine: Any, media_id: str, path: Path) -> Path:
    """Move a finished download (`<work folder>/<mediaId>.mp4`) into the library's top folder, named after the
    video's title; the subtitles saved next to it (`<mediaId>.<lang>.vtt` …) follow."""
    import shutil

    from app.media.folders import glob_escape, library_root, unique_dest
    from app.media.library import SUB_EXTS

    safe = file_title(engine.media.get(media_id))
    root = library_root()
    dest = unique_dest(root, (safe or path.stem) + path.suffix)
    try:
        shutil.move(str(path), str(dest))
    except OSError as e:
        log.warning("could not move %s into the library: %s", path, e)
        return path
    for f in list(path.parent.glob(f"{glob_escape(path.stem)}.*")):
        if f.suffix.lower() in SUB_EXTS and f.is_file():
            try:
                shutil.move(str(f), str(dest.with_name(dest.stem + f.name[len(path.stem):])))
            except OSError:
                pass
    return dest


def _host_file(engine: Any, payload: dict[str, Any], progress: Any) -> Path:
    """A video host's original file (app/media/hosts.py), fetched from the link its download page hands out."""
    engine.net.guard("download")
    progress(0.0, "Asking the host for the file")
    ua = next((v for k, v in (payload.get("headers") or {}).items() if k.lower() == "user-agent"), None)
    try:
        f = hosts.resolve(payload["url"], ua)
    except hosts.HostFileError as e:
        raise DownloadFailed(str(e)) from e
    except Exception as e:
        from app.net import NetworkUnavailable, is_network_error

        if is_network_error(e):
            raise NetworkUnavailable(str(e)) from e
        raise DownloadFailed(f"The host's download page failed ({_short(str(e))}).") from e
    log.info("host file %s for %s (%s bytes)", f.filename, payload["mediaId"], f.size)
    return run_ytdlp(engine, {**payload, "url": f.url, "headers": {"User-Agent": ua} if ua else {}}, progress)


def download_job(engine: Any, payload: dict[str, Any], progress: Any) -> dict[str, Any]:
    """Download job: yt-dlp, falling back to ffmpeg with captured headers; then import."""
    from app.media.identity import link
    from app.media.library import process_media
    from app.net import NetworkUnavailable

    path: Path | None = None
    if payload.get("strategy") == "captured" and hosts.host_page(payload["url"]):
        path = _host_file(engine, payload, progress)
    direct = unwrap_proxy(payload["url"]) if payload.get("strategy") == "captured" and path is None else None
    if direct:
        # The site's own proxy around the stream: go to the video host directly (only the browser's User-Agent and
        # the referrer the proxy would send; the page's cookies belong to the page's site).
        inner, extra = direct
        ua = {k: v for k, v in (payload.get("headers") or {}).items() if k.lower() == "user-agent"}
        try:
            path = run_ytdlp(engine, {**payload, "url": inner, "headers": {**ua, **extra}}, progress)
        except NetworkUnavailable:
            raise
        except Exception as e:
            if "DRM" in str(e):
                raise
            log.info("stream host %s directly: %s; using the site's proxy", inner, e)
    if path is None and payload.get("strategy") == "captured" and payload.get("pageUrl") \
            and payload["pageUrl"] != payload["url"]:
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
    if payload.get("subtitles"):
        progress(0.94, "Saving the page's subtitles")
        pagesubs.save(engine, payload, path)
    path = _named(engine, media_id, path)
    engine.db.execute("UPDATE media SET local_path=? WHERE id=?", (str(path), media_id))
    if payload.get("linkTo") and engine.media.get(payload["linkTo"]):
        link(engine, media_id, payload["linkTo"], "offline_copy")
    result = process_media(engine, media_id, path,
                           progress=lambda f, m: progress(0.95 + 0.05 * f, m))
    return {"path": str(path), **result}
